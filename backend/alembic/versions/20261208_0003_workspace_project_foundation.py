"""Create workspaces and projects schema for Phase 3.7 workspace/project foundation.

Revision ID: 0003_workspace_project_foundation
Revises: 0002_identity_foundation
Create Date: 2026-12-08 18:45:00+00:00

Notes:
- Creates only `workspaces` (one personal workspace per user via unique `owner_user_id` FK)
  and `projects` (scoped via non-null `workspace_id` FK and bounded check constraints).
- Preserves existing `users` and `user_identities` records untouched.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_workspace_project_foundation"
down_revision: str | Sequence[str] | None = "0002_identity_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create `workspaces` and `projects` tables."""
    op.create_table(
        "workspaces",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_workspaces_positive_row_version")),
        sa.CheckConstraint(
            "status IN ('active', 'suspended')", name=op.f("ck_workspaces_valid_status")
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name=op.f("fk_workspaces_owner_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspaces")),
        sa.UniqueConstraint("owner_user_id", name=op.f("uq_workspaces_owner_user_id")),
    )
    op.create_table(
        "projects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("business_objective", sa.String(length=2000), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=True),
        sa.Column("domain", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_projects_positive_row_version")),
        sa.CheckConstraint(
            "domain IN ('general', 'sales', 'profitability', 'finance', "
            "'survey', 'churn', 'segmentation', 'forecasting', 'inventory')",
            name=op.f("ck_projects_valid_domain"),
        ),
        sa.CheckConstraint("status IN ('draft', 'active')", name=op.f("ck_projects_valid_status")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_projects_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
    )
    op.create_index(op.f("ix_projects_workspace_id"), "projects", ["workspace_id"], unique=False)
    op.create_index(
        "ix_projects_workspace_created_id",
        "projects",
        ["workspace_id", "created_at", "id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop `projects` and `workspaces` tables in reverse dependency order."""
    op.drop_index("ix_projects_workspace_created_id", table_name="projects")
    op.drop_index(op.f("ix_projects_workspace_id"), table_name="projects")
    op.drop_table("projects")
    op.drop_table("workspaces")
