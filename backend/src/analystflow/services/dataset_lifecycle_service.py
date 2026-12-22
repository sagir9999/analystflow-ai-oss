"""Governed Core MVP dataset lifecycle service: restoration, metadata edit, controlled deletion.

Requirements implemented:
- FR-DAT-012 / FR-PRE-014 / FR-WFL-014: POST /api/v1/datasets/{id}/restorations
- FR-PRJ-003 / FR-DAT-009: PATCH /api/v1/datasets/{id}
- FR-PRJ-009 / NFR-PRV-002: DELETE /api/v1/datasets/{id}
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from analystflow.analytical.canonical_jcs import compute_request_fingerprint
from analystflow.core.errors import (
    AppError,
    ArtifactIntegrityError,
    AuthorizationDeniedError,
    ResourceNotFoundError,
    StaleVersionConflictError,
    ValidationAppError,
    WorkflowStateConflictError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.analytical_plans import AnalyticalPlanStatus, PlanVersionStatus
from analystflow.domain.dataset_ingestion import (
    DatasetApiRead,
    DatasetDeleteResponse,
    DatasetRestorationRequest,
    DatasetRestorationResponse,
    DatasetUpdateRequest,
)
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.preprocessing import ApprovalRequestStatus, ProposalStatus
from analystflow.infrastructure.database.session import immediate_write_session_scope
from analystflow.repositories.analytical_repository import AnalyticalRepository
from analystflow.repositories.preprocessing_models import (
    ApprovalInvalidationModel,
    AuditEventModel,
    IdempotencyRecordModel,
    TransformationExecutionModel,
)
from analystflow.repositories.preprocessing_repository import PreprocessingRepository
from analystflow.repositories.profiling_models import JobModel
from analystflow.repositories.storage_metadata_repository import StorageMetadataRepository
from analystflow.repositories.storage_models import (
    ArtifactReferenceModel,
    DatasetVersionModel,
)
from analystflow.repositories.workspace_project_models import WorkspaceModel
from analystflow.repositories.workspace_project_repository import WorkspaceRepository
from analystflow.services.authorization import require_authorized
from analystflow.services.dataset_ingestion_service import (
    _to_dataset_api_read,
    _to_version_api_read,
)
from analystflow.storage import (
    LocalFilesystemStorageAdapter,
    StorageError,
    StorageScope,
    parse_and_validate_storage_key,
)

_logger = get_logger("analystflow.services.dataset_lifecycle")

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_IDEMPOTENCY_TTL = timedelta(days=7)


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


def _validate_idempotency_key(raw_key: str | None, *, required: bool) -> str | None:
    if raw_key is None:
        if required:
            raise ValidationAppError(
                "Idempotency-Key header is required for consequential lifecycle requests.",
                code="IDEMPOTENCY_KEY_REQUIRED",
            )
        return None
    cleaned = raw_key.strip()
    if not _IDEMPOTENCY_KEY_RE.match(cleaned):
        raise ValidationAppError(
            "Idempotency-Key header must be 1-128 ASCII alphanumeric or . _ : - characters.",
            code="INVALID_IDEMPOTENCY_KEY",
        )
    return cleaned


def _validate_display_filename(raw_name: str, source_format: str) -> str:
    cleaned = raw_name.strip()
    if not cleaned:
        raise ValidationAppError("Display filename must not be blank.")
    if len(cleaned) > 255:
        raise ValidationAppError("Display filename exceeds 255 characters.")
    if _CONTROL_CHAR_RE.search(cleaned):
        raise ValidationAppError("Display filename contains prohibited control characters.")
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValidationAppError("Display filename must not contain path separators or '..'.")
    expected_ext = f".{source_format.lower()}"
    if not cleaned.lower().endswith(expected_ext):
        raise ValidationAppError(
            f"Display filename must retain the '{expected_ext}' extension matching source format."
        )
    return cleaned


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


def _check_idempotency(
    prep_repo: PreprocessingRepository,
    *,
    actor_user_id: str,
    operation: str,
    target_id: str,
    idempotency_key: str,
    fingerprint: str,
) -> tuple[int, dict[str, Any]] | None:
    existing = prep_repo.get_idempotency_record(
        actor_user_id=actor_user_id,
        operation=operation,
        target_id=target_id,
        idempotency_key=idempotency_key,
    )
    if existing is None:
        return None
    if existing.request_fingerprint != fingerprint:
        raise AppError(
            status_code=409,
            code="IDEMPOTENCY_CONFLICT",
            detail="Idempotency-Key was already used with a different request payload.",
            retryable=False,
        )
    return existing.response_status_code, json.loads(existing.response_body_json)


def _record_audit(
    prep_repo: PreprocessingRepository,
    *,
    workspace_id: str,
    project_id: str,
    actor_user_id: str,
    event_type: str,
    entity_type: str,
    entity_id: str,
    summary: str,
    details: dict[str, Any],
    now: datetime,
) -> None:
    prep_repo.add_audit_event(
        AuditEventModel(
            id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            project_id=project_id,
            workflow_id=None,
            actor_user_id=actor_user_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            summary=summary[:500],
            details_json=json.dumps(details, sort_keys=True),
            created_at=now,
        )
    )


def _count_blocking_transformation_executions(
    session: Session, *, workspace_id: str, version_ids: set[str]
) -> int:
    if not version_ids:
        return 0
    stmt = select(func.count(TransformationExecutionModel.id)).where(
        TransformationExecutionModel.workspace_id == workspace_id,
        or_(
            TransformationExecutionModel.parent_dataset_version_id.in_(version_ids),
            TransformationExecutionModel.output_dataset_version_id.in_(version_ids),
        ),
    )
    return int(session.scalar(stmt) or 0)


def _count_active_jobs(session: Session, *, workspace_id: str, version_ids: set[str]) -> int:
    if not version_ids:
        return 0
    stmt = select(func.count(JobModel.id)).where(
        JobModel.workspace_id == workspace_id,
        JobModel.dataset_version_id.in_(version_ids),
        JobModel.status.in_(("queued", "running")),
    )
    return int(session.scalar(stmt) or 0)


class DatasetLifecycleService:
    """Backend-authoritative restoration, metadata update, and controlled deletion."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        adapter: LocalFilesystemStorageAdapter,
    ) -> None:
        self._session_factory = session_factory
        self._adapter = adapter

    def restore_dataset_version(
        self,
        current_user: AuthenticatedUser,
        *,
        dataset_id: str,
        payload: DatasetRestorationRequest,
        idempotency_key: str | None,
    ) -> tuple[int, DatasetRestorationResponse]:
        """Restore a prior immutable V1+ version as a new active revision."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        target_vid = _validate_uuid(payload.target_version_id, "target_version_id")
        idem_key = _validate_idempotency_key(idempotency_key, required=True)
        if idem_key is None:
            raise ValidationAppError(
                "Idempotency-Key header is required for consequential lifecycle requests.",
                code="IDEMPOTENCY_KEY_REQUIRED",
            )
        rationale = payload.rationale.strip() if payload.rationale else None
        if rationale == "":
            rationale = None
        fingerprint = compute_request_fingerprint(
            {
                "dataset_id": ds_id,
                "target_version_id": target_vid,
                "expected_row_version": payload.expected_row_version,
                "rationale": rationale,
            }
        )

        # Phase 1: pre-verify ownership, idempotency replay, target version, and artifact bytes
        # inside a short-lived transaction before touching disk I/O.
        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            prep_repo = PreprocessingRepository(session)
            storage_repo = StorageMetadataRepository(session)

            dataset = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=ds_id, workspace_id=workspace.id
            )
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")

            replayed = _check_idempotency(
                prep_repo,
                actor_user_id=current_user.user_id,
                operation="restore_dataset_version",
                target_id=ds_id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, DatasetRestorationResponse.model_validate(body)

            if dataset.status != "active":
                raise WorkflowStateConflictError(
                    "Only active datasets can restore historical versions."
                )
            if dataset.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Dataset row_version mismatch; reload latest dataset state before restoring."
                )

            target_version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=target_vid,
                workspace_id=workspace.id,
                dataset_id=dataset.id,
            )
            if target_version is None:
                raise ResourceNotFoundError("Target dataset version was not found.")

            target_artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=target_version.artifact_id,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
            )
            if target_artifact is None or target_artifact.lifecycle_state != "available":
                raise ArtifactIntegrityError("Target dataset version artifact is unavailable.")

            storage_key = target_artifact.storage_key
            expected_sha256 = target_artifact.sha256
            expected_size = target_artifact.size_bytes
            parsed_key = parse_and_validate_storage_key(storage_key)
            scope = StorageScope(
                workspace_id=workspace.id,
                project_id=dataset.project_id,
                dataset_id=parsed_key.dataset_id,
            )

        # Phase 2: verify immutable target artifact bytes & SHA-256 on disk outside DB lock.
        try:
            ver_check = self._adapter.verify_hash(
                scope=scope,
                storage_key=storage_key,
                expected_sha256=expected_sha256,
                expected_size_bytes=expected_size,
            )
        except (StorageError, OSError, ValueError) as exc:
            raise ArtifactIntegrityError(
                "Target dataset version artifact failed integrity verification."
            ) from exc
        if not ver_check.verified:
            raise ArtifactIntegrityError(
                "Target dataset version artifact failed SHA-256 verification."
            )

        # Phase 3: single atomic DB transaction creating restoration version, switching active
        # pointer, invalidating downstream proposals/plans/approvals, and recording audit/idem.
        now = _utc_now()
        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            prep_repo = PreprocessingRepository(session)
            storage_repo = StorageMetadataRepository(session)
            ana_repo = AnalyticalRepository(session)

            dataset = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=ds_id, workspace_id=workspace.id
            )
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")

            replayed = _check_idempotency(
                prep_repo,
                actor_user_id=current_user.user_id,
                operation="restore_dataset_version",
                target_id=ds_id,
                idempotency_key=idem_key,
                fingerprint=fingerprint,
            )
            if replayed is not None:
                code, body = replayed
                return code, DatasetRestorationResponse.model_validate(body)

            if dataset.status != "active":
                raise WorkflowStateConflictError(
                    "Only active datasets can restore historical versions."
                )
            if dataset.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Dataset row_version mismatch; reload latest dataset state before restoring."
                )

            target_version = storage_repo.get_dataset_version_by_id_and_scope(
                version_id=target_vid,
                workspace_id=workspace.id,
                dataset_id=dataset.id,
            )
            if target_version is None:
                raise ResourceNotFoundError("Target dataset version was not found.")
            target_artifact = storage_repo.get_artifact_by_id_and_scope(
                artifact_id=target_version.artifact_id,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
            )
            if (
                target_artifact is None
                or target_artifact.lifecycle_state != "available"
                or target_artifact.sha256 != expected_sha256
            ):
                raise ArtifactIntegrityError("Target dataset version artifact is unavailable.")

            prior_versions = storage_repo.list_versions_for_dataset(
                dataset_id=dataset.id, workspace_id=workspace.id
            )
            prior_version_ids = {v.id for v in prior_versions}
            next_version_number = (
                storage_repo.get_max_dataset_version_number(dataset_id=dataset.id) + 1
            )

            restored_version_id = str(uuid.uuid4())
            restored_version = DatasetVersionModel(
                id=restored_version_id,
                dataset_id=dataset.id,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
                version_number=next_version_number,
                parent_version_id=dataset.active_version_id,
                worksheet_selection_id=target_version.worksheet_selection_id,
                artifact_id=target_artifact.id,
                schema_json=target_version.schema_json,
                row_count=target_version.row_count,
                column_count=target_version.column_count,
                is_restoration=True,
                created_at=now,
            )
            storage_repo.add_dataset_version(restored_version)
            storage_repo.add_artifact_reference(
                ArtifactReferenceModel(
                    id=str(uuid.uuid4()),
                    artifact_id=target_artifact.id,
                    workspace_id=workspace.id,
                    project_id=dataset.project_id,
                    owner_type="restoration",
                    owner_entity_id=restored_version_id,
                    created_at=now,
                )
            )

            prior_active_id = dataset.active_version_id
            dataset.active_version_id = restored_version_id
            dataset.row_version += 1
            dataset.updated_at = now

            # Invalidate downstream transformation proposals & G2 approval requests.
            inv_proposals: list[str] = []
            inv_plan_versions: list[str] = []
            inv_approvals: list[str] = []

            for prop in prep_repo.list_proposals_for_dataset(
                dataset_id=dataset.id, workspace_id=workspace.id
            ):
                if prop.status in (
                    ProposalStatus.DRAFT.value,
                    ProposalStatus.PENDING_REVIEW.value,
                    ProposalStatus.APPROVED.value,
                    ProposalStatus.REVISION_REQUIRED.value,
                ):
                    prop.status = ProposalStatus.SUPERSEDED.value
                    prop.row_version += 1
                    prop.updated_at = now
                    inv_proposals.append(prop.id)
                for req in prep_repo.list_approval_requests_for_target(
                    target_type="transformation_proposal",
                    target_id=prop.id,
                    workspace_id=workspace.id,
                ):
                    if req.status == ApprovalRequestStatus.PENDING.value:
                        req.status = ApprovalRequestStatus.SUPERSEDED.value
                        req.row_version += 1
                        req.updated_at = now
                        inv_approvals.append(req.id)
                    elif req.status == ApprovalRequestStatus.APPROVED.value:
                        req.status = ApprovalRequestStatus.INVALIDATED.value
                        req.row_version += 1
                        req.updated_at = now
                        inv_approvals.append(req.id)
                        prep_repo.add_approval_invalidation(
                            ApprovalInvalidationModel(
                                id=str(uuid.uuid4()),
                                approval_request_id=req.id,
                                workspace_id=workspace.id,
                                project_id=dataset.project_id,
                                reason_code="DATASET_RESTORED",
                                reason_detail=(
                                    f"Dataset restored to V{next_version_number}; "
                                    "fresh Gate G2 approval required."
                                ),
                                triggered_by_user_id=current_user.user_id,
                                created_at=now,
                            )
                        )

            # Invalidate downstream analytical plan versions & G1 approval requests while
            # retaining all historical tool_executions, results, and validation evidence.
            affected_plan_ids: set[str] = set()
            for pv in ana_repo.list_plan_versions_for_dataset_versions(
                dataset_version_ids=prior_version_ids, workspace_id=workspace.id
            ):
                if pv.status in (
                    PlanVersionStatus.DRAFT.value,
                    PlanVersionStatus.PENDING_REVIEW.value,
                    PlanVersionStatus.APPROVED.value,
                    PlanVersionStatus.REVISION_REQUIRED.value,
                    PlanVersionStatus.EXECUTING.value,
                    PlanVersionStatus.COMPLETED.value,
                ):
                    pv.status = PlanVersionStatus.INVALIDATED.value
                    pv.row_version += 1
                    pv.updated_at = now
                    inv_plan_versions.append(pv.id)
                    affected_plan_ids.add(pv.analytical_plan_id)
                for req in prep_repo.list_approval_requests_for_target(
                    target_type="plan_version",
                    target_id=pv.id,
                    workspace_id=workspace.id,
                ):
                    if req.status == ApprovalRequestStatus.PENDING.value:
                        req.status = ApprovalRequestStatus.SUPERSEDED.value
                        req.row_version += 1
                        req.updated_at = now
                        inv_approvals.append(req.id)
                    elif req.status == ApprovalRequestStatus.APPROVED.value:
                        req.status = ApprovalRequestStatus.INVALIDATED.value
                        req.row_version += 1
                        req.updated_at = now
                        inv_approvals.append(req.id)
                        prep_repo.add_approval_invalidation(
                            ApprovalInvalidationModel(
                                id=str(uuid.uuid4()),
                                approval_request_id=req.id,
                                workspace_id=workspace.id,
                                project_id=dataset.project_id,
                                reason_code="DATASET_RESTORED",
                                reason_detail=(
                                    f"Dataset restored to V{next_version_number}; "
                                    "fresh Gate G1 approval required."
                                ),
                                triggered_by_user_id=current_user.user_id,
                                created_at=now,
                            )
                        )

            for plan_id in affected_plan_ids:
                plan = ana_repo.get_plan_by_id_and_scope(plan_id=plan_id, workspace_id=workspace.id)
                if plan is not None and plan.status in (
                    AnalyticalPlanStatus.DRAFT.value,
                    AnalyticalPlanStatus.PENDING_REVIEW.value,
                    AnalyticalPlanStatus.APPROVED.value,
                    AnalyticalPlanStatus.EXECUTING.value,
                    AnalyticalPlanStatus.COMPLETED.value,
                ):
                    plan.status = AnalyticalPlanStatus.REVISION_REQUIRED.value
                    plan.row_version += 1
                    plan.updated_at = now

            retained_results_count = ana_repo.count_results_for_dataset_versions(
                dataset_version_ids=prior_version_ids, workspace_id=workspace.id
            )

            _record_audit(
                prep_repo,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
                actor_user_id=current_user.user_id,
                event_type="dataset_version_restored",
                entity_type="dataset",
                entity_id=dataset.id,
                summary=(
                    f"Restored version V{target_version.version_number} as immutable "
                    f"V{next_version_number}."
                ),
                details={
                    "source_version_id": target_version.id,
                    "source_version_number": target_version.version_number,
                    "prior_active_version_id": prior_active_id,
                    "restored_version_id": restored_version_id,
                    "restored_version_number": next_version_number,
                    "artifact_id": target_artifact.id,
                    "artifact_sha256": expected_sha256,
                    "invalidated_transformation_proposals_count": len(inv_proposals),
                    "invalidated_plan_versions_count": len(inv_plan_versions),
                    "invalidated_approval_requests_count": len(inv_approvals),
                    "retained_historical_results_count": retained_results_count,
                    "rationale": rationale,
                },
                now=now,
            )

            response = DatasetRestorationResponse(
                dataset=_to_dataset_api_read(dataset),
                restored_version=_to_version_api_read(restored_version),
                source_version_id=target_version.id,
                source_version_number=target_version.version_number,
                artifact_sha256=expected_sha256,
                invalidated_transformation_proposals=inv_proposals,
                invalidated_plan_versions=inv_plan_versions,
                invalidated_approval_requests=inv_approvals,
                retained_historical_results_count=retained_results_count,
                rationale=rationale,
            )
            prep_repo.add_idempotency_record(
                IdempotencyRecordModel(
                    id=str(uuid.uuid4()),
                    workspace_id=workspace.id,
                    actor_user_id=current_user.user_id,
                    operation="restore_dataset_version",
                    target_id=ds_id,
                    idempotency_key=idem_key,
                    request_fingerprint=fingerprint,
                    response_status_code=201,
                    response_body_json=response.model_dump_json(),
                    created_at=now,
                    expires_at=now + _IDEMPOTENCY_TTL,
                )
            )

        _logger.info(
            "dataset_version_restored",
            dataset_id=ds_id,
            restored_version_id=response.restored_version.id,
            source_version_id=target_vid,
            invalidated_approvals=len(response.invalidated_approval_requests),
        )
        return 201, response

    def update_dataset_metadata(
        self,
        current_user: AuthenticatedUser,
        *,
        dataset_id: str,
        payload: DatasetUpdateRequest,
    ) -> DatasetApiRead:
        """Update strictly allowlisted mutable display metadata without touching bytes/lineage."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        now = _utc_now()

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.DATASET_WRITE
            )
            storage_repo = StorageMetadataRepository(session)
            prep_repo = PreprocessingRepository(session)
            dataset = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=ds_id, workspace_id=workspace.id
            )
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")
            if dataset.status == "deleted":
                raise WorkflowStateConflictError("Deleted datasets cannot be modified.")
            if dataset.row_version != payload.expected_row_version:
                raise StaleVersionConflictError(
                    "Dataset row_version mismatch; reload latest dataset state before updating."
                )

            cleaned_name = _validate_display_filename(
                payload.original_filename, dataset.source_format
            )
            previous_name = dataset.original_filename
            dataset.original_filename = cleaned_name
            dataset.row_version += 1
            dataset.updated_at = now

            _record_audit(
                prep_repo,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
                actor_user_id=current_user.user_id,
                event_type="dataset_metadata_updated",
                entity_type="dataset",
                entity_id=dataset.id,
                summary="Updated dataset display filename metadata.",
                details={
                    "previous_display_filename": previous_name,
                    "new_display_filename": cleaned_name,
                    "row_version": dataset.row_version,
                },
                now=now,
            )
            result = _to_dataset_api_read(dataset)

        _logger.info(
            "dataset_metadata_updated",
            dataset_id=ds_id,
            row_version=result.row_version,
        )
        return result

    def delete_dataset(
        self,
        current_user: AuthenticatedUser,
        *,
        dataset_id: str,
        expected_row_version: int | None = None,
        idempotency_key: str | None = None,
    ) -> DatasetDeleteResponse:
        """Controlled reference-checked soft deletion with safe unreferenced artifact cleanup."""
        ds_id = _validate_uuid(dataset_id, "dataset_id")
        idem_key = _validate_idempotency_key(idempotency_key, required=False)
        fingerprint = compute_request_fingerprint(
            {
                "dataset_id": ds_id,
                "expected_row_version": expected_row_version,
            }
        )
        to_unlink: list[tuple[StorageScope, str, str]] = []
        now = _utc_now()

        with immediate_write_session_scope(self._session_factory) as session:
            workspace = _resolve_active_owned_workspace(
                session, current_user, Permission.ARTIFACT_DELETE
            )
            storage_repo = StorageMetadataRepository(session)
            prep_repo = PreprocessingRepository(session)
            ana_repo = AnalyticalRepository(session)

            dataset = storage_repo.get_dataset_by_id_and_scope(
                dataset_id=ds_id, workspace_id=workspace.id
            )
            if dataset is None:
                raise ResourceNotFoundError("Dataset was not found.")

            if idem_key is not None:
                replayed = _check_idempotency(
                    prep_repo,
                    actor_user_id=current_user.user_id,
                    operation="delete_dataset",
                    target_id=ds_id,
                    idempotency_key=idem_key,
                    fingerprint=fingerprint,
                )
                if replayed is not None:
                    _, body = replayed
                    return DatasetDeleteResponse.model_validate(body)

            if dataset.status == "deleted":
                reconcile_event = session.scalars(
                    select(AuditEventModel)
                    .where(
                        AuditEventModel.workspace_id == workspace.id,
                        AuditEventModel.entity_type == "dataset",
                        AuditEventModel.entity_id == dataset.id,
                        AuditEventModel.event_type
                        == "dataset_artifact_unlink_pending_reconciliation",
                    )
                    .order_by(AuditEventModel.created_at.desc())
                ).first()
                pending_count = 0
                replay_cleanup = "complete"
                if reconcile_event is not None:
                    details = json.loads(reconcile_event.details_json)
                    pending_count = int(details.get("pending_cleanup_count", 0))
                    if pending_count > 0:
                        replay_cleanup = "pending_reconciliation"
                return DatasetDeleteResponse(
                    dataset_id=dataset.id,
                    status="deleted",  # type: ignore[arg-type]
                    already_deleted=True,
                    deleted_artifacts_count=0,
                    preserved_shared_artifacts_count=0,
                    released_quota_bytes=0,
                    pending_cleanup_count=pending_count,
                    cleanup_status=replay_cleanup,
                )

            if expected_row_version is not None and dataset.row_version != expected_row_version:
                raise StaleVersionConflictError(
                    "Dataset row_version mismatch; reload latest dataset state before deleting."
                )

            versions = storage_repo.list_versions_for_dataset(
                dataset_id=dataset.id, workspace_id=workspace.id
            )
            version_ids = {v.id for v in versions}
            owned_owner_ids = {dataset.id, *version_ids}
            candidate_artifact_ids = list(
                dict.fromkeys([dataset.original_artifact_id, *(v.artifact_id for v in versions)])
            )

            # Enforce strict reference checks across all downstream governance/analytical tables.
            blocking: dict[str, int] = {}
            proposals_count = len(
                prep_repo.list_proposals_for_dataset(
                    dataset_id=dataset.id, workspace_id=workspace.id
                )
            )
            if proposals_count:
                blocking["transformation_proposals"] = proposals_count
            tx_exec_count = _count_blocking_transformation_executions(
                session, workspace_id=workspace.id, version_ids=version_ids
            )
            if tx_exec_count:
                blocking["transformation_executions"] = tx_exec_count
            plan_versions_count = len(
                ana_repo.list_plan_versions_for_dataset_versions(
                    dataset_version_ids=version_ids, workspace_id=workspace.id
                )
            )
            if plan_versions_count:
                blocking["plan_versions"] = plan_versions_count
            tool_exec_count = ana_repo.count_tool_executions_for_dataset_versions(
                dataset_version_ids=version_ids, workspace_id=workspace.id
            )
            if tool_exec_count:
                blocking["tool_executions"] = tool_exec_count
            results_count = ana_repo.count_results_for_dataset_versions(
                dataset_version_ids=version_ids, workspace_id=workspace.id
            )
            if results_count:
                blocking["analytical_results"] = results_count
            active_jobs_count = _count_active_jobs(
                session, workspace_id=workspace.id, version_ids=version_ids
            )
            if active_jobs_count:
                blocking["active_jobs"] = active_jobs_count

            external_refs_total = 0
            for aid in candidate_artifact_ids:
                external_refs_total += storage_repo.count_external_artifact_references(
                    artifact_id=aid, allowed_owner_ids=owned_owner_ids
                )
            if external_refs_total:
                blocking["external_artifact_references"] = external_refs_total

            if blocking:
                summary = ", ".join(f"{k}={v}" for k, v in sorted(blocking.items()))
                raise AppError(
                    status_code=409,
                    code="DATASET_REFERENCED",
                    detail=(
                        "Dataset cannot be deleted while active references or historical "
                        f"evidence remain ({summary})."
                    ),
                    retryable=False,
                )

            # Detach only this dataset's own logical artifact references.
            storage_repo.delete_artifact_references_for_owners(
                workspace_id=workspace.id, owner_entity_ids=owned_owner_ids
            )

            dataset.status = "deleted"
            dataset.row_version += 1
            dataset.updated_at = now

            deleted_artifacts_count = 0
            preserved_shared_count = 0
            released_quota_bytes = 0

            for aid in candidate_artifact_ids:
                artifact = storage_repo.get_artifact_by_id_and_scope(
                    artifact_id=aid,
                    workspace_id=workspace.id,
                    project_id=dataset.project_id,
                )
                if artifact is None or artifact.lifecycle_state == "deleted":
                    continue
                remaining_refs = storage_repo.count_artifact_references_any_scope(artifact_id=aid)
                remaining_live_ds = storage_repo.count_live_dataset_references_to_artifact(
                    artifact_id=aid, exclude_dataset_id=dataset.id
                )
                if remaining_refs > 0 or remaining_live_ds > 0:
                    preserved_shared_count += 1
                    continue

                artifact.lifecycle_state = "deleted"
                deleted_artifacts_count += 1
                released_quota_bytes += artifact.size_bytes
                parsed_key = parse_and_validate_storage_key(artifact.storage_key)
                to_unlink.append(
                    (
                        StorageScope(
                            workspace_id=artifact.workspace_id,
                            project_id=artifact.project_id,
                            dataset_id=parsed_key.dataset_id,
                        ),
                        artifact.storage_key,
                        artifact.id,
                    )
                )

            _record_audit(
                prep_repo,
                workspace_id=workspace.id,
                project_id=dataset.project_id,
                actor_user_id=current_user.user_id,
                event_type="dataset_deleted",
                entity_type="dataset",
                entity_id=dataset.id,
                summary="Controlled soft deletion of unreferenced dataset completed.",
                details={
                    "deleted_artifacts_count": deleted_artifacts_count,
                    "preserved_shared_artifacts_count": preserved_shared_count,
                    "released_quota_bytes": released_quota_bytes,
                },
                now=now,
            )

            # Record fail-safe initial idempotency outcome: only mark physical cleanup "complete"
            # after post-commit unlinks succeed so crashes/failures never report false completion.
            initial_cleanup = "pending_reconciliation" if to_unlink else "complete"
            prelim_response = DatasetDeleteResponse(
                dataset_id=dataset.id,
                status="deleted",  # type: ignore[arg-type]
                already_deleted=False,
                deleted_artifacts_count=deleted_artifacts_count,
                preserved_shared_artifacts_count=preserved_shared_count,
                released_quota_bytes=released_quota_bytes,
                pending_cleanup_count=len(to_unlink),
                cleanup_status=initial_cleanup,
            )
            workspace_id = workspace.id
            project_id = dataset.project_id
            if idem_key is not None:
                prep_repo.add_idempotency_record(
                    IdempotencyRecordModel(
                        id=str(uuid.uuid4()),
                        workspace_id=workspace.id,
                        actor_user_id=current_user.user_id,
                        operation="delete_dataset",
                        target_id=ds_id,
                        idempotency_key=idem_key,
                        request_fingerprint=fingerprint,
                        response_status_code=200,
                        response_body_json=prelim_response.model_dump_json(),
                        created_at=now,
                        expires_at=now + _IDEMPOTENCY_TTL,
                    )
                )

        # Post-commit physical unlink; failures never corrupt DB state or expose host paths.
        pending_cleanup = 0
        failed_artifact_ids: list[str] = []
        error_categories: list[str] = []
        for scope, storage_key, aid in to_unlink:
            try:
                self._adapter.unlink_verified_unreferenced_finalized(
                    scope=scope, storage_key=storage_key
                )
            except (StorageError, OSError, ValueError) as exc:
                pending_cleanup += 1
                failed_artifact_ids.append(aid)
                error_categories.append(type(exc).__name__)
                _logger.warning(
                    "dataset_artifact_unlink_deferred",
                    dataset_id=ds_id,
                    artifact_id=aid,
                    error_category=type(exc).__name__,
                )

        cleanup_status = "pending_reconciliation" if pending_cleanup > 0 else "complete"
        final_response = DatasetDeleteResponse(
            dataset_id=prelim_response.dataset_id,
            status=prelim_response.status,
            already_deleted=False,
            deleted_artifacts_count=prelim_response.deleted_artifacts_count,
            preserved_shared_artifacts_count=prelim_response.preserved_shared_artifacts_count,
            released_quota_bytes=prelim_response.released_quota_bytes,
            pending_cleanup_count=pending_cleanup,
            cleanup_status=cleanup_status,
        )

        if to_unlink:
            rec_now = _utc_now()
            with immediate_write_session_scope(self._session_factory) as session:
                prep_repo = PreprocessingRepository(session)
                if pending_cleanup > 0:
                    _record_audit(
                        prep_repo,
                        workspace_id=workspace_id,
                        project_id=project_id,
                        actor_user_id=current_user.user_id,
                        event_type="dataset_artifact_unlink_pending_reconciliation",
                        entity_type="dataset",
                        entity_id=ds_id,
                        summary=(
                            f"Physical unlink deferred for {pending_cleanup} unshared artifact(s); "
                            "reconciliation required."
                        ),
                        details={
                            "pending_cleanup_count": pending_cleanup,
                            "failed_artifact_ids": failed_artifact_ids,
                            "error_categories": sorted(set(error_categories)),
                            "logical_quota_released_bytes": prelim_response.released_quota_bytes,
                        },
                        now=rec_now,
                    )
                if idem_key is not None:
                    idem_row = prep_repo.get_idempotency_record(
                        actor_user_id=current_user.user_id,
                        operation="delete_dataset",
                        target_id=ds_id,
                        idempotency_key=idem_key,
                    )
                    if idem_row is not None and idem_row.request_fingerprint == fingerprint:
                        idem_row.response_body_json = final_response.model_dump_json()
        _logger.info(
            "dataset_deleted",
            dataset_id=ds_id,
            deleted_artifacts_count=final_response.deleted_artifacts_count,
            preserved_shared_artifacts_count=final_response.preserved_shared_artifacts_count,
            released_quota_bytes=final_response.released_quota_bytes,
            cleanup_status=cleanup_status,
        )
        return final_response
