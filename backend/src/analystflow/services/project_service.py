"""Application project management service enforcing workspace-scoped isolation."""

from __future__ import annotations

import base64
import json
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from analystflow.analytical.canonical_jcs import compute_request_fingerprint
from analystflow.core.errors import (
    AppError,
    AuthorizationDeniedError,
    ResourceNotFoundError,
    StaleVersionConflictError,
    ValidationAppError,
)
from analystflow.core.logging import get_logger
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.workspace_project import (
    ProjectCreateRequest,
    ProjectDeleteResponse,
    ProjectListResponse,
    ProjectRead,
    ProjectUpdateRequest,
)
from analystflow.infrastructure.database.session import immediate_write_session_scope
from analystflow.repositories.ai_models import (
    AIUsageRecordModel,
    BudgetModel,
    ConversationModel,
    MessageModel,
)
from analystflow.repositories.analytical_models import (
    AnalyticalPlanModel,
    AnalyticalResultModel,
    ObjectiveVersionModel,
    PlanStepModel,
    PlanVersionModel,
    ToolExecutionModel,
    ValidationReportModel,
)
from analystflow.repositories.preprocessing_models import (
    ApprovalDecisionModel,
    ApprovalInvalidationModel,
    ApprovalRequestModel,
    AuditEventModel,
    IdempotencyRecordModel,
    TransformationExecutionModel,
    TransformationProposalModel,
    WorkflowModel,
    WorkflowStepModel,
)
from analystflow.repositories.preprocessing_repository import PreprocessingRepository
from analystflow.repositories.profiling_models import (
    DatasetProfileModel,
    JobAttemptModel,
    JobModel,
)
from analystflow.repositories.storage_models import (
    ArtifactModel,
    ArtifactReferenceModel,
    CreationIntentModel,
    DatasetModel,
    DatasetVersionModel,
    WorksheetSelectionModel,
)
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.repositories.workspace_project_repository import (
    ProjectRepository,
    WorkspaceRepository,
)
from analystflow.services.authorization import require_authorized

_logger = get_logger("analystflow.services.projects")
_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_IDEMPOTENCY_TTL = timedelta(days=7)
_ACTIVE_INTENT_STATES = ("reserved", "staging", "verified", "finalized")


def _validate_uuid(raw_id: str, label: str) -> str:
    try:
        return str(uuid.UUID(raw_id))
    except ValueError as exc:
        raise ValidationAppError(f"Invalid {label} UUID identifier.") from exc


def _encode_cursor(created_at: datetime, project_id: str) -> str:
    utc_dt = (
        created_at.astimezone(UTC)
        if created_at.tzinfo is not None
        else created_at.replace(tzinfo=UTC)
    )
    raw = f"{utc_dt.isoformat()}|{project_id}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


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
    session: Session, current_user: AuthenticatedUser, permission: Permission
) -> WorkspaceModel:
    """Resolve and verify ownership of the authenticated user's active personal workspace."""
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


def create_project(
    session: Session,
    current_user: AuthenticatedUser,
    payload: ProjectCreateRequest,
) -> ProjectRead:
    """Create a persistent project bound server-side to the active owned workspace."""
    workspace = _resolve_active_owned_workspace(session, current_user, Permission.PROJECT_CREATE)

    project = ProjectModel(
        id=str(uuid.uuid4()),
        workspace_id=workspace.id,
        name=payload.name,
        business_objective=payload.business_objective,
        description=payload.description,
        domain=payload.domain.value,
        status="draft",
        row_version=1,
    )
    ProjectRepository(session).add(project)
    session.commit()
    session.refresh(project)

    # Never log full business_objective or description strings (may contain sensitive plans later).
    _logger.info(
        "project_created",
        project_id=project.id,
        workspace_id=workspace.id,
        user_id=current_user.user_id,
        domain=project.domain,
        status=project.status,
    )
    return ProjectRead.model_validate(project)


