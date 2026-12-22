"""SQLAlchemy ORM models for Phase 4.5 durable jobs, job attempts, and dataset profiles."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from analystflow.infrastructure.database.base import Base, UTCDateTime
from analystflow.repositories import identity_models as _identity_models  # noqa: F401
from analystflow.repositories import storage_models as _storage_models  # noqa: F401
from analystflow.repositories import (  # noqa: F401
    workspace_project_models as _workspace_project_models,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class JobModel(Base):
    """Durable project-owned job supporting pre-workflow profiling (`workflow_id=NULL`)."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(
            "job_type IN ('profile_dataset_version', 'execute_transformation', "
            "'execute_analytical_plan')",
            name="valid_job_type",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="valid_status",
        ),
        CheckConstraint("fencing_token >= 1", name="positive_fencing_token"),
        CheckConstraint("attempt_count >= 0", name="non_negative_attempt_count"),
        CheckConstraint("max_attempts >= 1", name="positive_max_attempts"),
        CheckConstraint("row_version >= 1", name="positive_row_version"),
        Index(
            "ix_jobs_ws_proj_status_created", "workspace_id", "project_id", "status", "created_at"
        ),
        Index("ix_jobs_dataset_version_type", "dataset_version_id", "job_type"),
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
    # Nullable per DATABASE_DESIGN.md so pre-workflow ingestion/profiling/planning execute cleanly.
    # ForeignKey to `workflows.id` attaches once Phase 5 introduces `workflows`.
    workflow_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    dataset_version_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class JobAttemptModel(Base):
    """Per-attempt execution log binding attempt numbers and fencing tokens to durable jobs."""

    __tablename__ = "job_attempts"
    __table_args__ = (
        CheckConstraint("attempt_number >= 1", name="positive_attempt_number"),
        CheckConstraint("fencing_token >= 1", name="positive_fencing_token"),
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="valid_status"),
        UniqueConstraint("job_id", "attempt_number", name="uq_job_attempts_job_attempt"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="RESTRICT"),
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
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="running")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class DatasetProfileModel(Base):
    """Persisted deterministic dataset profile and quality assessment per immutable version."""

    __tablename__ = "dataset_profiles"
    __table_args__ = (
        CheckConstraint("row_count >= 0", name="non_negative_row_count"),
        CheckConstraint("column_count >= 0", name="non_negative_column_count"),
        CheckConstraint("exact_duplicate_rows >= 0", name="non_negative_duplicate_rows"),
        CheckConstraint("duplicate_row_rate >= 0.0", name="non_negative_duplicate_rate"),
        CheckConstraint("rows_with_missing_count >= 0", name="non_negative_rows_missing"),
        CheckConstraint("total_missing_cells >= 0", name="non_negative_missing_cells"),
        CheckConstraint("constant_column_count >= 0", name="non_negative_constant_cols"),
        CheckConstraint("empty_column_count >= 0", name="non_negative_empty_cols"),
        CheckConstraint("potential_pii_column_count >= 0", name="non_negative_pii_cols"),
        CheckConstraint(
            "quality_status IN ('good', 'warnings', 'issues_detected')",
            name="valid_quality_status",
        ),
        Index("ix_dataset_profiles_ws_proj", "workspace_id", "project_id"),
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
    dataset_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("datasets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    dataset_version_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    job_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("jobs.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    profile_artifact_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("artifacts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    column_count: Mapped[int] = mapped_column(Integer, nullable=False)
    exact_duplicate_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_row_rate: Mapped[float] = mapped_column(Float, nullable=False)
    rows_with_missing_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_missing_cells: Mapped[int] = mapped_column(Integer, nullable=False)
    constant_column_count: Mapped[int] = mapped_column(Integer, nullable=False)
    empty_column_count: Mapped[int] = mapped_column(Integer, nullable=False)
    potential_pii_column_count: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_status: Mapped[str] = mapped_column(String(32), nullable=False)
    profile_json: Mapped[str] = mapped_column(Text, nullable=False)
    quality_json: Mapped[str] = mapped_column(Text, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=_utc_now)
