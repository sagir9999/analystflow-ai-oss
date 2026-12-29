"""Application service for governed workflows, preprocessing previews, G2, and V2+ lineage."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import duckdb
from pydantic import TypeAdapter
from sqlalchemy.orm import Session, sessionmaker

from analystflow.analytical.canonical_jcs import (
    CanonicalSerializationError,
    compute_canonical_proposal_hash,
    compute_request_fingerprint,
)
from analystflow.core.config import Settings
from analystflow.core.errors import (
    ApprovalRequiredError,
    ArtifactIntegrityError,
    AuthorizationDeniedError,
    IdempotencyConflictError,
    ResourceNotFoundError,
    StaleApprovalError,
    StaleVersionConflictError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.preprocessing import (
    ApprovalDecisionListResponse,
    ApprovalDecisionOutcome,
    ApprovalDecisionRead,
    ApprovalDecisionSubmitRequest,
    ApprovalInvalidationListResponse,
    ApprovalInvalidationRead,
    ApprovalRequestListResponse,
    ApprovalRequestRead,
    ApprovalRequestStatus,
    MaterialityTier,
    ProposalStatus,
    ReviewRequestCreatePayload,
    TransformationCreateRequest,
    TransformationExecutionAcceptedResponse,
    TransformationExecutionRead,
    TransformationExecutionRequest,
    TransformationPreviewRead,
    TransformationProposalListResponse,
    TransformationProposalRead,
    TransformationStep,
    WorkflowCreateRequest,
    WorkflowListResponse,
    WorkflowRead,
    WorkflowStage,
    WorkflowStatus,
)
from analystflow.domain.profiling import JobRead, JobStatus, JobType
from analystflow.infrastructure.database.session import immediate_write_session_scope, session_scope
from analystflow.repositories.analytical_models import ToolExecutionModel
from analystflow.repositories.analytical_repository import AnalyticalRepository
from analystflow.repositories.preprocessing_models import (
    ApprovalDecisionModel,
    ApprovalInvalidationModel,
    ApprovalPolicyVersionModel,
    ApprovalRequestModel,
    AuditEventModel,
    IdempotencyRecordModel,
    TransformationExecutionModel,
    TransformationProposalModel,
    WorkflowModel,
)
from analystflow.repositories.preprocessing_repository import PreprocessingRepository
from analystflow.repositories.profiling_models import JobAttemptModel, JobModel
from analystflow.repositories.profiling_repository import ProfilingRepository
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.repositories.workspace_project_repository import (
    ProjectRepository,
    WorkspaceRepository,
)
from analystflow.services.authorization import require_authorized
from analystflow.services.preprocessing_engine import (
    dataframe_to_parquet_bytes,
    evaluate_preprocessing_recipe,
)
from analystflow.services.storage_lifecycle_service import StorageLifecycleService
from analystflow.storage import (
    ArtifactCategory,
    LocalFilesystemStorageAdapter,
    StorageError,
    StorageScope,
)

_logger = get_logger("analystflow.services.preprocessing")
_STEP_LIST_ADAPTER: TypeAdapter[list[TransformationStep]] = TypeAdapter(list[TransformationStep])
_G2_POLICY_KEY = "g2_conservative_policy"
_G2_POLICY_RULES: dict[str, Any] = {
    "policy_version": 1,
    "unknown_defaults_to_g2": True,
    "row_removal_requires_g2": True,
    "analytical_imputation_requires_g2": True,
    "outlier_treatment_requires_g2": True,
    "lossy_or_ambiguous_cast_requires_g2": True,
    "allowlisted_skip_tiers": ["R0", "R1"],
}
_IDEMPOTENCY_TTL_HOURS = 24


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _validate_uuid(raw_id: str, label: str) -> str:
    try:
        parsed = uuid.UUID(raw_id)
    except ValueError as exc:
        raise ValidationAppError(f"Invalid {label} UUID identifier.") from exc
    if str(parsed) != raw_id:
        raise ValidationAppError(f"Invalid {label} UUID identifier.")
    return raw_id


def _validate_idempotency_key(raw_key: str | None) -> str:
    if raw_key is None or not raw_key.strip():
        raise ValidationAppError("Idempotency-Key header is required for this operation.")
    cleaned = raw_key.strip()
    if len(cleaned) > 128:
        raise ValidationAppError("Idempotency-Key header must be at most 128 characters.")
    return cleaned


def _encode_cursor(created_at: datetime, entity_id: str) -> str:
    utc_dt = (
        created_at.astimezone(UTC)
        if created_at.tzinfo is not None
        else created_at.replace(tzinfo=UTC)
    )
    return base64.urlsafe_b64encode(f"{utc_dt.isoformat()}|{entity_id}".encode()).decode("ascii")


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        decoded = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_part, id_part = decoded.split("|", 1)
        parsed_dt = datetime.fromisoformat(ts_part)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=UTC)
        normalized_id = str(uuid.UUID(id_part))
        return parsed_dt.astimezone(UTC), normalized_id
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationAppError("Invalid pagination cursor.") from exc


def _resolve_active_owned_workspace(
    session: Session,
    current_user: AuthenticatedUser,
    permission: Permission,
) -> WorkspaceModel:
    workspace = WorkspaceRepository(session).get_personal_workspace_for_owner(current_user.user_id)
    if workspace is None or workspace.status != "active":
        require_authorized(
            current_user,
            permission,
            ownership=ResourceOwnershipContext(owner_user_id=None),
        )
        raise AuthorizationDeniedError("No active personal workspace is available.")
    require_authorized(
        current_user,
        permission,
        ownership=ResourceOwnershipContext(
            owner_user_id=workspace.owner_user_id,
            workspace_id=workspace.id,
            require_workspace_match=True,
        ),
    )
    return workspace


def _to_workflow_read(m: WorkflowModel) -> WorkflowRead:
    return WorkflowRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        status=WorkflowStatus(m.status),
        stage=WorkflowStage(m.stage),
        row_version=m.row_version,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_proposal_read(m: TransformationProposalModel) -> TransformationProposalRead:
    return TransformationProposalRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        dataset_id=m.dataset_id,
        parent_dataset_version_id=m.parent_dataset_version_id,
        proposal_version=m.proposal_version,
        supersedes_proposal_id=m.supersedes_proposal_id,
        recipe=json.loads(m.recipe_json),
        materiality_tier=MaterialityTier(m.materiality_tier),
        requires_g2=m.requires_g2,
        g2_skip_justification=m.g2_skip_justification,
        canonical_schema_version=m.canonical_schema_version,
        canonical_hash=m.canonical_hash,
        policy_version_id=m.policy_version_id,
        status=ProposalStatus(m.status),
        row_version=m.row_version,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_approval_request_read(m: ApprovalRequestModel) -> ApprovalRequestRead:
    return ApprovalRequestRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        gate=m.gate,  # type: ignore[arg-type]
        target_type=m.target_type,
        target_id=m.target_id,
        proposal_version=m.proposal_version,
        canonical_hash=m.canonical_hash,
        dependency_refs=json.loads(m.dependency_refs_json),
        policy_version_id=m.policy_version_id,
        status=ApprovalRequestStatus(m.status),
        rationale=m.rationale,
        row_version=m.row_version,
        created_at=m.created_at,
        updated_at=m.updated_at,
    )


def _to_decision_read(m: ApprovalDecisionModel) -> ApprovalDecisionRead:
    return ApprovalDecisionRead(
        id=m.id,
        approval_request_id=m.approval_request_id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        actor_user_id=m.actor_user_id,
        decision=ApprovalDecisionOutcome(m.decision),
        comments=m.comments,
        canonical_hash=m.canonical_hash,
        policy_version_id=m.policy_version_id,
        created_at=m.created_at,
    )


def _to_invalidation_read(m: ApprovalInvalidationModel) -> ApprovalInvalidationRead:
    return ApprovalInvalidationRead(
        id=m.id,
        approval_request_id=m.approval_request_id,
        reason_code=m.reason_code,
        reason_detail=m.reason_detail,
        triggered_by_user_id=m.triggered_by_user_id,
        created_at=m.created_at,
    )


def _to_execution_read(m: TransformationExecutionModel) -> TransformationExecutionRead:
    return TransformationExecutionRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        proposal_id=m.proposal_id,
        approval_request_id=m.approval_request_id,
        approval_decision_id=m.approval_decision_id,
        job_id=m.job_id,
        parent_dataset_version_id=m.parent_dataset_version_id,
        output_dataset_version_id=m.output_dataset_version_id,
        output_artifact_id=m.output_artifact_id,
        output_sha256=m.output_sha256,
        materiality_tier=MaterialityTier(m.materiality_tier),
        g2_skipped=m.g2_skipped,
        g2_skip_justification=m.g2_skip_justification,
        status=m.status,  # type: ignore[arg-type]
        error_code=m.error_code,
        error_detail=m.error_detail,
        created_at=m.created_at,
        completed_at=m.completed_at,
    )


def _to_job_read(m: JobModel) -> JobRead:
    return JobRead(
        id=m.id,
        workspace_id=m.workspace_id,
        project_id=m.project_id,
        workflow_id=m.workflow_id,
        dataset_version_id=m.dataset_version_id,
        job_type=JobType(m.job_type),
        status=JobStatus(m.status),
        fencing_token=m.fencing_token,
        attempt_count=m.attempt_count,
        max_attempts=m.max_attempts,
        error_code=m.error_code,
        error_detail=m.error_detail,
        status_url=f"/api/v1/jobs/{m.id}",
        created_at=m.created_at,
        started_at=m.started_at,
        completed_at=m.completed_at,
        updated_at=m.updated_at,
    )


def _build_canonical_g2_payload(
    *,
    workspace_id: str,
    project_id: str,
    workflow_id: str,
    proposal_version: int,
    dataset_version_id: str,
    input_artifact_sha256: str,
    policy_version_id: str,
    ordered_recipe: list[dict[str, Any]],
    materiality_tier: str,
    requires_g2: bool,
) -> dict[str, Any]:
    return {
        "canonical_schema_version": "1.0",
        "gate": "G2",
        "workspace_id": workspace_id,
        "project_id": project_id,
        "workflow_id": workflow_id,
        "proposal_version": proposal_version,
        "dataset_version_id": dataset_version_id,
        "input_artifact_sha256": input_artifact_sha256,
        "policy_version_id": policy_version_id,
        "ordered_recipe": ordered_recipe,
        "materiality_tier": materiality_tier,
        "requires_g2": requires_g2,
    }


def _ensure_active_g2_policy(
    repo: PreprocessingRepository, now: datetime
) -> ApprovalPolicyVersionModel:
    policy = repo.get_active_policy(_G2_POLICY_KEY)
    if policy is not None:
        return policy
    policy = ApprovalPolicyVersionModel(
        id=str(uuid.uuid4()),
        policy_key=_G2_POLICY_KEY,
        version_number=1,
        rules_json=json.dumps(_G2_POLICY_RULES, sort_keys=True),
        is_active=True,
        created_at=now,
    )
    repo.add_policy_version(policy)
    return policy


class GovernedPreprocessingService:
    """Orchestrates minimal workflows, proposals, previews, G2 approvals, and V2+ lineage."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        adapter: LocalFilesystemStorageAdapter,
        storage_lifecycle: StorageLifecycleService,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._adapter = adapter
        self._storage = storage_lifecycle

    def _record_audit(
        self,
        repo: PreprocessingRepository,
        *,
        workspace_id: str,
        project_id: str,
        workflow_id: str | None,
        actor_user_id: str,
        event_type: str,
        entity_type: str,
        entity_id: str,
        summary: str,
        details: dict[str, Any],
        now: datetime,
    ) -> None:
        repo.add_audit_event(
            AuditEventModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                actor_user_id=actor_user_id,
                event_type=event_type,
                entity_type=entity_type,
                entity_id=entity_id,
                summary=summary[:500],
                details_json=json.dumps(details, sort_keys=True),
                created_at=now,
            )
        )

    def _check_idempotency(
        self,
        repo: PreprocessingRepository,
        *,
        actor_user_id: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
        fingerprint: str,
    ) -> tuple[int, dict[str, Any]] | None:
        existing = repo.get_idempotency_record(
            actor_user_id=actor_user_id,
            operation=operation,
            target_id=target_id,
            idempotency_key=idempotency_key,
        )
        if existing is None:
            return None
        if existing.request_fingerprint != fingerprint:
            raise IdempotencyConflictError()
        return existing.response_status_code, json.loads(existing.response_body_json)

    def _store_idempotency(
        self,
        repo: PreprocessingRepository,
        *,
        workspace_id: str,
        actor_user_id: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
        fingerprint: str,
        status_code: int,
        body: dict[str, Any],
        now: datetime,
    ) -> None:
        repo.add_idempotency_record(
            IdempotencyRecordModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace_id,
                actor_user_id=actor_user_id,
                operation=operation,
                target_id=target_id,
                idempotency_key=idempotency_key,
                request_fingerprint=fingerprint,
                response_status_code=status_code,
                response_body_json=json.dumps(body, sort_keys=True),
                created_at=now,
                expires_at=now + timedelta(hours=_IDEMPOTENCY_TTL_HOURS),
            )
        )

    # ------------------------------------------------------------------
    # Workflows (minimal draft persistence — Option A sequencing decision)
    # ------------------------------------------------------------------
    def create_workflow(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        payload: WorkflowCreateRequest,
        idempotency_key: str | None = None,
    ) -> tuple[int, WorkflowRead]:
        pid = _validate_uuid(project_id, "project_id")
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(payload.model_dump(mode="json"))

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            if (
                ProjectRepository(session).get_by_id_and_workspace(
                    project_id=pid, workspace_id=workspace.id
                )
                is None
            ):
                raise ResourceNotFoundError("Project was not found.")

            repo = PreprocessingRepository(session)
            replayed = self._check_idempotency(
                repo,
                actor_user_id=current_user.user_id,
                operation="create_workflow",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, WorkflowRead.model_validate(body)

            now = _utc_now()
            wf = WorkflowModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=pid,
                created_by_user_id=current_user.user_id,
                status=WorkflowStatus.DRAFT.value,
                stage=payload.stage.value,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_workflow(wf)
            self._record_audit(
                repo,
                workspace_id=workspace.id,
                project_id=pid,
                workflow_id=wf.id,
                actor_user_id=current_user.user_id,
                event_type="workflow_created",
                entity_type="workflow",
                entity_id=wf.id,
                summary="Created draft workflow for governed preprocessing.",
                details={"stage": wf.stage, "status": wf.status},
                now=now,
            )
            read = _to_workflow_read(wf)
            self._store_idempotency(
                repo,
                workspace_id=workspace.id,
                actor_user_id=current_user.user_id,
                operation="create_workflow",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=201,
                body=read.model_dump(mode="json"),
                now=now,
            )
            return 201, read

    def list_project_workflows(
        self,
        current_user: AuthenticatedUser,
        *,
        project_id: str,
        cursor: str | None = None,
        limit: int = 20,
    ) -> WorkflowListResponse:
        pid = _validate_uuid(project_id, "project_id")
        if limit < 1 or limit > 100:
            raise ValidationAppError("Pagination limit must be between 1 and 100.")
        after_dt: datetime | None = None
        after_id: str | None = None
        if cursor is not None:
            after_dt, after_id = _decode_cursor(cursor)

        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            if (
                ProjectRepository(session).get_by_id_and_workspace(
                    project_id=pid, workspace_id=workspace.id
                )
                is None
            ):
                raise ResourceNotFoundError("Project was not found.")
            rows = PreprocessingRepository(session).list_workflows_for_project(
                workspace_id=workspace.id,
                project_id=pid,
                limit=limit + 1,
                after_created_at=after_dt,
                after_id=after_id,
            )
            has_more = len(rows) > limit
            visible = rows[:limit]
            next_cursor = (
                _encode_cursor(visible[-1].created_at, visible[-1].id)
                if has_more and visible
                else None
            )
            return WorkflowListResponse(
                items=[_to_workflow_read(r) for r in visible],
                cursor=next_cursor,
                limit=limit,
                has_more=has_more,
            )

    def get_workflow(self, current_user: AuthenticatedUser, *, workflow_id: str) -> WorkflowRead:
        wid = _validate_uuid(workflow_id, "workflow_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            wf = PreprocessingRepository(session).get_workflow_by_id_and_scope(
                workflow_id=wid, workspace_id=workspace.id
            )
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")
            return _to_workflow_read(wf)

    # ------------------------------------------------------------------
    # Transformation proposals & exact previews
    # ------------------------------------------------------------------
    def create_transformation_proposal(
        self,
        current_user: AuthenticatedUser,
        *,
        workflow_id: str,
        payload: TransformationCreateRequest,
    ) -> TransformationProposalRead:
        wid = _validate_uuid(workflow_id, "workflow_id")
        vid = _validate_uuid(payload.dataset_version_id, "dataset_version_id")
        supersedes_id = (
            _validate_uuid(payload.supersedes_proposal_id, "supersedes_proposal_id")
            if payload.supersedes_proposal_id is not None
            else None
        )

        # Short-lived read session released before DuckDB/storage I/O.
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = PreprocessingRepository(session)
            wf = repo.get_workflow_by_id_and_scope(workflow_id=wid, workspace_id=workspace.id)
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")
            storage_repo = StorageMetadataRepository(session)
            version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if version is None or version.project_id != wf.project_id:
                raise ResourceNotFoundError("Dataset version was not found in this project.")
            parent_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=version.dataset_id, workspace_id=workspace.id
            )
            if parent_ds is None or parent_ds.status != "active":
                raise WorkflowStateConflictError(
                    "Dataset is not active and cannot accept new transformation proposals."
                )
            artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=version.artifact_id,
                workspace_id=workspace.id,
                project_id=version.project_id,
            )
            if artifact is None or artifact.lifecycle_state != "available":
                raise ArtifactIntegrityError(
                    "Source dataset version artifact is unavailable for preprocessing."
                )

            proposal_version = 1
            if supersedes_id is not None:
                prior = repo.get_proposal_by_id_and_scope(
                    proposal_id=supersedes_id, workspace_id=workspace.id
                )
                if prior is None or prior.workflow_id != wf.id:
                    raise ResourceNotFoundError("Superseded proposal was not found in workflow.")
                proposal_version = prior.proposal_version + 1

            workspace_id = workspace.id
            project_id = wf.project_id
            dataset_id = version.dataset_id
            storage_key = artifact.storage_key
            expected_sha256 = artifact.sha256
            expected_size = artifact.size_bytes

        scope = StorageScope(
            workspace_id=workspace_id, project_id=project_id, dataset_id=dataset_id
        )
        try:
            ver_check = self._adapter.verify_hash(
                scope=scope,
                storage_key=storage_key,
                expected_sha256=expected_sha256,
                expected_size_bytes=expected_size,
            )
        except (StorageError, OSError, ValueError) as exc:
            raise ArtifactIntegrityError(
                "Source dataset artifact could not be read or verified."
            ) from exc
        if not ver_check.verified:
            raise ArtifactIntegrityError("Source dataset artifact failed integrity verification.")

        try:
            eval_res = self._adapter.inspect_finalized_file(
                scope=scope,
                storage_key=storage_key,
                inspector=lambda p: evaluate_preprocessing_recipe(
                    p,
                    steps=payload.steps,
                    max_rows=self._settings.max_dataset_rows,
                    max_columns=self._settings.max_dataset_columns,
                    max_input_bytes=self._adapter.quota_config.project_storage_quota_bytes,
                    timeout_seconds=120.0,
                ),
            )
        except ValidationAppError:
            raise
        except (StorageError, duckdb.Error, OSError, ValueError, RuntimeError) as exc:
            raise ArtifactIntegrityError(
                "Source dataset Parquet artifact is unreadable or corrupted."
            ) from exc

        ordered_recipe = [s.model_dump(mode="json") for s in payload.steps]
        proposal_id = str(uuid.uuid4())
        preview_model = TransformationPreviewRead(
            proposal_id=proposal_id,
            source_dataset_version_id=vid,
            ordered_recipe=ordered_recipe,
            schema_before=eval_res.schema_before,
            schema_after=eval_res.schema_after,
            rows_before=eval_res.rows_before,
            rows_after=eval_res.rows_after,
            rows_removed=eval_res.rows_removed,
            total_cells_changed=eval_res.total_cells_changed,
            total_nulls_before=eval_res.total_nulls_before,
            total_nulls_after=eval_res.total_nulls_after,
            representative_before=eval_res.representative_before,
            representative_after=eval_res.representative_after,
            sample_row_count=eval_res.sample_row_count,
            step_impacts=eval_res.step_impacts,
            warnings=eval_res.warnings,
            potential_data_loss=eval_res.potential_data_loss,
            materiality_tier=eval_res.materiality_tier,
            requires_g2=eval_res.requires_g2,
            g2_skip_justification=eval_res.g2_skip_justification,
        )

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = PreprocessingRepository(session)
            wf = repo.get_workflow_by_id_and_scope(workflow_id=wid, workspace_id=workspace.id)
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")

            # Revalidate authoritative dataset & artifact state inside the serialized write
            # transaction so concurrent delete_dataset() cannot race between preview and insert.
            storage_repo = StorageMetadataRepository(session)
            version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=vid, workspace_id=workspace.id
            )
            if (
                version is None
                or version.project_id != wf.project_id
                or version.dataset_id != dataset_id
            ):
                raise ResourceNotFoundError("Dataset version was not found in this project.")
            parent_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=version.dataset_id, workspace_id=workspace.id
            )
            if parent_ds is None or parent_ds.status != "active":
                raise WorkflowStateConflictError(
                    "Dataset is not active and cannot accept new transformation proposals."
                )
            artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=version.artifact_id,
                workspace_id=workspace.id,
                project_id=version.project_id,
            )
            if (
                artifact is None
                or artifact.lifecycle_state != "available"
                or artifact.sha256 != expected_sha256
            ):
                raise ArtifactIntegrityError(
                    "Source dataset version artifact is unavailable for preprocessing."
                )

            if supersedes_id is not None:
                prior_check = repo.get_proposal_by_id_and_scope(
                    proposal_id=supersedes_id, workspace_id=workspace.id
                )
                if prior_check is None or prior_check.workflow_id != wf.id:
                    raise ResourceNotFoundError("Superseded proposal was not found in workflow.")
                proposal_version = prior_check.proposal_version + 1

            now = _utc_now()
            policy = _ensure_active_g2_policy(repo, now)
            canonical_payload = _build_canonical_g2_payload(
                workspace_id=workspace.id,
                project_id=project_id,
                workflow_id=wid,
                proposal_version=proposal_version,
                dataset_version_id=vid,
                input_artifact_sha256=expected_sha256,
                policy_version_id=policy.id,
                ordered_recipe=ordered_recipe,
                materiality_tier=eval_res.materiality_tier.value,
                requires_g2=eval_res.requires_g2,
            )
            try:
                _jcs, canonical_hash = compute_canonical_proposal_hash(canonical_payload)
            except CanonicalSerializationError as exc:
                raise ValidationAppError(f"Canonical proposal validation failed: {exc}") from exc

            if supersedes_id is not None:
                prior = repo.get_proposal_by_id_and_scope(
                    proposal_id=supersedes_id, workspace_id=workspace.id
                )
                if prior is None or prior.workflow_id != wf.id:
                    raise ResourceNotFoundError("Superseded proposal was not found in workflow.")
                prior.status = ProposalStatus.SUPERSEDED.value
                prior.row_version += 1
                prior.updated_at = now
                for req in repo.list_approval_requests_for_target(
                    target_type="transformation_proposal",
                    target_id=prior.id,
                    workspace_id=workspace.id,
                ):
                    if req.status in ("pending", "approved"):
                        req.status = (
                            ApprovalRequestStatus.SUPERSEDED.value
                            if req.status == "pending"
                            else ApprovalRequestStatus.INVALIDATED.value
                        )
                        req.row_version += 1
                        req.updated_at = now
                        repo.add_approval_invalidation(
                            ApprovalInvalidationModel(
                                id=str(uuid.uuid4()),
                                approval_request_id=req.id,
                                workspace_id=workspace.id,
                                project_id=project_id,
                                reason_code="PROPOSAL_SUPERSEDED",
                                reason_detail=f"Superseded by proposal version {proposal_version}.",
                                triggered_by_user_id=current_user.user_id,
                                created_at=now,
                            )
                        )

            proposal = TransformationProposalModel(
                id=proposal_id,
                workspace_id=workspace.id,
                project_id=project_id,
                workflow_id=wid,
                dataset_id=dataset_id,
                parent_dataset_version_id=vid,
                created_by_user_id=current_user.user_id,
                proposal_version=proposal_version,
                supersedes_proposal_id=supersedes_id,
                recipe_json=json.dumps(ordered_recipe, sort_keys=True),
                preview_json=preview_model.model_dump_json(),
                materiality_tier=eval_res.materiality_tier.value,
                requires_g2=eval_res.requires_g2,
                g2_skip_justification=eval_res.g2_skip_justification,
                canonical_schema_version="1.0",
                canonical_hash=canonical_hash,
                policy_version_id=policy.id,
                status=ProposalStatus.DRAFT.value,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_proposal(proposal)
            self._record_audit(
                repo,
                workspace_id=workspace.id,
                project_id=project_id,
                workflow_id=wid,
                actor_user_id=current_user.user_id,
                event_type="transformation_proposed",
                entity_type="transformation_proposal",
                entity_id=proposal_id,
                summary="Created preprocessing transformation proposal with full-dataset preview.",
                details={
                    "proposal_version": proposal_version,
                    "source_dataset_version_id": vid,
                    "materiality_tier": eval_res.materiality_tier.value,
                    "requires_g2": eval_res.requires_g2,
                    "canonical_hash": canonical_hash,
                    "rows_before": eval_res.rows_before,
                    "rows_after": eval_res.rows_after,
                },
                now=now,
            )
            _logger.info(
                "transformation_proposed",
                workspace_id=workspace.id,
                workflow_id=wid,
                proposal_id=proposal_id,
                materiality_tier=eval_res.materiality_tier.value,
                requires_g2=eval_res.requires_g2,
            )
            return _to_proposal_read(proposal)

    def list_workflow_transformations(
        self, current_user: AuthenticatedUser, *, workflow_id: str
    ) -> TransformationProposalListResponse:
        wid = _validate_uuid(workflow_id, "workflow_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            repo = PreprocessingRepository(session)
            wf = repo.get_workflow_by_id_and_scope(workflow_id=wid, workspace_id=workspace.id)
            if wf is None:
                raise ResourceNotFoundError("Workflow was not found.")
            rows = repo.list_proposals_for_workflow(workflow_id=wid, workspace_id=workspace.id)
            return TransformationProposalListResponse(
                workflow_id=wid,
                items=[_to_proposal_read(r) for r in rows],
            )

    def get_transformation(
        self, current_user: AuthenticatedUser, *, proposal_id: str
    ) -> TransformationProposalRead:
        pid = _validate_uuid(proposal_id, "proposal_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            p = PreprocessingRepository(session).get_proposal_by_id_and_scope(
                proposal_id=pid, workspace_id=workspace.id
            )
            if p is None:
                raise ResourceNotFoundError("Transformation proposal was not found.")
            return _to_proposal_read(p)

    def get_transformation_preview(
        self, current_user: AuthenticatedUser, *, proposal_id: str
    ) -> TransformationPreviewRead:
        pid = _validate_uuid(proposal_id, "proposal_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            p = PreprocessingRepository(session).get_proposal_by_id_and_scope(
                proposal_id=pid, workspace_id=workspace.id
            )
            if p is None:
                raise ResourceNotFoundError("Transformation proposal was not found.")
            return TransformationPreviewRead.model_validate_json(p.preview_json)

    # ------------------------------------------------------------------
    # Gate G2 approval requests, immutable decisions, invalidations
    # ------------------------------------------------------------------
    def create_g2_review_request(
        self,
        current_user: AuthenticatedUser,
        *,
        proposal_id: str,
        payload: ReviewRequestCreatePayload,
        idempotency_key: str | None,
    ) -> tuple[int, ApprovalRequestRead]:
        pid = _validate_uuid(proposal_id, "proposal_id")
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(
            {"proposal_id": pid, **payload.model_dump(mode="json")}
        )

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = PreprocessingRepository(session)
            proposal = repo.get_proposal_by_id_and_scope(proposal_id=pid, workspace_id=workspace.id)
            if proposal is None:
                raise ResourceNotFoundError("Transformation proposal was not found.")

            replayed = self._check_idempotency(
                repo,
                actor_user_id=current_user.user_id,
                operation="create_g2_review_request",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, ApprovalRequestRead.model_validate(body)

            if proposal.status not in (
                ProposalStatus.DRAFT.value,
                ProposalStatus.REVISION_REQUIRED.value,
            ):
                raise WorkflowStateConflictError(
                    f"Cannot request G2 review for proposal in status '{proposal.status}'."
                )

            version = StorageMetadataRepository(session).get_dataset_version_by_id_and_scope(
                version_id=proposal.parent_dataset_version_id,
                workspace_id=workspace.id,
            )
            if version is None:
                raise ResourceNotFoundError("Source dataset version was not found.")
            artifact = StorageMetadataRepository(session).get_artifact_by_id_and_scope(
                artifact_id=version.artifact_id,
                workspace_id=workspace.id,
                project_id=version.project_id,
            )
            if artifact is None or artifact.lifecycle_state != "available":
                raise ArtifactIntegrityError("Source dataset artifact is unavailable.")

            # Recompute and verify canonical proposal hash before creating G2 request.
            expected_canonical = _build_canonical_g2_payload(
                workspace_id=workspace.id,
                project_id=proposal.project_id,
                workflow_id=proposal.workflow_id,
                proposal_version=proposal.proposal_version,
                dataset_version_id=proposal.parent_dataset_version_id,
                input_artifact_sha256=artifact.sha256,
                policy_version_id=proposal.policy_version_id,
                ordered_recipe=json.loads(proposal.recipe_json),
                materiality_tier=proposal.materiality_tier,
                requires_g2=proposal.requires_g2,
            )
            _jcs, recomputed_hash = compute_canonical_proposal_hash(expected_canonical)
            if recomputed_hash != proposal.canonical_hash:
                raise StaleApprovalError("Proposal canonical hash mismatch.")

            now = _utc_now()
            req = ApprovalRequestModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=proposal.project_id,
                workflow_id=proposal.workflow_id,
                gate="G2",
                target_type="transformation_proposal",
                target_id=proposal.id,
                proposal_version=proposal.proposal_version,
                canonical_hash=proposal.canonical_hash,
                dependency_refs_json=json.dumps(
                    {
                        "dataset_version_id": proposal.parent_dataset_version_id,
                        "input_artifact_sha256": artifact.sha256,
                    },
                    sort_keys=True,
                ),
                policy_version_id=proposal.policy_version_id,
                status=ApprovalRequestStatus.PENDING.value,
                requested_by_user_id=current_user.user_id,
                rationale=payload.rationale,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            repo.add_approval_request(req)
            proposal.status = ProposalStatus.PENDING_REVIEW.value
            proposal.row_version += 1
            proposal.updated_at = now

            wf = repo.get_workflow_by_id_and_scope(
                workflow_id=proposal.workflow_id, workspace_id=workspace.id
            )
            if wf is not None:
                wf.status = WorkflowStatus.AWAITING_APPROVAL.value
                wf.stage = WorkflowStage.PREPARATION_G2.value
                wf.row_version += 1
                wf.updated_at = now

            self._record_audit(
                repo,
                workspace_id=workspace.id,
                project_id=proposal.project_id,
                workflow_id=proposal.workflow_id,
                actor_user_id=current_user.user_id,
                event_type="g2_review_requested",
                entity_type="approval_request",
                entity_id=req.id,
                summary="Created Gate G2 approval request bound to exact canonical hash.",
                details={
                    "proposal_id": proposal.id,
                    "proposal_version": proposal.proposal_version,
                    "canonical_hash": req.canonical_hash,
                },
                now=now,
            )
            read = _to_approval_request_read(req)
            self._store_idempotency(
                repo,
                workspace_id=workspace.id,
                actor_user_id=current_user.user_id,
                operation="create_g2_review_request",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=201,
                body=read.model_dump(mode="json"),
                now=now,
            )
            return 201, read

    def list_approval_requests(
        self, current_user: AuthenticatedUser
    ) -> ApprovalRequestListResponse:
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            rows = PreprocessingRepository(session).list_approval_requests_for_workspace(
                workspace_id=workspace.id
            )
            return ApprovalRequestListResponse(items=[_to_approval_request_read(r) for r in rows])

    def get_approval_request(
        self, current_user: AuthenticatedUser, *, request_id: str
    ) -> ApprovalRequestRead:
        rid = _validate_uuid(request_id, "request_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            req = PreprocessingRepository(session).get_approval_request_by_id_and_scope(
                request_id=rid, workspace_id=workspace.id
            )
            if req is None:
                raise ResourceNotFoundError("Approval request was not found.")
            return _to_approval_request_read(req)

    def list_approval_decisions(
        self, current_user: AuthenticatedUser, *, request_id: str
    ) -> ApprovalDecisionListResponse:
        rid = _validate_uuid(request_id, "request_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            repo = PreprocessingRepository(session)
            if (
                repo.get_approval_request_by_id_and_scope(request_id=rid, workspace_id=workspace.id)
                is None
            ):
                raise ResourceNotFoundError("Approval request was not found.")
            rows = repo.list_decisions_for_request(request_id=rid, workspace_id=workspace.id)
            return ApprovalDecisionListResponse(
                approval_request_id=rid,
                items=[_to_decision_read(r) for r in rows],
            )

    def list_approval_invalidations(
        self, current_user: AuthenticatedUser, *, request_id: str
    ) -> ApprovalInvalidationListResponse:
        rid = _validate_uuid(request_id, "request_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            repo = PreprocessingRepository(session)
            if (
                repo.get_approval_request_by_id_and_scope(request_id=rid, workspace_id=workspace.id)
                is None
            ):
                raise ResourceNotFoundError("Approval request was not found.")
            rows = repo.list_invalidations_for_request(request_id=rid, workspace_id=workspace.id)
            return ApprovalInvalidationListResponse(
                approval_request_id=rid,
                items=[_to_invalidation_read(r) for r in rows],
            )

    def submit_approval_decision(
        self,
        current_user: AuthenticatedUser,
        *,
        request_id: str,
        payload: ApprovalDecisionSubmitRequest,
        idempotency_key: str | None,
    ) -> tuple[int, ApprovalDecisionRead]:
        rid = _validate_uuid(request_id, "request_id")
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(
            {"request_id": rid, **payload.model_dump(mode="json")}
        )

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = PreprocessingRepository(session)
            req = repo.get_approval_request_by_id_and_scope(
                request_id=rid, workspace_id=workspace.id
            )
            if req is None:
                raise ResourceNotFoundError("Approval request was not found.")

            replayed = self._check_idempotency(
                repo,
                actor_user_id=current_user.user_id,
                operation="submit_approval_decision",
                target_id=rid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, ApprovalDecisionRead.model_validate(body)

            if req.status != ApprovalRequestStatus.PENDING.value:
                raise WorkflowStateConflictError(
                    f"Approval request is in non-pending status '{req.status}'."
                )
            if req.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Approval request row_version mismatch; reload latest state."
                )
            if (
                req.proposal_version != payload.proposal_version
                or req.canonical_hash != payload.canonical_hash.lower()
            ):
                raise StaleApprovalError(
                    "Submitted decision hash or proposal_version does not match pending request."
                )

            now = _utc_now()
            outcome = payload.decision
            gate_target = (req.gate, req.target_type)
            if gate_target == ("G2", "transformation_proposal"):
                return self._apply_g2_proposal_decision(
                    repo=repo,
                    workspace=workspace,
                    current_user=current_user,
                    req=req,
                    rid=rid,
                    payload=payload,
                    idem_key=idem_key,
                    fingerprint=fingerprint,
                    outcome=outcome,
                    now=now,
                )
            if gate_target == ("G1", "plan_version"):
                return self._apply_g1_plan_decision(
                    session=session,
                    repo=repo,
                    workspace=workspace,
                    current_user=current_user,
                    req=req,
                    rid=rid,
                    payload=payload,
                    idem_key=idem_key,
                    fingerprint=fingerprint,
                    outcome=outcome,
                    now=now,
                )
            raise WorkflowStateConflictError(
                f"Unsupported approval gate/target combination: ({req.gate}, {req.target_type})."
            )

    def _apply_g2_proposal_decision(
        self,
        *,
        repo: PreprocessingRepository,
        workspace: WorkspaceModel,
        current_user: AuthenticatedUser,
        req: ApprovalRequestModel,
        rid: str,
        payload: ApprovalDecisionSubmitRequest,
        idem_key: str,
        fingerprint: str,
        outcome: ApprovalDecisionOutcome,
        now: datetime,
    ) -> tuple[int, ApprovalDecisionRead]:
        proposal = repo.get_proposal_by_id_and_scope(
            proposal_id=req.target_id, workspace_id=workspace.id
        )
        if proposal is None or proposal.canonical_hash != req.canonical_hash:
            raise StaleApprovalError("Bound transformation proposal is missing or modified.")

        decision_row = ApprovalDecisionModel(
            id=str(uuid.uuid4()),
            approval_request_id=req.id,
            workspace_id=workspace.id,
            project_id=req.project_id,
            actor_user_id=current_user.user_id,
            decision=outcome.value,
            comments=payload.comments,
            canonical_hash=req.canonical_hash,
            policy_version_id=req.policy_version_id,
            created_at=now,
        )
        repo.add_approval_decision(decision_row)

        wf = (
            repo.get_workflow_by_id_and_scope(
                workflow_id=req.workflow_id, workspace_id=workspace.id
            )
            if req.workflow_id is not None
            else None
        )

        if outcome == ApprovalDecisionOutcome.APPROVE:
            req.status = ApprovalRequestStatus.APPROVED.value
            proposal.status = ProposalStatus.APPROVED.value
            if wf is not None:
                wf.status = WorkflowStatus.QUEUED.value
        elif outcome == ApprovalDecisionOutcome.REJECT:
            req.status = ApprovalRequestStatus.REJECTED.value
            proposal.status = ProposalStatus.REJECTED.value
            if wf is not None:
                wf.status = WorkflowStatus.REJECTED.value
        elif outcome in (
            ApprovalDecisionOutcome.REVISION_REQUIRED,
            ApprovalDecisionOutcome.MODIFY_PROPOSAL,
        ):
            req.status = (
                ApprovalRequestStatus.REVISION_REQUIRED.value
                if outcome == ApprovalDecisionOutcome.REVISION_REQUIRED
                else ApprovalRequestStatus.SUPERSEDED.value
            )
            proposal.status = ProposalStatus.REVISION_REQUIRED.value
            if wf is not None:
                wf.status = WorkflowStatus.REVISION_REQUIRED.value
        elif outcome == ApprovalDecisionOutcome.CANCEL:
            req.status = ApprovalRequestStatus.CANCELLED.value
            if wf is not None:
                wf.status = WorkflowStatus.CANCELLED.value
        # REQUEST_EXPLANATION and DEFER leave request pending and workflow awaiting_approval.

        req.row_version += 1
        req.updated_at = now
        proposal.row_version += 1
        proposal.updated_at = now
        if wf is not None:
            wf.row_version += 1
            wf.updated_at = now

        self._record_audit(
            repo,
            workspace_id=workspace.id,
            project_id=req.project_id,
            workflow_id=req.workflow_id,
            actor_user_id=current_user.user_id,
            event_type=f"g2_decision_{outcome.value}",
            entity_type="approval_decision",
            entity_id=decision_row.id,
            summary=f"Recorded immutable G2 reviewer decision '{outcome.value}'.",
            details={
                "approval_request_id": req.id,
                "proposal_id": proposal.id,
                "canonical_hash": req.canonical_hash,
                "decision": outcome.value,
            },
            now=now,
        )
        read = _to_decision_read(decision_row)
        self._store_idempotency(
            repo,
            workspace_id=workspace.id,
            actor_user_id=current_user.user_id,
            operation="submit_approval_decision",
            target_id=rid,
            idempotency_key=idem_key,
            fingerprint=fingerprint,
            status_code=201,
            body=read.model_dump(mode="json"),
            now=now,
        )
        return 201, read

    def _apply_g1_plan_decision(
        self,
        *,
        session: Session,
        repo: PreprocessingRepository,
        workspace: WorkspaceModel,
        current_user: AuthenticatedUser,
        req: ApprovalRequestModel,
        rid: str,
        payload: ApprovalDecisionSubmitRequest,
        idem_key: str,
        fingerprint: str,
        outcome: ApprovalDecisionOutcome,
        now: datetime,
    ) -> tuple[int, ApprovalDecisionRead]:
        an_repo = AnalyticalRepository(session)
        pv = an_repo.get_plan_version_by_id_and_scope(
            plan_version_id=req.target_id, workspace_id=workspace.id
        )
        if pv is None or pv.canonical_hash != req.canonical_hash:
            raise StaleApprovalError("Bound analytical plan version is missing or modified.")
        plan = an_repo.get_plan_by_id_and_scope(
            plan_id=pv.analytical_plan_id, workspace_id=workspace.id
        )
        if plan is None or plan.active_plan_version_id != pv.id:
            raise StaleApprovalError("Bound analytical plan version is no longer active.")

        decision_row = ApprovalDecisionModel(
            id=str(uuid.uuid4()),
            approval_request_id=req.id,
            workspace_id=workspace.id,
            project_id=req.project_id,
            actor_user_id=current_user.user_id,
            decision=outcome.value,
            comments=payload.comments,
            canonical_hash=req.canonical_hash,
            policy_version_id=req.policy_version_id,
            created_at=now,
        )
        repo.add_approval_decision(decision_row)

        wf = (
            repo.get_workflow_by_id_and_scope(
                workflow_id=req.workflow_id, workspace_id=workspace.id
            )
            if req.workflow_id is not None
            else None
        )
        enqueued_job_id: str | None = None

        if outcome == ApprovalDecisionOutcome.APPROVE:
            req.status = ApprovalRequestStatus.APPROVED.value
            pv.status = "approved"
            plan.status = "approved"
            if wf is not None:
                wf.status = WorkflowStatus.QUEUED.value

            # Option A: atomically enqueue execute_analytical_plan (no silent retries) + step rows.
            existing_execs = an_repo.list_plan_version_tool_executions(
                plan_version_id=pv.id, workspace_id=workspace.id
            )
            if existing_execs:
                raise WorkflowStateConflictError(
                    "Analytical execution has already been queued for this plan version."
                )
            job = JobModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=req.project_id,
                workflow_id=req.workflow_id,
                dataset_version_id=pv.dataset_version_id,
                created_by_user_id=current_user.user_id,
                job_type=JobType.EXECUTE_ANALYTICAL_PLAN.value,
                status=JobStatus.QUEUED.value,
                fencing_token=1,
                attempt_count=0,
                max_attempts=1,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            ProfilingRepository(session).add_job(job)
            enqueued_job_id = job.id
            for step in an_repo.list_plan_steps(plan_version_id=pv.id, workspace_id=workspace.id):
                an_repo.add_tool_execution(
                    ToolExecutionModel(
                        id=str(uuid.uuid4()),
                        workspace_id=workspace.id,
                        project_id=req.project_id,
                        workflow_id=req.workflow_id,
                        job_id=job.id,
                        plan_version_id=pv.id,
                        plan_step_id=step.id,
                        dataset_version_id=pv.dataset_version_id,
                        approval_request_id=req.id,
                        created_by_user_id=current_user.user_id,
                        tool_id=step.tool_id,
                        tool_version=step.tool_version,
                        parameters_json=step.parameters_json,
                        status="queued",
                        fencing_token=1,
                        created_at=now,
                    )
                )
        elif outcome == ApprovalDecisionOutcome.REJECT:
            req.status = ApprovalRequestStatus.REJECTED.value
            pv.status = "rejected"
            plan.status = "rejected"
            if wf is not None:
                wf.status = WorkflowStatus.REJECTED.value
        elif outcome in (
            ApprovalDecisionOutcome.REVISION_REQUIRED,
            ApprovalDecisionOutcome.MODIFY_PROPOSAL,
        ):
            req.status = (
                ApprovalRequestStatus.REVISION_REQUIRED.value
                if outcome == ApprovalDecisionOutcome.REVISION_REQUIRED
                else ApprovalRequestStatus.SUPERSEDED.value
            )
            pv.status = "revision_required"
            plan.status = "revision_required"
            if wf is not None:
                wf.status = WorkflowStatus.REVISION_REQUIRED.value
        elif outcome == ApprovalDecisionOutcome.CANCEL:
            req.status = ApprovalRequestStatus.CANCELLED.value
            plan.status = "cancelled"
            if wf is not None:
                wf.status = WorkflowStatus.CANCELLED.value

        req.row_version += 1
        req.updated_at = now
        pv.row_version += 1
        pv.updated_at = now
        plan.row_version += 1
        plan.updated_at = now
        if wf is not None:
            wf.row_version += 1
            wf.updated_at = now

        self._record_audit(
            repo,
            workspace_id=workspace.id,
            project_id=req.project_id,
            workflow_id=req.workflow_id,
            actor_user_id=current_user.user_id,
            event_type=f"g1_decision_{outcome.value}",
            entity_type="approval_decision",
            entity_id=decision_row.id,
            summary=f"Recorded immutable G1 reviewer decision '{outcome.value}'.",
            details={
                "approval_request_id": req.id,
                "plan_version_id": pv.id,
                "canonical_hash": req.canonical_hash,
                "decision": outcome.value,
                "enqueued_job_id": enqueued_job_id,
            },
            now=now,
        )
        read = _to_decision_read(decision_row)
        self._store_idempotency(
            repo,
            workspace_id=workspace.id,
            actor_user_id=current_user.user_id,
            operation="submit_approval_decision",
            target_id=rid,
            idempotency_key=idem_key,
            fingerprint=fingerprint,
            status_code=201,
            body=read.model_dump(mode="json"),
            now=now,
        )
        return 201, read

    def get_queued_analytical_job_for_approval(
        self, current_user: AuthenticatedUser, *, request_id: str
    ) -> tuple[str, str] | None:
        """Return `(job_id, workspace_id)` if a G1 approval has a queued execution job."""
        rid = _validate_uuid(request_id, "request_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.PROJECT_READ
            )
            req = PreprocessingRepository(session).get_approval_request_by_id_and_scope(
                request_id=rid, workspace_id=workspace.id
            )
            if (
                req is None
                or req.gate != "G1"
                or req.target_type != "plan_version"
                or req.status != ApprovalRequestStatus.APPROVED.value
            ):
                return None
            execs = AnalyticalRepository(session).list_plan_version_tool_executions(
                plan_version_id=req.target_id, workspace_id=workspace.id
            )
            if not execs:
                return None
            job = ProfilingRepository(session).get_job_by_id_and_workspace(
                job_id=execs[0].job_id, workspace_id=workspace.id
            )
            if job is None or job.status != JobStatus.QUEUED.value:
                return None
            return job.id, workspace.id

    # ------------------------------------------------------------------
    # Durable execution & immutable V2+ dataset version materialization
    # ------------------------------------------------------------------
    def enqueue_transformation_execution(
        self,
        current_user: AuthenticatedUser,
        *,
        proposal_id: str,
        payload: TransformationExecutionRequest,
        idempotency_key: str | None,
    ) -> tuple[int, TransformationExecutionAcceptedResponse]:
        pid = _validate_uuid(proposal_id, "proposal_id")
        idem_key = _validate_idempotency_key(idempotency_key)
        fingerprint = compute_request_fingerprint(
            {"proposal_id": pid, **payload.model_dump(mode="json")}
        )

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            repo = PreprocessingRepository(session)
            proposal = repo.get_proposal_by_id_and_scope(proposal_id=pid, workspace_id=workspace.id)
            if proposal is None:
                raise ResourceNotFoundError("Transformation proposal was not found.")

            replayed = self._check_idempotency(
                repo,
                actor_user_id=current_user.user_id,
                operation="execute_transformation",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, TransformationExecutionAcceptedResponse.model_validate(body)

            if (
                proposal.proposal_version != payload.expected_proposal_version
                or proposal.canonical_hash != payload.expected_canonical_hash.lower()
            ):
                raise StaleApprovalError(
                    "Execution hash or proposal_version does not match current proposal."
                )

            if (
                repo.get_execution_by_proposal_and_scope(proposal_id=pid, workspace_id=workspace.id)
                is not None
            ):
                raise WorkflowStateConflictError(
                    "This transformation proposal has already been queued or executed."
                )

            if proposal.status in (
                ProposalStatus.REJECTED.value,
                ProposalStatus.SUPERSEDED.value,
                ProposalStatus.EXECUTED.value,
                ProposalStatus.REVISION_REQUIRED.value,
            ):
                raise WorkflowStateConflictError(
                    f"Proposal in status '{proposal.status}' cannot be executed."
                )

            approval_request_id: str | None = None
            approval_decision_id: str | None = None
            g2_skipped = False
            g2_skip_justification: str | None = None

            if proposal.requires_g2:
                approved_req = repo.get_latest_approved_request_for_proposal(
                    proposal_id=proposal.id, workspace_id=workspace.id
                )
                if approved_req is None:
                    raise ApprovalRequiredError()
                if (
                    approved_req.canonical_hash != proposal.canonical_hash
                    or approved_req.proposal_version != proposal.proposal_version
                    or approved_req.policy_version_id != proposal.policy_version_id
                ):
                    raise StaleApprovalError("Approved G2 request does not match current proposal.")
                decision_row = repo.get_approve_decision_for_request(
                    request_id=approved_req.id, workspace_id=workspace.id
                )
                if decision_row is None:
                    raise ApprovalRequiredError("Missing immutable G2 approve decision record.")
                approval_request_id = approved_req.id
                approval_decision_id = decision_row.id
            else:
                if proposal.materiality_tier not in (
                    MaterialityTier.R0.value,
                    MaterialityTier.R1.value,
                ):
                    raise ApprovalRequiredError(
                        "Only explicitly allowlisted R0/R1 operations may skip Gate G2."
                    )
                g2_skipped = True
                g2_skip_justification = (
                    proposal.g2_skip_justification
                    or f"Allowlisted non-material tier {proposal.materiality_tier}."
                )

            now = _utc_now()
            job_id = str(uuid.uuid4())
            job = JobModel(
                id=job_id,
                workspace_id=workspace.id,
                project_id=proposal.project_id,
                workflow_id=proposal.workflow_id,
                dataset_version_id=proposal.parent_dataset_version_id,
                created_by_user_id=current_user.user_id,
                job_type="execute_transformation",
                status=JobStatus.QUEUED.value,
                fencing_token=1,
                attempt_count=0,
                max_attempts=3,
                row_version=1,
                created_at=now,
                updated_at=now,
            )
            session.add(job)
            session.flush()

            params_digest = hashlib.sha256(proposal.recipe_json.encode("utf-8")).hexdigest()
            exec_row = TransformationExecutionModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=proposal.project_id,
                workflow_id=proposal.workflow_id,
                proposal_id=proposal.id,
                approval_request_id=approval_request_id,
                approval_decision_id=approval_decision_id,
                job_id=job_id,
                parent_dataset_version_id=proposal.parent_dataset_version_id,
                recipe_json=proposal.recipe_json,
                parameters_digest=params_digest,
                materiality_tier=proposal.materiality_tier,
                g2_skipped=g2_skipped,
                g2_skip_justification=g2_skip_justification,
                status="queued",
                created_at=now,
            )
            repo.add_execution(exec_row)

            self._record_audit(
                repo,
                workspace_id=workspace.id,
                project_id=proposal.project_id,
                workflow_id=proposal.workflow_id,
                actor_user_id=current_user.user_id,
                event_type=(
                    "transformation_execution_queued_g2_skipped"
                    if g2_skipped
                    else "transformation_execution_queued"
                ),
                entity_type="transformation_execution",
                entity_id=exec_row.id,
                summary=(
                    "Queued non-material preprocessing execution "
                    f"(G2 skipped: {g2_skip_justification})."
                    if g2_skipped
                    else "Queued G2-approved preprocessing execution job."
                ),
                details={
                    "proposal_id": proposal.id,
                    "job_id": job_id,
                    "approval_request_id": approval_request_id,
                    "g2_skipped": g2_skipped,
                    "canonical_hash": proposal.canonical_hash,
                },
                now=now,
            )

            accepted = TransformationExecutionAcceptedResponse(
                execution=_to_execution_read(exec_row),
                job=_to_job_read(job),
                result_url=f"/api/v1/transformations/{proposal.id}/result",
            )
            self._store_idempotency(
                repo,
                workspace_id=workspace.id,
                actor_user_id=current_user.user_id,
                operation="execute_transformation",
                target_id=pid,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
                status_code=202,
                body=accepted.model_dump(mode="json"),
                now=now,
            )
            return 202, accepted

    def execute_transformation_job(
        self, *, job_id: str, workspace_id: str, actor_user: AuthenticatedUser
    ) -> None:
        """Execute fenced durable transformation job and publish immutable V2+ Parquet."""
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            prof_repo = ProfilingRepository(session)
            claimed = prof_repo.claim_queued_job(
                job_id=job_id,
                workspace_id=workspace_id,
                lease_owner=f"pid-{os.getpid()}-tid-{threading.get_ident()}",
                lease_expires_at=now + timedelta(seconds=120),
                now=now,
            )
            if claimed is None:
                return
            fencing_token = claimed.fencing_token
            attempt_id = str(uuid.uuid4())
            prof_repo.add_job_attempt(
                JobAttemptModel(
                    id=attempt_id,
                    job_id=job_id,
                    workspace_id=workspace_id,
                    project_id=claimed.project_id,
                    attempt_number=claimed.attempt_count,
                    fencing_token=fencing_token,
                    status="running",
                    started_at=now,
                )
            )
            prep_repo = PreprocessingRepository(session)
            exec_row = prep_repo.get_execution_by_job_and_scope(
                job_id=job_id, workspace_id=workspace_id
            )
            if exec_row is None:
                prof_repo.mark_job_failed(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    error_code="EXECUTION_NOT_FOUND",
                    error_detail="Missing transformation execution record.",
                    now=_utc_now(),
                )
                return
            proposal = prep_repo.get_proposal_by_id_and_scope(
                proposal_id=exec_row.proposal_id, workspace_id=workspace_id
            )
            storage_repo = StorageMetadataRepository(session)
            src_version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=exec_row.parent_dataset_version_id, workspace_id=workspace_id
            )
            src_artifact = (
                storage_repo.get_artifact_by_id_and_scope(
                    artifact_id=src_version.artifact_id,
                    workspace_id=workspace_id,
                    project_id=src_version.project_id,
                )
                if src_version is not None
                else None
            )
            if proposal is None or src_version is None or src_artifact is None:
                prof_repo.mark_job_failed(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    error_code="MISSING_EXECUTION_DEPS",
                    error_detail="Required proposal or source dataset artifact is missing.",
                    now=_utc_now(),
                )
                exec_row.status = "failed"
                exec_row.error_code = "MISSING_EXECUTION_DEPS"
                exec_row.completed_at = _utc_now()
                return

            # Revalidate dataset active status and Gate G2 approval at worker claim time.
            parent_ds_claim = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=src_version.dataset_id, workspace_id=workspace_id
            )
            if parent_ds_claim is None or parent_ds_claim.status != "active":
                prof_repo.mark_job_failed(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    error_code="WORKFLOW_STATE_CONFLICT",
                    error_detail="Dataset is no longer active at execution claim.",
                    now=_utc_now(),
                )
                exec_row.status = "failed"
                exec_row.error_code = "WORKFLOW_STATE_CONFLICT"
                exec_row.completed_at = _utc_now()
                return
            if proposal.status in (
                ProposalStatus.SUPERSEDED.value,
                ProposalStatus.REJECTED.value,
            ):
                prof_repo.mark_job_failed(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    error_code="STALE_APPROVAL",
                    error_detail="Transformation proposal is no longer active at execution claim.",
                    now=_utc_now(),
                )
                exec_row.status = "failed"
                exec_row.error_code = "STALE_APPROVAL"
                exec_row.completed_at = _utc_now()
                return
            if proposal.requires_g2:
                approved_req = prep_repo.get_latest_approved_request_for_proposal(
                    proposal_id=proposal.id, workspace_id=workspace_id
                )
                if approved_req is None or approved_req.canonical_hash != proposal.canonical_hash:
                    prof_repo.mark_job_failed(
                        job_id=job_id,
                        workspace_id=workspace_id,
                        expected_fencing_token=fencing_token,
                        error_code="STALE_APPROVAL",
                        error_detail="G2 approval is no longer valid at execution claim.",
                        now=_utc_now(),
                    )
                    exec_row.status = "failed"
                    exec_row.error_code = "STALE_APPROVAL"
                    exec_row.completed_at = _utc_now()
                    return

            exec_row.status = "running"
            exec_id = exec_row.id
            proposal_id = proposal.id
            project_id = proposal.project_id
            workflow_id = proposal.workflow_id
            dataset_id = src_version.dataset_id
            parent_version_id = src_version.id
            storage_key = src_artifact.storage_key
            expected_sha256 = src_artifact.sha256
            expected_size = src_artifact.size_bytes
            recipe_raw = json.loads(exec_row.recipe_json)

        scope = StorageScope(
            workspace_id=workspace_id, project_id=project_id, dataset_id=dataset_id
        )
        intent_staged = None
        try:
            ver_check = self._adapter.verify_hash(
                scope=scope,
                storage_key=storage_key,
                expected_sha256=expected_sha256,
                expected_size_bytes=expected_size,
            )
            if not ver_check.verified:
                raise ArtifactIntegrityError("Source artifact failed integrity verification.")

            steps = _STEP_LIST_ADAPTER.validate_python(recipe_raw)
            eval_res = self._adapter.inspect_finalized_file(
                scope=scope,
                storage_key=storage_key,
                inspector=lambda p: evaluate_preprocessing_recipe(
                    p,
                    steps=steps,
                    max_rows=self._settings.max_dataset_rows,
                    max_columns=self._settings.max_dataset_columns,
                    max_input_bytes=self._adapter.quota_config.project_storage_quota_bytes,
                    timeout_seconds=120.0,
                ),
            )
            parquet_bytes = dataframe_to_parquet_bytes(
                eval_res.output_df,
                max_rows=self._settings.max_dataset_rows,
                max_columns=self._settings.max_dataset_columns,
            )
            schema_json = json.dumps(
                [c.model_dump() for c in eval_res.schema_after], sort_keys=True
            )

            # Publish immutable V2+ Parquet via existing StorageLifecycleService.
            v_intent = self._storage.reserve_creation_intent(
                actor_user,
                project_id=project_id,
                dataset_id=dataset_id,
                category=ArtifactCategory.DATASET_VERSION,
                reserved_bytes=len(parquet_bytes),
            )
            intent_staged = self._storage.stage_intent_stream(
                actor_user,
                intent_id=v_intent.id,
                stream=io.BytesIO(parquet_bytes),
                display_filename="transformed.parquet",
                content_type="application/vnd.apache.parquet",
                max_object_bytes=self._adapter.quota_config.project_storage_quota_bytes,
            )
            self._storage.verify_intent_staging(
                actor_user, intent_id=v_intent.id, staging_ref=intent_staged
            )
            # Revalidate dataset active status and G2 approval immediately before committing
            # the new immutable dataset version so restored/deleted datasets cannot be mutated.
            with session_scope(self._session_factory) as check_session:
                chk_storage = StorageMetadataRepository(check_session)
                chk_prep = PreprocessingRepository(check_session)
                chk_ds = chk_storage.get_dataset_by_id_and_scope(
                    dataset_id=dataset_id, workspace_id=workspace_id
                )
                chk_prop = chk_prep.get_proposal_by_id_and_scope(
                    proposal_id=proposal_id, workspace_id=workspace_id
                )
                if chk_ds is None or chk_ds.status != "active":
                    raise WorkflowStateConflictError(
                        "Dataset is no longer active prior to version publication."
                    )
                if chk_prop is None or chk_prop.status in (
                    ProposalStatus.SUPERSEDED.value,
                    ProposalStatus.REJECTED.value,
                ):
                    raise ApprovalRequiredError(
                        "Transformation proposal was invalidated prior to version publication."
                    )
                if chk_prop.requires_g2:
                    chk_req = chk_prep.get_latest_approved_request_for_proposal(
                        proposal_id=chk_prop.id, workspace_id=workspace_id
                    )
                    if chk_req is None or chk_req.canonical_hash != chk_prop.canonical_hash:
                        raise ApprovalRequiredError(
                            "Gate G2 approval was invalidated prior to version publication."
                        )

            self._storage.finalize_intent_physical(
                actor_user, intent_id=v_intent.id, staging_ref=intent_staged
            )
            intent_staged = None

            out_artifact, out_version = self._storage.commit_dataset_version_metadata(
                actor_user,
                intent_id=v_intent.id,
                dataset_id=dataset_id,
                parent_version_id=parent_version_id,
                worksheet_selection_id=None,
                schema_json=schema_json,
                row_count=eval_res.rows_after,
                column_count=int(eval_res.output_df.shape[1]),
                display_filename="transformed.parquet",
                content_type="application/vnd.apache.parquet",
            )
        except Exception as exc:
            if intent_staged is not None:
                self._adapter.cleanup_staging(scope=scope, staging_ref=intent_staged)
            try:
                self._storage.reconcile_incomplete_intents(
                    actor_user, project_id=project_id, include_unexpired=True
                )
            except Exception as rec_exc:
                _logger.warning(
                    "transformation_intent_reconciliation_failed",
                    job_id=job_id,
                    error_category=type(rec_exc).__name__,
                )
            err_code = getattr(exc, "code", type(exc).__name__)[:64]
            err_detail = f"Transformation execution failed safely ({type(exc).__name__})."
            done_at = _utc_now()
            with immediate_write_session_scope(self._session_factory) as session:
                prof_repo = ProfilingRepository(session)
                committed = prof_repo.mark_job_failed(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    error_code=err_code,
                    error_detail=err_detail,
                    now=done_at,
                )
                att = prof_repo.get_attempt_by_id(attempt_id=attempt_id, workspace_id=workspace_id)
                if att is not None:
                    att.status = "failed"
                    att.error_code = err_code if committed else "STALE_FENCING_TOKEN"
                    att.completed_at = done_at
                prep_repo = PreprocessingRepository(session)
                exec_obj = prep_repo.get_execution_by_job_and_scope(
                    job_id=job_id, workspace_id=workspace_id
                )
                if exec_obj is not None and committed:
                    exec_obj.status = "failed"
                    exec_obj.error_code = err_code
                    exec_obj.error_detail = err_detail
                    exec_obj.completed_at = done_at
                prop_obj = prep_repo.get_proposal_by_id_and_scope(
                    proposal_id=proposal_id, workspace_id=workspace_id
                )
                if prop_obj is not None and committed:
                    prop_obj.status = ProposalStatus.FAILED.value
                    prop_obj.row_version += 1
                    prop_obj.updated_at = done_at
            _logger.warning(
                "transformation_execution_failed",
                job_id=job_id,
                execution_id=exec_id,
                error_category=err_code,
            )
            return

        done_at = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            prof_repo = ProfilingRepository(session)
            prep_repo = PreprocessingRepository(session)
            storage_repo = StorageMetadataRepository(session)
            pub_ds = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=dataset_id, workspace_id=workspace_id
            )
            pub_prop = prep_repo.get_proposal_by_id_and_scope(
                proposal_id=proposal_id, workspace_id=workspace_id
            )
            g2_ok = True
            if pub_prop is not None and pub_prop.requires_g2:
                pub_req = prep_repo.get_latest_approved_request_for_proposal(
                    proposal_id=pub_prop.id, workspace_id=workspace_id
                )
                g2_ok = pub_req is not None and pub_req.canonical_hash == pub_prop.canonical_hash
            if (
                pub_ds is None
                or pub_ds.status != "active"
                or pub_prop is None
                or pub_prop.status
                in (ProposalStatus.SUPERSEDED.value, ProposalStatus.REJECTED.value)
                or not g2_ok
            ):
                prof_repo.mark_job_failed(
                    job_id=job_id,
                    workspace_id=workspace_id,
                    expected_fencing_token=fencing_token,
                    error_code="STALE_APPROVAL",
                    error_detail=(
                        "Dataset or Gate G2 approval was invalidated before job publication."
                    ),
                    now=done_at,
                )
                att_stale = prof_repo.get_attempt_by_id(
                    attempt_id=attempt_id, workspace_id=workspace_id
                )
                if att_stale is not None:
                    att_stale.status = "failed"
                    att_stale.error_code = "STALE_APPROVAL"
                    att_stale.completed_at = done_at
                exec_stale = prep_repo.get_execution_by_job_and_scope(
                    job_id=job_id, workspace_id=workspace_id
                )
                if exec_stale is not None:
                    exec_stale.status = "failed"
                    exec_stale.error_code = "STALE_APPROVAL"
                    exec_stale.completed_at = done_at
                return

            committed = prof_repo.mark_job_succeeded(
                job_id=job_id,
                workspace_id=workspace_id,
                expected_fencing_token=fencing_token,
                now=done_at,
            )
            att = prof_repo.get_attempt_by_id(attempt_id=attempt_id, workspace_id=workspace_id)
            if att is not None:
                att.status = "succeeded" if committed else "failed"
                if not committed:
                    att.error_code = "STALE_FENCING_TOKEN"
                att.completed_at = done_at
            if not committed:
                return
            exec_obj = prep_repo.get_execution_by_job_and_scope(
                job_id=job_id, workspace_id=workspace_id
            )
            if exec_obj is not None:
                exec_obj.status = "succeeded"
                exec_obj.output_dataset_version_id = out_version.id
                exec_obj.output_artifact_id = out_artifact.id
                exec_obj.output_sha256 = out_artifact.sha256
                exec_obj.completed_at = done_at
            prop_obj = prep_repo.get_proposal_by_id_and_scope(
                proposal_id=proposal_id, workspace_id=workspace_id
            )
            if prop_obj is not None:
                prop_obj.status = ProposalStatus.EXECUTED.value
                prop_obj.row_version += 1
                prop_obj.updated_at = done_at
            self._record_audit(
                prep_repo,
                workspace_id=workspace_id,
                project_id=project_id,
                workflow_id=workflow_id,
                actor_user_id=actor_user.user_id,
                event_type="transformation_version_materialized",
                entity_type="dataset_version",
                entity_id=out_version.id,
                summary=f"Materialized immutable V{out_version.version_number} Parquet version.",
                details={
                    "proposal_id": proposal_id,
                    "parent_dataset_version_id": parent_version_id,
                    "output_dataset_version_id": out_version.id,
                    "output_artifact_id": out_artifact.id,
                    "output_sha256": out_artifact.sha256,
                },
                now=done_at,
            )
        _logger.info(
            "transformation_execution_succeeded",
            workspace_id=workspace_id,
            job_id=job_id,
            proposal_id=proposal_id,
            output_version_id=out_version.id,
        )

    def get_transformation_result(
        self, current_user: AuthenticatedUser, *, proposal_id: str
    ) -> TransformationExecutionRead:
        pid = _validate_uuid(proposal_id, "proposal_id")
        with session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_READ
            )
            exec_row = PreprocessingRepository(session).get_execution_by_proposal_and_scope(
                proposal_id=pid, workspace_id=workspace.id
            )
            if exec_row is None:
                raise ResourceNotFoundError("Transformation execution result was not found.")
            return _to_execution_read(exec_row)
