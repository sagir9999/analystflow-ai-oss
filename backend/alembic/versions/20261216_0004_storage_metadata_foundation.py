"""Create Phase 4.3 durable storage metadata, dataset lineage, and recovery tables.

Revision ID: 0004_storage_metadata_foundation
Revises: 0003_workspace_project_foundation
Create Date: 2026-12-16 10:15:00+00:00

Notes:
- Creates `artifacts`, `datasets`, `worksheet_selections`, `dataset_versions`,
  `creation_intents`, and `artifact_references` with workspace/project ownership FKs.
- Preserves all existing `users`, `user_identities`, `workspaces`, and `projects` rows.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_storage_metadata_foundation"
down_revision: str | Sequence[str] | None = "0003_workspace_project_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Phase 4.3 durable storage metadata and write-ahead reconciliation tables."""
    op.create_table(
        "artifacts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("display_filename", sa.String(length=255), nullable=True),
        sa.Column("content_type", sa.String(length=120), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "category IN ('original_dataset', 'dataset_version', 'result_artifact', "
            "'chart_artifact', 'report_artifact', 'passport_artifact')",
            name=op.f("ck_artifacts_valid_category"),
        ),
        sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_artifacts_non_negative_size_bytes")),
        sa.CheckConstraint("length(sha256) = 64", name=op.f("ck_artifacts_sha256_hex_length")),
        sa.CheckConstraint(
            "lifecycle_state IN ('finalized', 'available', 'orphaned', 'deleted')",
            name=op.f("ck_artifacts_valid_lifecycle_state"),
        ),
        sa.CheckConstraint(
            "lifecycle_state != 'available' OR available_at IS NOT NULL",
            name=op.f("ck_artifacts_available_requires_timestamp"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_artifacts_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_artifacts_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_artifacts_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifacts")),
        sa.UniqueConstraint("storage_key", name=op.f("uq_artifacts_storage_key")),
    )
    op.create_index(op.f("ix_artifacts_workspace_id"), "artifacts", ["workspace_id"], unique=False)
    op.create_index(op.f("ix_artifacts_project_id"), "artifacts", ["project_id"], unique=False)
    op.create_index(
        op.f("ix_artifacts_created_by_user_id"), "artifacts", ["created_by_user_id"], unique=False
    )
    op.create_index(
        "ix_artifacts_ws_proj_state",
        "artifacts",
        ["workspace_id", "project_id", "lifecycle_state"],
        unique=False,
    )

    op.create_table(
        "datasets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("original_artifact_id", sa.String(length=36), nullable=False),
        sa.Column("source_format", sa.String(length=16), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("active_version_id", sa.String(length=36), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source_format IN ('csv', 'xlsx')", name=op.f("ck_datasets_valid_source_format")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'error', 'deleted')",
            name=op.f("ck_datasets_valid_status"),
        ),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_datasets_positive_row_version")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_datasets_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_datasets_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["original_artifact_id"],
            ["artifacts.id"],
            name=op.f("fk_datasets_original_artifact_id_artifacts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.UniqueConstraint("original_artifact_id", name=op.f("uq_datasets_original_artifact_id")),
    )
    op.create_index(op.f("ix_datasets_workspace_id"), "datasets", ["workspace_id"], unique=False)
    op.create_index(op.f("ix_datasets_project_id"), "datasets", ["project_id"], unique=False)
    op.create_index(
        op.f("ix_datasets_active_version_id"), "datasets", ["active_version_id"], unique=False
    )
    op.create_index(
        "ix_datasets_ws_proj_created",
        "datasets",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "worksheet_selections",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("sheet_name", sa.String(length=255), nullable=False),
        sa.Column("sheet_index", sa.Integer(), nullable=False),
        sa.Column("header_row_index", sa.Integer(), nullable=False),
        sa.Column("parser_summary_json", sa.String(length=4000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "sheet_index >= 0", name=op.f("ck_worksheet_selections_non_negative_sheet_index")
        ),
        sa.CheckConstraint(
            "header_row_index >= 0",
            name=op.f("ck_worksheet_selections_non_negative_header_row_index"),
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_worksheet_selections_dataset_id_datasets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_worksheet_selections_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_worksheet_selections_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worksheet_selections")),
    )
    op.create_index(
        op.f("ix_worksheet_selections_dataset_id"),
        "worksheet_selections",
        ["dataset_id"],
        unique=False,
    )

    op.create_table(
        "dataset_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.String(length=36), nullable=True),
        sa.Column("worksheet_selection_id", sa.String(length=36), nullable=True),
        sa.Column("artifact_id", sa.String(length=36), nullable=False),
        sa.Column("schema_json", sa.String(length=16000), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("column_count", sa.Integer(), nullable=False),
        sa.Column("is_restoration", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "version_number >= 1", name=op.f("ck_dataset_versions_positive_version_number")
        ),
        sa.CheckConstraint(
            "row_count >= 0", name=op.f("ck_dataset_versions_non_negative_row_count")
        ),
        sa.CheckConstraint(
            "column_count >= 0", name=op.f("ck_dataset_versions_non_negative_column_count")
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_dataset_versions_dataset_id_datasets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_dataset_versions_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_dataset_versions_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_dataset_versions_parent_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["worksheet_selection_id"],
            ["worksheet_selections.id"],
            name=op.f("fk_dataset_versions_worksheet_selection_id_worksheet_selections"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["artifact_id"],
            ["artifacts.id"],
            name=op.f("fk_dataset_versions_artifact_id_artifacts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dataset_versions")),
        sa.UniqueConstraint(
            "dataset_id",
            "version_number",
            name="uq_dataset_versions_dataset_version_number",
        ),
    )
    op.create_index(
        op.f("ix_dataset_versions_dataset_id"), "dataset_versions", ["dataset_id"], unique=False
    )
    op.create_index(
        op.f("ix_dataset_versions_artifact_id"), "dataset_versions", ["artifact_id"], unique=False
    )

    op.create_table(
        "creation_intents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("target_storage_key", sa.String(length=512), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("staging_id", sa.String(length=36), nullable=True),
        sa.Column("reserved_bytes", sa.Integer(), nullable=False),
        sa.Column("actual_bytes", sa.Integer(), nullable=True),
        sa.Column("expected_sha256", sa.String(length=64), nullable=True),
        sa.Column("actual_sha256", sa.String(length=64), nullable=True),
        sa.Column("pool", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "category IN ('original_dataset', 'dataset_version', 'result_artifact', "
            "'chart_artifact', 'report_artifact', 'passport_artifact')",
            name=op.f("ck_creation_intents_valid_category"),
        ),
        sa.CheckConstraint(
            "reserved_bytes >= 0", name=op.f("ck_creation_intents_non_negative_reserved_bytes")
        ),
        sa.CheckConstraint(
            "actual_bytes IS NULL OR actual_bytes >= 0",
            name=op.f("ck_creation_intents_non_negative_actual_bytes"),
        ),
        sa.CheckConstraint(
            "pool IN ('staging', 'temp', 'permanent')",
            name=op.f("ck_creation_intents_valid_pool"),
        ),
        sa.CheckConstraint(
            "state IN ('reserved', 'staging', 'verified', 'finalized', "
            "'committed', 'reconciled', 'aborted', 'orphaned')",
            name=op.f("ck_creation_intents_valid_state"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_creation_intents_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_creation_intents_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_creation_intents_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_creation_intents")),
        sa.UniqueConstraint(
            "target_storage_key", name=op.f("uq_creation_intents_target_storage_key")
        ),
        sa.UniqueConstraint("staging_id", name=op.f("uq_creation_intents_staging_id")),
    )
    op.create_index(
        "ix_creation_intents_ws_proj_state",
        "creation_intents",
        ["workspace_id", "project_id", "state"],
        unique=False,
    )
    op.create_index(
        "ix_creation_intents_state_lease",
        "creation_intents",
        ["state", "lease_expires_at"],
        unique=False,
    )

    op.create_table(
        "artifact_references",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("artifact_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("owner_type", sa.String(length=32), nullable=False),
        sa.Column("owner_entity_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "owner_type IN ('dataset_original', 'dataset_version', 'result', "
            "'chart', 'report', 'passport', 'restoration')",
            name=op.f("ck_artifact_references_valid_owner_type"),
        ),
        sa.ForeignKeyConstraint(
            ["artifact_id"],
            ["artifacts.id"],
            name=op.f("fk_artifact_references_artifact_id_artifacts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_artifact_references_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_artifact_references_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artifact_references")),
        sa.UniqueConstraint(
            "artifact_id",
            "owner_type",
            "owner_entity_id",
            name="uq_artifact_references_owner",
        ),
    )
    op.create_index(
        op.f("ix_artifact_references_artifact_id"),
        "artifact_references",
        ["artifact_id"],
        unique=False,
    )
    op.create_index(
        "ix_artifact_references_ws_proj",
        "artifact_references",
        ["workspace_id", "project_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop Phase 4.3 tables in reverse FK dependency order."""
    op.drop_index("ix_artifact_references_ws_proj", table_name="artifact_references")
    op.drop_index(op.f("ix_artifact_references_artifact_id"), table_name="artifact_references")
    op.drop_table("artifact_references")

    op.drop_index("ix_creation_intents_state_lease", table_name="creation_intents")
    op.drop_index("ix_creation_intents_ws_proj_state", table_name="creation_intents")
    op.drop_table("creation_intents")

    op.drop_index(op.f("ix_dataset_versions_artifact_id"), table_name="dataset_versions")
    op.drop_index(op.f("ix_dataset_versions_dataset_id"), table_name="dataset_versions")
    op.drop_table("dataset_versions")

    op.drop_index(op.f("ix_worksheet_selections_dataset_id"), table_name="worksheet_selections")
    op.drop_table("worksheet_selections")

    op.drop_index("ix_datasets_ws_proj_created", table_name="datasets")
    op.drop_index(op.f("ix_datasets_active_version_id"), table_name="datasets")
    op.drop_index(op.f("ix_datasets_project_id"), table_name="datasets")
    op.drop_index(op.f("ix_datasets_workspace_id"), table_name="datasets")
    op.drop_table("datasets")

    op.drop_index("ix_artifacts_ws_proj_state", table_name="artifacts")
    op.drop_index(op.f("ix_artifacts_created_by_user_id"), table_name="artifacts")
    op.drop_index(op.f("ix_artifacts_project_id"), table_name="artifacts")
    op.drop_index(op.f("ix_artifacts_workspace_id"), table_name="artifacts")
    op.drop_table("artifacts")
