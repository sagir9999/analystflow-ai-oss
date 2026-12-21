"""Approved Core MVP project management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from analystflow.api.dependencies import get_current_user
from analystflow.domain.identity import AuthenticatedUser
from analystflow.domain.workspace_project import (
    ProjectCreateRequest,
    ProjectListResponse,
    ProjectRead,
    ProjectUpdateRequest,
)
from analystflow.infrastructure.database import get_db_session
from analystflow.services.project_service import (
    create_project,
    get_project,
    list_projects,
    update_project,
)

projects_router = APIRouter(prefix="/projects", tags=["projects"])


@projects_router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new project in the authenticated user's personal workspace",
)
def create_project_endpoint(
    payload: ProjectCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db_session),  # noqa: B008
) -> ProjectRead:
    """Create a project scoped server-side to the current user's active workspace."""
    return create_project(session, current_user, payload)


@projects_router.get(
    "",
    response_model=ProjectListResponse,
    summary="List projects in the authenticated user's personal workspace",
)
def list_projects_endpoint(
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db_session),  # noqa: B008
) -> ProjectListResponse:
    """List projects owned by the authenticated user using cursor pagination."""
    return list_projects(session, current_user, cursor=cursor, limit=limit)


@projects_router.get(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Get a single authorized project by ID",
)
def get_project_endpoint(
    project_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db_session),  # noqa: B008
) -> ProjectRead:
    """Retrieve a project owned by the current user (404 across tenant boundaries)."""
    return get_project(session, current_user, project_id=project_id)


@projects_router.patch(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Update allowlisted project metadata with row-version concurrency control",
)
def update_project_endpoint(
    project_id: str,
    payload: ProjectUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db_session),  # noqa: B008
) -> ProjectRead:
    """Update allowlisted project metadata fields with atomic `expected_row_version` check."""
    return update_project(session, current_user, project_id=project_id, payload=payload)
