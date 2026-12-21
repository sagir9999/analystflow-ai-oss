"""Approved Core MVP workspace API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from analystflow.api.dependencies import get_current_user
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.workspace_project import WorkspaceListResponse, WorkspaceRead
from analystflow.infrastructure.database import get_db_session
from analystflow.services.workspace_service import get_user_workspace, list_user_workspaces

workspaces_router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@workspaces_router.get(
    "",
    response_model=WorkspaceListResponse,
    summary="List authorized workspaces owned by the current user",
)
def list_workspaces_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db_session),  # noqa: B008
) -> WorkspaceListResponse:
    """List personal workspaces owned strictly by the authenticated user."""
    return list_user_workspaces(session, current_user, limit=limit)


@workspaces_router.get(
    "/{workspace_id}",
    response_model=WorkspaceRead,
    summary="Get an authorized workspace by ID",
)
def get_workspace_endpoint(
    workspace_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db_session),  # noqa: B008
) -> WorkspaceRead:
    """Retrieve a personal workspace only when owned by the current user."""
    return get_user_workspace(session, current_user, workspace_id=workspace_id)
