"""SQLAlchemy ORM models for Phase 4.3 durable storage metadata, lineage, and recovery."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from analystflow.infrastructure.database.base import Base, UTCDateTime
from analystflow.repositories import identity_models as _identity_models  # noqa: F401
from analystflow.repositories import (  # noqa: F401
    workspace_project_models as _workspace_project_models,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ArtifactModel(Base):
    """Durable physical storage catalog linking verified storage keys to DB lifecycle state."""

    __tablename__ = "artifacts"
    __table_args__ = (
        CheckConstraint(
            "category IN ('original_dataset', 'dataset_version', 'result_artifact', "
            "'chart_artifact', 'report_artifact', 'passport_artifact')",
            name="valid_category",
        ),
        CheckConstraint("size_bytes >= 0", name="non_negative_size_bytes"),
        CheckConstraint("length(sha256) = 64", name="sha256_hex_length"),
        CheckConstraint(
            "lifecycle_state IN ('finalized', 'available', 'orphaned', 'deleted')",
            name="valid_lifecycle_state",
        ),
        CheckConstraint(
            "lifecycle_state != 'available' OR available_at IS NOT NULL",
            name="available_requires_timestamp",
        ),
        Index(
            "ix_artifacts_ws_proj_state",
            "workspace_id",
            "project_id",
            "lifecycle_state",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    display_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_state: Mapped[str] = mapped_column(String(32), nullable=False, default="finalized")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    available_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class DatasetModel(Base):
    """Project-owned logical dataset entity referencing an immutable V0 original artifact."""

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint("source_format IN ('csv', 'xlsx')", name="valid_source_format"),
        CheckConstraint(
            "status IN ('pending', 'active', 'error', 'deleted')",
            name="valid_status",
        ),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index("ix_datasets_ws_proj_created", "workspace_id", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    original_artifact_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("artifacts.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    source_format: Mapped[str] = mapped_column(String(16), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    active_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class WorksheetSelectionModel(Base):
    """Persisted XLSX sheet selection and header rules bridging V0 originals to V1 versions."""

    __tablename__ = "worksheet_selections"
    __table_args__ = (
        CheckConstraint("sheet_index >= 0", name="non_negative_sheet_index"),
        CheckConstraint("header_row_index >= 0", name="non_negative_header_row_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("datasets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sheet_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sheet_index: Mapped[int] = mapped_column(Integer, nullable=False)
    header_row_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    parser_summary_json: Mapped[str | None] = mapped_column(String(4000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class DatasetVersionModel(Base):
    """Immutable V1+ dataset version lineage record pointing to materialized version bytes."""

    __tablename__ = "dataset_versions"
    __table_args__ = (
        CheckConstraint("version_number >= 1", name="positive_version_number"),
        CheckConstraint("row_count >= 0", name="non_negative_row_count"),
        CheckConstraint("column_count >= 0", name="non_negative_column_count"),
        UniqueConstraint(
            "dataset_id",
            "version_number",
            name="uq_dataset_versions_dataset_version_number",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("datasets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    worksheet_selection_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("worksheet_selections.id", ondelete="RESTRICT"),
        nullable=True,
    )
    artifact_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("artifacts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    schema_json: Mapped[str] = mapped_column(String(16000), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    column_count: Mapped[int] = mapped_column(Integer, nullable=False)
    is_restoration: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)


class CreationIntentModel(Base):
    """Write-ahead storage intent enabling crash recovery and cross-process quota leases."""

    __tablename__ = "creation_intents"
    __table_args__ = (
        CheckConstraint(
            "category IN ('original_dataset', 'dataset_version', 'result_artifact', "
            "'chart_artifact', 'report_artifact', 'passport_artifact')",
            name="valid_category",
        ),
        CheckConstraint("reserved_bytes >= 0", name="non_negative_reserved_bytes"),
        CheckConstraint(
            "actual_bytes IS NULL OR actual_bytes >= 0",
            name="non_negative_actual_bytes",
        ),
        CheckConstraint(
            "pool IN ('staging', 'temp', 'permanent')",
            name="valid_pool",
        ),
        CheckConstraint(
            "state IN ('reserved', 'staging', 'verified', 'finalized', "
            "'committed', 'reconciled', 'aborted', 'orphaned')",
            name="valid_state",
        ),
        Index(
            "ix_creation_intents_ws_proj_state",
            "workspace_id",
            "project_id",
            "state",
        ),
        Index("ix_creation_intents_state_lease", "state", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
    )
    actor_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    staging_id: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True)
    reserved_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    actual_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actual_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pool: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="reserved")
    lease_expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class ArtifactReferenceModel(Base):
    """Workspace-scoped logical owner reference preventing premature physical artifact deletion."""

    __tablename__ = "artifact_references"
    __table_args__ = (
        CheckConstraint(
            "owner_type IN ('dataset_original', 'dataset_version', 'result', "
            "'chart', 'report', 'passport', 'restoration')",
            name="valid_owner_type",
        ),
        UniqueConstraint(
            "artifact_id",
            "owner_type",
            "owner_entity_id",
            name="uq_artifact_references_owner",
        ),
        Index("ix_artifact_references_ws_proj", "workspace_id", "project_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("artifacts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_type: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