def list_projects(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    cursor: str | None = None,
    limit: int = 20,
) -> ProjectListResponse:
    """List projects owned strictly by the authenticated user's active workspace."""
    workspace = _resolve_active_owned_workspace(session, current_user, Permission.PROJECT_READ)
    after_dt: datetime | None = None
    after_id: str | None = None
    if cursor is not None:
        after_dt, after_id = _decode_cursor(cursor)

    rows = ProjectRepository(session).list_for_workspace(
        workspace_id=workspace.id,
        limit=limit + 1,
        after_created_at=after_dt,
        after_id=after_id,
    )
    has_more = len(rows) > limit
    visible = rows[:limit]
    items = [ProjectRead.model_validate(row) for row in visible]
    next_cursor = _encode_cursor(visible[-1].created_at, visible[-1].id) if has_more else None
    return ProjectListResponse(
        items=items,
        cursor=next_cursor,
        limit=limit,
        has_more=has_more,
    )


def get_project(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    project_id: str,
) -> ProjectRead:
    """Retrieve a single project scoped strictly to the user's workspace (404 across tenants)."""
    normalized_id = _validate_uuid(project_id, "project_id")
    workspace = _resolve_active_owned_workspace(session, current_user, Permission.PROJECT_READ)
    project = ProjectRepository(session).get_by_id_and_workspace(
        project_id=normalized_id,
        workspace_id=workspace.id,
    )
    if project is None:
        raise ResourceNotFoundError("Project was not found.")
    return ProjectRead.model_validate(project)


def update_project(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    project_id: str,
    payload: ProjectUpdateRequest,
) -> ProjectRead:
    """Update allowlisted project metadata with atomic optimistic `row_version` checking."""
    normalized_id = _validate_uuid(project_id, "project_id")
    workspace = _resolve_active_owned_workspace(session, current_user, Permission.PROJECT_WRITE)

    updatable_fields = payload.model_fields_set - {"expected_row_version"}
    if not updatable_fields:
        raise ValidationAppError("At least one updatable project field must be provided.")

    values: dict[str, object] = {}
    if "name" in updatable_fields and payload.name is not None:
        values["name"] = payload.name
    if "business_objective" in updatable_fields and payload.business_objective is not None:
        values["business_objective"] = payload.business_objective
    if "description" in updatable_fields:
        values["description"] = payload.description
    if "domain" in updatable_fields and payload.domain is not None:
        values["domain"] = payload.domain.value

    if not values:
        raise ValidationAppError("Updated project values must not be null where required.")

    repo = ProjectRepository(session)
    existing = repo.get_by_id_and_workspace(project_id=normalized_id, workspace_id=workspace.id)
    if existing is None:
        raise ResourceNotFoundError("Project was not found.")

    updated_rows = repo.update_with_expected_version(
        project_id=normalized_id,
        workspace_id=workspace.id,
        expected_row_version=payload.expected_row_version,
        values=values,
    )
    if updated_rows != 1:
        session.rollback()
        raise StaleVersionConflictError()

    session.commit()
    refreshed = repo.get_by_id_and_workspace(project_id=normalized_id, workspace_id=workspace.id)
    if refreshed is None:  # pragma: no cover - defensive consistency check after commit
        raise ResourceNotFoundError("Project was not found.")

    _logger.info(
        "project_updated",
        project_id=refreshed.id,
        workspace_id=workspace.id,
        user_id=current_user.user_id,
        row_version=refreshed.row_version,
    )
    return ProjectRead.model_validate(refreshed)


def _validate_idempotency_key(raw_key: str | None) -> str | None:
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not _IDEMPOTENCY_KEY_RE.match(cleaned):
        raise ValidationAppError(
            "Idempotency-Key header must be 1-128 ASCII alphanumeric or . _ : - characters.",
            code="INVALID_IDEMPOTENCY_KEY",
        )
    return cleaned


