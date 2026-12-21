"""Application workspace service enforcing server-verified personal ownership."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from analystflow.core.errors import ResourceNotFoundError, ValidationAppError
from analystflow.domain.identity import (
    AuthenticatedUser,
    Permission,
    ResourceOwnershipContext,
)
from analystflow.domain.workspace_project import WorkspaceListResponse, WorkspaceRead
from analystflow.repositories.workspace_project_repository import WorkspaceRepository
from analystflow.services.authorization import require_authorized


def _validate_uuid(raw_id: str, label: str) -> str:
    try:
        return str(uuid.UUID(raw_id))
    except ValueError as exc:
        raise ValidationAppError(f"Invalid {label} UUID identifier.") from exc


def list_user_workspaces(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    limit: int = 20,
) -> WorkspaceListResponse:
    """Return workspaces owned strictly by the authenticated user."""
    require_authorized(current_user, Permission.WORKSPACE_READ)
    rows = WorkspaceRepository(session).list_for_owner(current_user.user_id, limit=limit + 1)
    has_more = len(rows) > limit
    items = [WorkspaceRead.model_validate(row) for row in rows[:limit]]
    next_cursor = items[-1].id if has_more and items else None
    return WorkspaceListResponse(
        items=items,
        cursor=next_cursor,
        limit=limit,
        has_more=has_more,
    )


def get_user_workspace(
    session: Session,
    current_user: AuthenticatedUser,
    *,
    workspace_id: str,
) -> WorkspaceRead:
    """Load an owned workspace, returning 404 to conceal cross-tenant existence."""
    normalized_id = _validate_uuid(workspace_id, "workspace_id")
    require_authorized(current_user, Permission.WORKSPACE_READ)

    workspace = WorkspaceRepository(session).get_by_id_and_owner(
        workspace_id=normalized_id,
        owner_user_id=current_user.user_id,
    )
    if workspace is None:
        raise ResourceNotFoundError("Workspace was not found.")

    require_authorized(
        current_user,
        Permission.WORKSPACE_READ,
        ownership=ResourceOwnershipContext(
            owner_user_id=workspace.owner_user_id,
            workspace_id=workspace.id,
            require_workspace_match=True,
        ),
    )
    return WorkspaceRead.model_validate(workspace)
