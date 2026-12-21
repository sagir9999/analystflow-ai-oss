"""Create Phase 4.5 durable jobs, job attempts, and dataset_profiles tables.

Revision ID: 0005_dataset_profiling_foundation
Revises: 0004_storage_metadata_foundation
Create Date: 2026-12-20 12:30:00+00:00

Notes:
- Creates `jobs`, `job_attempts`, and `dataset_profiles` enforcing project/workspace FKs
  (`ondelete='RESTRICT'`) and nullable `workflow_id` per DATABASE_DESIGN.md.
- Preserves all existing Phase 3 and Phase 4.3/4.4 records untouched.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_dataset_profiling_foundation"
down_revision: str | Sequence[str] | None = "0004_storage_metadata_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `jobs`, `job_attempts`, and `dataset_profiles` tables."""
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("dataset_version_id", sa.String(length=36), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("job_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("fencing_token", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "job_type IN ('profile_dataset_version')", name=op.f("ck_jobs_valid_job_type")
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name=op.f("ck_jobs_valid_status"),
        ),
        sa.CheckConstraint("fencing_token >= 1", name=op.f("ck_jobs_positive_fencing_token")),
        sa.CheckConstraint("attempt_count >= 0", name=op.f("ck_jobs_non_negative_attempt_count")),
        sa.CheckConstraint("max_attempts >= 1", name=op.f("ck_jobs_positive_max_attempts")),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_jobs_positive_row_version")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_jobs_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_jobs_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_jobs_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_jobs_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(op.f("ix_jobs_workspace_id"), "jobs", ["workspace_id"], unique=False)
    op.create_index(op.f("ix_jobs_project_id"), "jobs", ["project_id"], unique=False)
    op.create_index(op.f("ix_jobs_workflow_id"), "jobs", ["workflow_id"], unique=False)
    op.create_index(
        op.f("ix_jobs_dataset_version_id"), "jobs", ["dataset_version_id"], unique=False
    )
    op.create_index(
        op.f("ix_jobs_created_by_user_id"), "jobs", ["created_by_user_id"], unique=False
    )
    op.create_index(
        "ix_jobs_ws_proj_status_created",
        "jobs",
        ["workspace_id", "project_id", "status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_jobs_dataset_version_type",
        "jobs",
        ["dataset_version_id", "job_type"],
        unique=False,
    )

    op.create_table(
        "job_attempts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("fencing_token", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "attempt_number >= 1", name=op.f("ck_job_attempts_positive_attempt_number")
        ),
        sa.CheckConstraint(
            "fencing_token >= 1", name=op.f("ck_job_attempts_positive_fencing_token")
        ),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name=op.f("ck_job_attempts_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_job_attempts_job_id_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_job_attempts_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_job_attempts_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_attempts")),
        sa.UniqueConstraint("job_id", "attempt_number", name="uq_job_attempts_job_attempt"),
    )
    op.create_index(op.f("ix_job_attempts_job_id"), "job_attempts", ["job_id"], unique=False)

    op.create_table(
        "dataset_profiles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_version_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("profile_artifact_id", sa.String(length=36), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("column_count", sa.Integer(), nullable=False),
        sa.Column("exact_duplicate_rows", sa.Integer(), nullable=False),
        sa.Column("duplicate_row_rate", sa.Float(), nullable=False),
        sa.Column("rows_with_missing_count", sa.Integer(), nullable=False),
        sa.Column("total_missing_cells", sa.Integer(), nullable=False),
        sa.Column("constant_column_count", sa.Integer(), nullable=False),
        sa.Column("empty_column_count", sa.Integer(), nullable=False),
        sa.Column("potential_pii_column_count", sa.Integer(), nullable=False),
        sa.Column("quality_status", sa.String(length=32), nullable=False),
        sa.Column("profile_json", sa.Text(), nullable=False),
        sa.Column("quality_json", sa.Text(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "row_count >= 0", name=op.f("ck_dataset_profiles_non_negative_row_count")
        ),
        sa.CheckConstraint(
            "column_count >= 0", name=op.f("ck_dataset_profiles_non_negative_column_count")
        ),
        sa.CheckConstraint(
            "exact_duplicate_rows >= 0",
            name=op.f("ck_dataset_profiles_non_negative_duplicate_rows"),
        ),
        sa.CheckConstraint(
            "duplicate_row_rate >= 0.0",
            name=op.f("ck_dataset_profiles_non_negative_duplicate_rate"),
        ),
        sa.CheckConstraint(
            "rows_with_missing_count >= 0",
            name=op.f("ck_dataset_profiles_non_negative_rows_missing"),
        ),
        sa.CheckConstraint(
            "total_missing_cells >= 0",
            name=op.f("ck_dataset_profiles_non_negative_missing_cells"),
        ),
        sa.CheckConstraint(
            "constant_column_count >= 0",
            name=op.f("ck_dataset_profiles_non_negative_constant_cols"),
        ),
        sa.CheckConstraint(
            "empty_column_count >= 0",
            name=op.f("ck_dataset_profiles_non_negative_empty_cols"),
        ),
        sa.CheckConstraint(
            "potential_pii_column_count >= 0",
            name=op.f("ck_dataset_profiles_non_negative_pii_cols"),
        ),
        sa.CheckConstraint(
            "quality_status IN ('good', 'warnings', 'issues_detected')",
            name=op.f("ck_dataset_profiles_valid_quality_status"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_dataset_profiles_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_dataset_profiles_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_dataset_profiles_dataset_id_datasets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_dataset_profiles_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_dataset_profiles_job_id_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["profile_artifact_id"],
            ["artifacts.id"],
            name=op.f("fk_dataset_profiles_profile_artifact_id_artifacts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_profiles")),
        sa.UniqueConstraint(
            "dataset_version_id", name=op.f("uq_dataset_profiles_dataset_version_id")
        ),
        sa.UniqueConstraint("job_id", name=op.f("uq_dataset_profiles_job_id")),
    )
    op.create_index(
        op.f("ix_dataset_profiles_workspace_id"), "dataset_profiles", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_dataset_profiles_project_id"), "dataset_profiles", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_dataset_profiles_dataset_id"), "dataset_profiles", ["dataset_id"], unique=False
    )
    op.create_index(
        "ix_dataset_profiles_ws_proj",
        "dataset_profiles",
        ["workspace_id", "project_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop Phase 4.5 tables in reverse dependency order."""
    op.drop_index("ix_dataset_profiles_ws_proj", table_name="dataset_profiles")
    op.drop_index(op.f("ix_dataset_profiles_dataset_id"), table_name="dataset_profiles")
    op.drop_index(op.f("ix_dataset_profiles_project_id"), table_name="dataset_profiles")
    op.drop_index(op.f("ix_dataset_profiles_workspace_id"), table_name="dataset_profiles")
    op.drop_table("dataset_profiles")

    op.drop_index(op.f("ix_job_attempts_job_id"), table_name="job_attempts")
    op.drop_table("job_attempts")

    op.drop_index("ix_jobs_dataset_version_type", table_name="jobs")
    op.drop_index("ix_jobs_ws_proj_status_created", table_name="jobs")
    op.drop_index(op.f("ix_jobs_created_by_user_id"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_dataset_version_id"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_workflow_id"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_project_id"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_workspace_id"), table_name="jobs")
    op.drop_table("jobs")