def _count_blocking_project_references(
    session: Session, *, workspace_id: str, project_id: str
) -> dict[str, int]:
    """Count all operational/evidence references blocking project deletion.

    Historical `audit_events` are intentionally excluded so durable `project_deleted`
    and prior lifecycle audit records remain intact without deadlocking deletion.
    """
    blocking: dict[str, int] = {}

    def _check(label: str, stmt: object) -> None:
        count = int(session.scalar(stmt) or 0)  # type: ignore[arg-type]
        if count > 0:
            blocking[label] = count

    _check(
        "datasets",
        select(func.count(DatasetModel.id)).where(
            DatasetModel.workspace_id == workspace_id,
            DatasetModel.project_id == project_id,
            DatasetModel.status != "deleted",
        ),
    )
    _check(
        "artifacts",
        select(func.count(ArtifactModel.id)).where(
            ArtifactModel.workspace_id == workspace_id,
            ArtifactModel.project_id == project_id,
            ArtifactModel.lifecycle_state != "deleted",
        ),
    )
    _check(
        "artifact_references",
        select(func.count(ArtifactReferenceModel.id)).where(
            ArtifactReferenceModel.workspace_id == workspace_id,
            ArtifactReferenceModel.project_id == project_id,
        ),
    )
    _check(
        "active_creation_intents",
        select(func.count(CreationIntentModel.id)).where(
            CreationIntentModel.workspace_id == workspace_id,
            CreationIntentModel.project_id == project_id,
            CreationIntentModel.state.in_(_ACTIVE_INTENT_STATES),
        ),
    )
    _check(
        "dataset_versions",
        select(func.count(DatasetVersionModel.id))
        .join(DatasetModel, DatasetVersionModel.dataset_id == DatasetModel.id)
        .where(
            DatasetVersionModel.workspace_id == workspace_id,
            DatasetVersionModel.project_id == project_id,
            DatasetModel.status != "deleted",
        ),
    )
    _check(
        "worksheet_selections",
        select(func.count(WorksheetSelectionModel.id))
        .join(DatasetModel, WorksheetSelectionModel.dataset_id == DatasetModel.id)
        .where(
            WorksheetSelectionModel.workspace_id == workspace_id,
            WorksheetSelectionModel.project_id == project_id,
            DatasetModel.status != "deleted",
        ),
    )
    _check(
        "dataset_profiles",
        select(func.count(DatasetProfileModel.id)).where(
            DatasetProfileModel.workspace_id == workspace_id,
            DatasetProfileModel.project_id == project_id,
        ),
    )
    _check(
        "jobs",
        select(func.count(JobModel.id)).where(
            JobModel.workspace_id == workspace_id,
            JobModel.project_id == project_id,
        ),
    )
    _check(
        "job_attempts",
        select(func.count(JobAttemptModel.id)).where(
            JobAttemptModel.workspace_id == workspace_id,
            JobAttemptModel.project_id == project_id,
        ),
    )
    _check(
        "workflows",
        select(func.count(WorkflowModel.id)).where(
            WorkflowModel.workspace_id == workspace_id,
            WorkflowModel.project_id == project_id,
        ),
    )
    _check(
        "transformation_proposals",
        select(func.count(TransformationProposalModel.id)).where(
            TransformationProposalModel.workspace_id == workspace_id,
            TransformationProposalModel.project_id == project_id,
        ),
    )
    _check(
        "transformation_executions",
        select(func.count(TransformationExecutionModel.id)).where(
            TransformationExecutionModel.workspace_id == workspace_id,
            TransformationExecutionModel.project_id == project_id,
        ),
    )
    _check(
        "approval_requests",
        select(func.count(ApprovalRequestModel.id)).where(
            ApprovalRequestModel.workspace_id == workspace_id,
            ApprovalRequestModel.project_id == project_id,
        ),
    )
    _check(
        "approval_decisions",
        select(func.count(ApprovalDecisionModel.id)).where(
            ApprovalDecisionModel.workspace_id == workspace_id,
            ApprovalDecisionModel.project_id == project_id,
        ),
    )
    _check(
        "approval_invalidations",
        select(func.count(ApprovalInvalidationModel.id)).where(
            ApprovalInvalidationModel.workspace_id == workspace_id,
            ApprovalInvalidationModel.project_id == project_id,
        ),
    )
    _check(
        "analytical_plans",
        select(func.count(AnalyticalPlanModel.id)).where(
            AnalyticalPlanModel.workspace_id == workspace_id,
            AnalyticalPlanModel.project_id == project_id,
        ),
    )
    _check(
        "plan_versions",
        select(func.count(PlanVersionModel.id)).where(
            PlanVersionModel.workspace_id == workspace_id,
            PlanVersionModel.project_id == project_id,
        ),
    )
    _check(
        "plan_steps",
        select(func.count(PlanStepModel.id)).where(
            PlanStepModel.workspace_id == workspace_id,
            PlanStepModel.project_id == project_id,
        ),
    )
    _check(
        "tool_executions",
        select(func.count(ToolExecutionModel.id)).where(
            ToolExecutionModel.workspace_id == workspace_id,
            ToolExecutionModel.project_id == project_id,
        ),
    )
    _check(
        "analytical_results",
        select(func.count(AnalyticalResultModel.id)).where(
            AnalyticalResultModel.workspace_id == workspace_id,
            AnalyticalResultModel.project_id == project_id,
        ),
    )
    _check(
        "validation_reports",
        select(func.count(ValidationReportModel.id)).where(
            ValidationReportModel.workspace_id == workspace_id,
            ValidationReportModel.project_id == project_id,
        ),
    )
    _check(
        "budgets",
        select(func.count(BudgetModel.id)).where(
            BudgetModel.workspace_id == workspace_id,
            BudgetModel.project_id == project_id,
        ),
    )
    _check(
        "ai_usage_records",
        select(func.count(AIUsageRecordModel.id)).where(
            AIUsageRecordModel.workspace_id == workspace_id,
            AIUsageRecordModel.project_id == project_id,
        ),
    )
    _check(
        "conversations",
        select(func.count(ConversationModel.id)).where(
            ConversationModel.workspace_id == workspace_id,
            ConversationModel.project_id == project_id,
        ),
    )
    _check(
        "messages",
        select(func.count(MessageModel.id)).where(
            MessageModel.workspace_id == workspace_id,
            MessageModel.project_id == project_id,
        ),
    )
    _check(
        "workflow_steps",
        select(func.count(WorkflowStepModel.id)).where(
            WorkflowStepModel.workspace_id == workspace_id,
            WorkflowStepModel.project_id == project_id,
        ),
    )
    _check(
        "objective_versions",
        select(func.count(ObjectiveVersionModel.id)).where(
            ObjectiveVersionModel.workspace_id == workspace_id,
            ObjectiveVersionModel.project_id == project_id,
        ),
    )
    return blocking


