"""Parameterized repositories for Phase 4.3 durable storage metadata and quota accounting."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.orm import Session

from analystflow.repositories.storage_models import (
    ArtifactModel,
    ArtifactReferenceModel,
    CreationIntentModel,
    DatasetModel,
    DatasetVersionModel,
    WorksheetSelectionModel,
)
from analystflow.repositories.workspace_project_models import ProjectModel

_ACTIVE_INTENT_STATES = ("reserved", "staging", "verified", "finalized")
_LIVE_ARTIFACT_STATES = ("finalized", "available")


class StorageMetadataRepository:
    """Tenant-scoped SQLAlchemy repository for artifacts, datasets, lineage, and intents."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def lock_project_row(
        self,
        *,
        project_id: str,
        workspace_id: str,
        include_deleted: bool = False,
    ) -> ProjectModel | None:
        """Load owned project row; acquires row lock on dialects supporting SELECT FOR UPDATE."""
        stmt = select(ProjectModel).where(
            ProjectModel.id == project_id,
            ProjectModel.workspace_id == workspace_id,
        )
        if not include_deleted:
            stmt = stmt.where(ProjectModel.status != "deleted")
        stmt = stmt.with_for_update()
        return self._session.scalars(stmt).first()

    def sum_committed_project_bytes(self, *, workspace_id: str, project_id: str) -> int:
        """Return durable finalized/available bytes owned by a single workspace project."""
        stmt = select(func.coalesce(func.sum(ArtifactModel.size_bytes), 0)).where(
            ArtifactModel.workspace_id == workspace_id,
            ArtifactModel.project_id == project_id,
            ArtifactModel.lifecycle_state.in_(_LIVE_ARTIFACT_STATES),
        )
        return int(self._session.scalar(stmt) or 0)

    def sum_reserved_project_bytes(self, *, workspace_id: str, project_id: str) -> int:
        """Return active write-ahead intent bytes reserved inside a project."""
        stmt = select(func.coalesce(func.sum(CreationIntentModel.reserved_bytes), 0)).where(
            CreationIntentModel.workspace_id == workspace_id,
            CreationIntentModel.project_id == project_id,
            CreationIntentModel.state.in_(_ACTIVE_INTENT_STATES),
            CreationIntentModel.pool.in_(("staging", "permanent")),
        )
        return int(self._session.scalar(stmt) or 0)

    def sum_committed_runtime_bytes(self) -> int:
        """Return total durable finalized/available bytes across the runtime database."""
        stmt = select(func.coalesce(func.sum(ArtifactModel.size_bytes), 0)).where(
            ArtifactModel.lifecycle_state.in_(_LIVE_ARTIFACT_STATES),
        )
        return int(self._session.scalar(stmt) or 0)

    def sum_reserved_runtime_bytes(self) -> int:
        """Return total active write-ahead reserved bytes across the runtime database."""
        stmt = select(func.coalesce(func.sum(CreationIntentModel.reserved_bytes), 0)).where(
            CreationIntentModel.state.in_(_ACTIVE_INTENT_STATES),
        )
        return int(self._session.scalar(stmt) or 0)

    def sum_active_temp_reserved_bytes(self) -> int:
        """Return total active write-ahead temporary-pool reserved bytes."""
        stmt = select(func.coalesce(func.sum(CreationIntentModel.reserved_bytes), 0)).where(
            CreationIntentModel.pool == "temp",
            CreationIntentModel.state.in_(_ACTIVE_INTENT_STATES),
        )
        return int(self._session.scalar(stmt) or 0)

    def add_creation_intent(self, intent: CreationIntentModel) -> None:
        self._session.add(intent)
        self._session.flush()

    def get_intent_by_id_and_scope(
        self, *, intent_id: str, workspace_id: str, project_id: str | None = None
    ) -> CreationIntentModel | None:
        stmt = select(CreationIntentModel).where(
            CreationIntentModel.id == intent_id,
            CreationIntentModel.workspace_id == workspace_id,
        )
        if project_id is not None:
            stmt = stmt.where(CreationIntentModel.project_id == project_id)
        return self._session.scalars(stmt).first()

    def list_incomplete_intents_for_workspace(
        self,
        *,
        workspace_id: str,
        project_id: str | None,
        cutoff_utc: datetime | None,
    ) -> list[CreationIntentModel]:
        stmt = select(CreationIntentModel).where(
            CreationIntentModel.workspace_id == workspace_id,
            CreationIntentModel.state.in_(_ACTIVE_INTENT_STATES),
        )
        if project_id is not None:
            stmt = stmt.where(CreationIntentModel.project_id == project_id)
        if cutoff_utc is not None:
            stmt = stmt.where(CreationIntentModel.lease_expires_at <= cutoff_utc)
        stmt = stmt.order_by(CreationIntentModel.created_at.asc(), CreationIntentModel.id.asc())
        return list(self._session.scalars(stmt).all())

    def add_artifact(self, artifact: ArtifactModel) -> None:
        self._session.add(artifact)
        self._session.flush()

    def get_artifact_by_id_and_scope(
        self, *, artifact_id: str, workspace_id: str, project_id: str | None = None
    ) -> ArtifactModel | None:
        stmt = select(ArtifactModel).where(
            ArtifactModel.id == artifact_id,
            ArtifactModel.workspace_id == workspace_id,
        )
        if project_id is not None:
            stmt = stmt.where(ArtifactModel.project_id == project_id)
        return self._session.scalars(stmt).first()

    def get_artifact_by_storage_key(self, *, storage_key: str) -> ArtifactModel | None:
        stmt = select(ArtifactModel).where(ArtifactModel.storage_key == storage_key)
        return self._session.scalars(stmt).first()

    def list_available_artifacts_for_project(
        self, *, workspace_id: str, project_id: str
    ) -> list[ArtifactModel]:
        stmt = (
            select(ArtifactModel)
            .where(
                ArtifactModel.workspace_id == workspace_id,
                ArtifactModel.project_id == project_id,
                ArtifactModel.lifecycle_state == "available",
            )
            .order_by(ArtifactModel.created_at.desc(), ArtifactModel.id.desc())
        )
        return list(self._session.scalars(stmt).all())

    def add_artifact_reference(self, ref: ArtifactReferenceModel) -> None:
        self._session.add(ref)
        self._session.flush()

    def list_artifact_references(
        self, *, artifact_id: str, workspace_id: str
    ) -> list[ArtifactReferenceModel]:
        stmt = select(ArtifactReferenceModel).where(
            ArtifactReferenceModel.artifact_id == artifact_id,
            ArtifactReferenceModel.workspace_id == workspace_id,
        )
        return list(self._session.scalars(stmt).all())

    def count_artifact_references_any_scope(self, *, artifact_id: str) -> int:
        stmt = select(func.count(ArtifactReferenceModel.id)).where(
            ArtifactReferenceModel.artifact_id == artifact_id
        )
        return int(self._session.scalar(stmt) or 0)

    def add_dataset(self, dataset: DatasetModel) -> None:
        self._session.add(dataset)
        self._session.flush()

    def get_dataset_by_id_and_scope(
        self, *, dataset_id: str, workspace_id: str, project_id: str | None = None
    ) -> DatasetModel | None:
        stmt = select(DatasetModel).where(
            DatasetModel.id == dataset_id,
            DatasetModel.workspace_id == workspace_id,
        )
        if project_id is not None:
            stmt = stmt.where(DatasetModel.project_id == project_id)
        return self._session.scalars(stmt).first()

    def list_datasets_for_project(
        self,
        *,
        workspace_id: str,
        project_id: str,
        limit: int,
        after_created_at: datetime | None = None,
        after_id: str | None = None,
    ) -> list[DatasetModel]:
        stmt = select(DatasetModel).where(
            DatasetModel.workspace_id == workspace_id,
            DatasetModel.project_id == project_id,
            DatasetModel.status != "deleted",
        )
        if after_created_at is not None and after_id is not None:
            stmt = stmt.where(
                tuple_(DatasetModel.created_at, DatasetModel.id) < (after_created_at, after_id)
            )
        stmt = stmt.order_by(DatasetModel.created_at.desc(), DatasetModel.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    def add_worksheet_selection(self, selection: WorksheetSelectionModel) -> None:
        self._session.add(selection)
        self._session.flush()

    def get_worksheet_selection_by_id_and_scope(
        self, *, selection_id: str, workspace_id: str, dataset_id: str
    ) -> WorksheetSelectionModel | None:
        stmt = select(WorksheetSelectionModel).where(
            WorksheetSelectionModel.id == selection_id,
            WorksheetSelectionModel.workspace_id == workspace_id,
            WorksheetSelectionModel.dataset_id == dataset_id,
        )
        return self._session.scalars(stmt).first()

    def add_dataset_version(self, version: DatasetVersionModel) -> None:
        self._session.add(version)
        self._session.flush()

    def get_dataset_version_by_id_and_scope(
        self, *, version_id: str, workspace_id: str, dataset_id: str | None = None
    ) -> DatasetVersionModel | None:
        stmt = select(DatasetVersionModel).where(
            DatasetVersionModel.id == version_id,
            DatasetVersionModel.workspace_id == workspace_id,
        )
        if dataset_id is not None:
            stmt = stmt.where(DatasetVersionModel.dataset_id == dataset_id)
        return self._session.scalars(stmt).first()

    def list_versions_for_dataset(
        self, *, dataset_id: str, workspace_id: str
    ) -> list[DatasetVersionModel]:
        stmt = (
            select(DatasetVersionModel)
            .where(
                DatasetVersionModel.dataset_id == dataset_id,
                DatasetVersionModel.workspace_id == workspace_id,
            )
            .order_by(DatasetVersionModel.version_number.asc(), DatasetVersionModel.id.asc())
        )
        return list(self._session.scalars(stmt).all())

    def get_max_dataset_version_number(self, *, dataset_id: str) -> int:
        stmt = select(func.coalesce(func.max(DatasetVersionModel.version_number), 0)).where(
            DatasetVersionModel.dataset_id == dataset_id
        )
        return int(self._session.scalar(stmt) or 0)

    def count_dataset_references_to_artifact(self, *, artifact_id: str) -> int:
        orig_count = int(
            self._session.scalar(
                select(func.count(DatasetModel.id)).where(
                    DatasetModel.original_artifact_id == artifact_id
                )
            )
            or 0
        )
        ver_count = int(
            self._session.scalar(
                select(func.count(DatasetVersionModel.id)).where(
                    DatasetVersionModel.artifact_id == artifact_id
                )
            )
            or 0
        )
        return orig_count + ver_count

    def count_live_dataset_references_to_artifact(
        self, *, artifact_id: str, exclude_dataset_id: str | None = None
    ) -> int:
        """Count references to an artifact from non-deleted datasets and their versions."""
        orig_stmt = select(func.count(DatasetModel.id)).where(
            DatasetModel.original_artifact_id == artifact_id,
            DatasetModel.status != "deleted",
        )
        ver_stmt = (
            select(func.count(DatasetVersionModel.id))
            .join(DatasetModel, DatasetModel.id == DatasetVersionModel.dataset_id)
            .where(
                DatasetVersionModel.artifact_id == artifact_id,
                DatasetModel.status != "deleted",
            )
        )
        if exclude_dataset_id is not None:
            orig_stmt = orig_stmt.where(DatasetModel.id != exclude_dataset_id)
            ver_stmt = ver_stmt.where(DatasetVersionModel.dataset_id != exclude_dataset_id)
        return int(self._session.scalar(orig_stmt) or 0) + int(self._session.scalar(ver_stmt) or 0)

    def count_external_artifact_references(
        self, *, artifact_id: str, allowed_owner_ids: set[str]
    ) -> int:
        """Count artifact_references rows owned by entities outside the given dataset tree."""
        stmt = select(func.count(ArtifactReferenceModel.id)).where(
            ArtifactReferenceModel.artifact_id == artifact_id,
            ArtifactReferenceModel.owner_entity_id.not_in(allowed_owner_ids),
        )
        return int(self._session.scalar(stmt) or 0)

    def delete_artifact_references_for_owners(
        self, *, workspace_id: str, owner_entity_ids: set[str]
    ) -> int:
        """Delete workspace-scoped artifact_references rows owned solely by a deleted dataset."""
        if not owner_entity_ids:
            return 0
        stmt = delete(ArtifactReferenceModel).where(
            ArtifactReferenceModel.workspace_id == workspace_id,
            ArtifactReferenceModel.owner_entity_id.in_(owner_entity_ids),
            ArtifactReferenceModel.owner_type.in_(
                ("dataset_original", "dataset_version", "restoration")
            ),
        )
        result = self._session.execute(stmt)
        return int(getattr(result, "rowcount", 0) or 0)
