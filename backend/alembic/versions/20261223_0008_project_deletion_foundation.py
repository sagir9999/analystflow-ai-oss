"""Allow controlled soft deletion via projects.status = 'deleted' (FR-PRJ-009).

Revision ID: 0008_project_deletion_foundation
Revises: 0007_analytical_execution_foundation
Create Date: 2026-12-23 02:25:00+00:00

Notes:
- Widens `projects.ck_projects_valid_status` from `('draft', 'active')` to
  `('draft', 'active', 'deleted')` with zero new columns, tables, or dependencies.
- Uses an atomic, foreign-key-safe SQLite table rebuild with `PRAGMA legacy_alter_table = ON`
  so all 22 child tables referencing `projects(id)` with `ON DELETE RESTRICT` remain intact.
- Downgrade fails closed if any row has `status = 'deleted'` rather than erasing history.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_project_deletion_foundation"
down_revision: str | Sequence[str] | None = "0007_analytical_execution_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_V7_STATUS_CHECK = "status IN ('draft', 'active')"
_V8_STATUS_CHECK = "status IN ('draft', 'active', 'deleted')"


def _build_projects_table_snapshot(*, status_check_sql: str) -> sa.Table:
    """Explicit `projects` table shape matching `0003` for offline (`--sql`) batch rebuilds."""
    meta = sa.MetaData()
    tbl = sa.Table(
        "projects",
        meta,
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
        sa.CheckConstraint("row_version >= 1", name="ck_projects_positive_row_version"),
        sa.CheckConstraint(
            "domain IN ('general', 'sales', 'profitability', 'finance', "
            "'survey', 'churn', 'segmentation', 'forecasting', 'inventory')",
            name="ck_projects_valid_domain",
        ),
        sa.CheckConstraint(status_check_sql, name="ck_projects_valid_status"),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name="fk_projects_workspace_id_workspaces",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_projects"),
    )
    sa.Index("ix_projects_workspace_id", tbl.c.workspace_id)
    sa.Index(
        "ix_projects_workspace_created_id",
        tbl.c.workspace_id,
        tbl.c.created_at,
        tbl.c.id,
    )
    return tbl


def _rebuild_projects_sqlite_online(*, status_check_sql: str) -> None:
    """Safely rebuild `projects` on SQLite without disturbing child FK constraints."""
    bind = op.get_bind()
    prior_fk = int(bind.exec_driver_sql("PRAGMA foreign_keys").scalar_one())
    prior_legacy = int(bind.exec_driver_sql("PRAGMA legacy_alter_table").scalar_one())

    with op.get_context().autocommit_block():
        try:
            bind.exec_driver_sql("PRAGMA foreign_keys = OFF")
            bind.exec_driver_sql("PRAGMA legacy_alter_table = ON")
            bind.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                before_count = int(
                    bind.exec_driver_sql("SELECT COUNT(*) FROM projects").scalar_one()
                )
                bind.exec_driver_sql("DROP TABLE IF EXISTS _projects_rebuild_tmp")
                bind.exec_driver_sql(
                    f"""
                    CREATE TABLE _projects_rebuild_tmp (
                        id VARCHAR(36) NOT NULL,
                        workspace_id VARCHAR(36) NOT NULL,
                        name VARCHAR(160) NOT NULL,
                        business_objective VARCHAR(2000) NOT NULL,
                        description VARCHAR(4000),
                        domain VARCHAR(64) NOT NULL,
                        status VARCHAR(32) NOT NULL,
                        row_version INTEGER NOT NULL,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        CONSTRAINT pk_projects PRIMARY KEY (id),
                        CONSTRAINT ck_projects_positive_row_version CHECK (row_version >= 1),
                        CONSTRAINT ck_projects_valid_domain CHECK (
                            domain IN (
                                'general', 'sales', 'profitability', 'finance',
                                'survey', 'churn', 'segmentation', 'forecasting', 'inventory'
                            )
                        ),
                        CONSTRAINT ck_projects_valid_status CHECK ({status_check_sql}),
                        CONSTRAINT fk_projects_workspace_id_workspaces
                            FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE RESTRICT
                    )
                    """
                )
                bind.exec_driver_sql(
                    """
                    INSERT INTO _projects_rebuild_tmp (
                        id, workspace_id, name, business_objective, description,
                        domain, status, row_version, created_at, updated_at
                    )
                    SELECT
                        id, workspace_id, name, business_objective, description,
                        domain, status, row_version, created_at, updated_at
                    FROM projects
                    """
                )
                after_count = int(
                    bind.exec_driver_sql("SELECT COUNT(*) FROM _projects_rebuild_tmp").scalar_one()
                )
                if after_count != before_count:
                    raise RuntimeError(
                        f"Project row count mismatch during migration rebuild: "
                        f"before={before_count}, after={after_count}."
                    )
                bind.exec_driver_sql("DROP TABLE projects")
                bind.exec_driver_sql("ALTER TABLE _projects_rebuild_tmp RENAME TO projects")
                bind.exec_driver_sql(
                    "CREATE INDEX ix_projects_workspace_id ON projects (workspace_id)"
                )
                bind.exec_driver_sql(
                    "CREATE INDEX ix_projects_workspace_created_id "
                    "ON projects (workspace_id, created_at, id)"
                )
                bind.exec_driver_sql("COMMIT")
            except Exception:
                bind.exec_driver_sql("ROLLBACK")
                raise

            fk_violations = bind.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            if fk_violations:
                raise RuntimeError(
                    f"Foreign-key check failed after projects table rebuild "
                    f"({len(fk_violations)} violation(s))."
                )
        finally:
            bind.exec_driver_sql(f"PRAGMA legacy_alter_table = {prior_legacy}")
            bind.exec_driver_sql(f"PRAGMA foreign_keys = {prior_fk}")


def upgrade() -> None:
    """Widen `projects.ck_projects_valid_status` to allow `'deleted'`."""
    ctx = op.get_context()
    if ctx.dialect.name == "sqlite" and not ctx.as_sql:
        _rebuild_projects_sqlite_online(status_check_sql=_V8_STATUS_CHECK)
        return

    projects_v7 = _build_projects_table_snapshot(status_check_sql=_V7_STATUS_CHECK)
    with op.batch_alter_table("projects", schema=None, copy_from=projects_v7) as batch_op:
        batch_op.drop_constraint(op.f("ck_projects_valid_status"), type_="check")
        batch_op.create_check_constraint(op.f("ck_projects_valid_status"), _V8_STATUS_CHECK)


def downgrade() -> None:
    """Restore `projects.ck_projects_valid_status` to `('draft', 'active')` if safe."""
    ctx = op.get_context()
    if not ctx.as_sql:
        bind = op.get_bind()
        deleted_count = int(
            bind.execute(
                sa.text("SELECT COUNT(*) FROM projects WHERE status = 'deleted'")
            ).scalar_one()
        )
        if deleted_count > 0:
            raise RuntimeError(
                f"Cannot downgrade 0008_project_deletion_foundation while {deleted_count} "
                "deleted project record(s) exist; refusing to erase historical records."
            )

    if ctx.dialect.name == "sqlite" and not ctx.as_sql:
        _rebuild_projects_sqlite_online(status_check_sql=_V7_STATUS_CHECK)
        return

    projects_v8 = _build_projects_table_snapshot(status_check_sql=_V8_STATUS_CHECK)
    with op.batch_alter_table("projects", schema=None, copy_from=projects_v8) as batch_op:
        batch_op.drop_constraint(op.f("ck_projects_valid_status"), type_="check")
        batch_op.create_check_constraint(op.f("ck_projects_valid_status"), _V7_STATUS_CHECK)
