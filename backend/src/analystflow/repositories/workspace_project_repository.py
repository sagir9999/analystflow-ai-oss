"""Parameterized repositories for personal workspaces and Core MVP projects."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import CursorResult, select, tuple_, update
from sqlalchemy.orm import Session

from analystflow.repositories.workspace_project_models import ProjectModel, WorkspaceModel


class WorkspaceRepository:
    """Data-access repository for `workspaces` without implicit transaction commits."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, workspace_id: str) -> WorkspaceModel | None:
        """Load a workspace by ID strictly for internal provisioning conflict checks."""
        stmt = select(WorkspaceModel).where(WorkspaceModel.id == workspace_id)
        return self._session.scalars(stmt).first()

    def get_by_id_and_owner(
        self, *, workspace_id: str, owner_user_id: str
    ) -> WorkspaceModel | None:
        """Load a workspace only when owned by `owner_user_id`."""
        stmt = select(WorkspaceModel).where(
            WorkspaceModel.id == workspace_id,
            WorkspaceModel.owner_user_id == owner_user_id,
        )
        return self._session.scalars(stmt).first()

    def get_personal_workspace_for_owner(self, owner_user_id: str) -> WorkspaceModel | None:
        """Load the unique personal workspace owned by `owner_user_id`."""
        stmt = select(WorkspaceModel).where(WorkspaceModel.owner_user_id == owner_user_id)
        return self._session.scalars(stmt).first()

    def list_for_owner(self, owner_user_id: str, *, limit: int) -> list[WorkspaceModel]:
        """List workspaces owned strictly by `owner_user_id` in deterministic order."""
        stmt = (
            select(WorkspaceModel)
            .where(WorkspaceModel.owner_user_id == owner_user_id)
            .order_by(WorkspaceModel.created_at.desc(), WorkspaceModel.id.desc())
            .limit(limit)
        )
        return list(self._session.scalars(stmt).all())

    def add(self, workspace: WorkspaceModel) -> None:
        """Stage a new workspace inside the active service transaction."""
        self._session.add(workspace)
        self._session.flush()


class ProjectRepository:
    """Tenant-scoped data-access repository for `projects` without implicit commits."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, project: ProjectModel) -> None:
        """Stage a new project inside the active service transaction."""
        self._session.add(project)
        self._session.flush()

    def list_for_workspace(
        self,
        *,
        workspace_id: str,
        limit: int,
        after_created_at: datetime | None = None,
        after_id: str | None = None,
    ) -> list[ProjectModel]:
        """List non-deleted workspace projects ordered newest-first via keyset cursors."""
        stmt = select(ProjectModel).where(
            ProjectModel.workspace_id == workspace_id,
            ProjectModel.status != "deleted",
        )
        if after_created_at is not None and after_id is not None:
            stmt = stmt.where(
                tuple_(ProjectModel.created_at, ProjectModel.id) < (after_created_at, after_id)
            )
        stmt = stmt.order_by(ProjectModel.created_at.desc(), ProjectModel.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    def get_by_id_and_workspace(
        self,
        *,
        project_id: str,
        workspace_id: str,
        include_deleted: bool = False,
    ) -> ProjectModel | None:
        """Load a project only when owned by the specified workspace."""
        stmt = select(ProjectModel).where(
            ProjectModel.id == project_id,
            ProjectModel.workspace_id == workspace_id,
        )
        if not include_deleted:
            stmt = stmt.where(ProjectModel.status != "deleted")
        return self._session.scalars(stmt).first()

    def update_with_expected_version(
        self,
        *,
        project_id: str,
        workspace_id: str,
        expected_row_version: int,
        values: dict[str, object],
    ) -> int:
        """Atomically update allowlisted project metadata when row_version matches."""
        stmt = (
            update(ProjectModel)
            .where(
                ProjectModel.id == project_id,
                ProjectModel.workspace_id == workspace_id,
                ProjectModel.status != "deleted",
                ProjectModel.row_version == expected_row_version,
            )
            .values(
                **values,
                row_version=ProjectModel.row_version + 1,
                updated_at=datetime.now(UTC),
            )
        )
        result = cast(CursorResult[Any], self._session.execute(stmt))
        return int(result.rowcount or 0)