def _resolve_pending_reconciliation_count(
    session: Session, *, workspace_id: str, project_id: str
) -> int:
    """Count unresolved prior dataset artifact unlink failures retained in durable audit."""
    events = session.scalars(
        select(AuditEventModel).where(
            AuditEventModel.workspace_id == workspace_id,
            AuditEventModel.project_id == project_id,
            AuditEventModel.event_type == "dataset_artifact_unlink_pending_reconciliation",
        )
    ).all()
    total = 0
    for ev in events:
        try:
            details = json.loads(ev.details_json)
            total += max(0, int(details.get("pending_cleanup_count", 0)))
        except (ValueError, TypeError):
            total += 1
    return total


def delete_project(
    session_factory: sessionmaker[Session],
    current_user: AuthenticatedUser,
    *,
    project_id: str,
    expected_row_version: int | None = None,
    idempotency_key: str | None = None,
) -> ProjectDeleteResponse:
    """Controlled soft deletion of an unreferenced project (`FR-PRJ-009`, `NFR-PRV-002`).

    Uses `BEGIN IMMEDIATE` on SQLite so concurrent reference creation, updates, or
    duplicate delete requests cannot race past reference guards or double-record audits.
    """
    normalized_id = _validate_uuid(project_id, "project_id")
    idem_key = _validate_idempotency_key(idempotency_key)
    if expected_row_version is not None and expected_row_version < 1:
        raise ValidationAppError("expected_row_version must be >= 1.")

    fingerprint = compute_request_fingerprint(
        {
            "project_id": normalized_id,
            "expected_row_version": expected_row_version,
        }
    )
    now = datetime.now(UTC)

    with immediate_write_session_scope(session_factory) as session:
        workspace = _resolve_active_owned_workspace(
            session, current_user, Permission.PROJECT_DELETE
        )
        project_repo = ProjectRepository(session)
        prep_repo = PreprocessingRepository(session)

        project = project_repo.get_by_id_and_workspace(
            project_id=normalized_id,
            workspace_id=workspace.id,
            include_deleted=True,
        )
        if project is None:
            raise ResourceNotFoundError("Project was not found.")

        if idem_key is not None:
            existing_idem = prep_repo.get_idempotency_record(
                actor_user_id=current_user.user_id,
                operation="delete_project",
                target_id=normalized_id,
                idempotency_key=idem_key,
            )
            if existing_idem is not None:
                if existing_idem.request_fingerprint != fingerprint:
                    raise AppError(
                        status_code=409,
                        code="IDEMPOTENCY_CONFLICT",
                        detail="Idempotency-Key was already used with a different request payload.",
                        retryable=False,
                    )
                return ProjectDeleteResponse.model_validate(
                    json.loads(existing_idem.response_body_json)
                )

        pending_cleanup = _resolve_pending_reconciliation_count(
            session, workspace_id=workspace.id, project_id=project.id
        )
        cleanup_status = "pending_reconciliation" if pending_cleanup > 0 else "complete"

        if project.status == "deleted":
            retained_audits = int(
                session.scalar(
                    select(func.count(AuditEventModel.id)).where(
                        AuditEventModel.workspace_id == workspace.id,
                        AuditEventModel.project_id == project.id,
                    )
                )
                or 0
            )
            replay_resp = ProjectDeleteResponse(
                project_id=project.id,
                status="deleted",
                already_deleted=True,
                pending_cleanup_count=pending_cleanup,
                cleanup_status=cleanup_status,
                released_quota_bytes=0,
                retained_audit_events_count=retained_audits,
            )
            if idem_key is not None:
                prep_repo.add_idempotency_record(
                    IdempotencyRecordModel(
                        id=str(uuid.uuid4()),
                        workspace_id=workspace.id,
                        actor_user_id=current_user.user_id,
                        operation="delete_project",
                        target_id=normalized_id,
                        idempotency_key=idem_key,
                        request_fingerprint=fingerprint,
                        response_status_code=200,
                        response_body_json=replay_resp.model_dump_json(),
                        created_at=now,
                        expires_at=now + _IDEMPOTENCY_TTL,
                    )
                )
            return replay_resp

        if expected_row_version is not None and project.row_version != expected_row_version:
            raise StaleVersionConflictError(
                "Project row_version mismatch; reload latest project state before deleting."
            )

        blocking = _count_blocking_project_references(
            session, workspace_id=workspace.id, project_id=project.id
        )
        if blocking:
            summary = ", ".join(f"{k}={v}" for k, v in sorted(blocking.items()))
            raise AppError(
                status_code=409,
                code="PROJECT_REFERENCED",
                detail=(
                    "Project cannot be deleted while active references or historical "
                    f"evidence remain ({summary})."
                ),
                retryable=False,
            )

        project.status = "deleted"
        project.row_version += 1
        project.updated_at = now

        prior_audits = int(
            session.scalar(
                select(func.count(AuditEventModel.id)).where(
                    AuditEventModel.workspace_id == workspace.id,
                    AuditEventModel.project_id == project.id,
                )
            )
            or 0
        )
        retained_audits = prior_audits + 1

        prep_repo.add_audit_event(
            AuditEventModel(
                id=str(uuid.uuid4()),
                workspace_id=workspace.id,
                project_id=project.id,
                workflow_id=None,
                actor_user_id=current_user.user_id,
                event_type="project_deleted",
                entity_type="project",
                entity_id=project.id,
                summary="Controlled soft deletion of unreferenced project completed.",
                details_json=json.dumps(
                    {
                        "previous_row_version": project.row_version - 1,
                        "pending_cleanup_count": pending_cleanup,
                        "cleanup_status": cleanup_status,
                        "released_quota_bytes": 0,
                        "retained_audit_events_count": retained_audits,
                    },
                    sort_keys=True,
                ),
                created_at=now,
            )
        )

        response = ProjectDeleteResponse(
            project_id=project.id,
            status="deleted",
            already_deleted=False,
            pending_cleanup_count=pending_cleanup,
            cleanup_status=cleanup_status,
            released_quota_bytes=0,
            retained_audit_events_count=retained_audits,
        )
        if idem_key is not None:
            prep_repo.add_idempotency_record(
                IdempotencyRecordModel(
                    id=str(uuid.uuid4()),
                    workspace_id=workspace.id,
                    actor_user_id=current_user.user_id,
                    operation="delete_project",
                    target_id=normalized_id,
                    idempotency_key=idem_key,
                    request_fingerprint=fingerprint,
                    response_status_code=200,
                    response_body_json=response.model_dump_json(),
                    created_at=now,
                    expires_at=now + _IDEMPOTENCY_TTL,
                )
            )

        _logger.info(
            "project_deleted",
            project_id=project.id,
            workspace_id=workspace.id,
            user_id=current_user.user_id,
            row_version=project.row_version,
            cleanup_status=cleanup_status,
            pending_cleanup_count=pending_cleanup,
        )
        return response
