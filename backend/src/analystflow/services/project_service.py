"""Application project management service enforcing workspace-scoped isolation."""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from analystflow.core.errors import (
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
    ProjectListResponse,
    ProjectRead,
    ProjectUpdateRequest,
)
from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel
from analystflow.repositories.workspace_project_repository import (
    ProjectRepository,
    WorkspaceRepository,
)
from analystflow.services.authorization import require_authorized

_logger = get_logger("analystflow.services.projects")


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
