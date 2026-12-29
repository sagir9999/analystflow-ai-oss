"""Phase 5.4 immutable `objective_versions` table and `plan_versions` provenance columns.

Revision ID: 0011_objective_versions_and_plan_provenance
Revises: 0010_langgraph_workflow_foundation
Create Date: 2026-12-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_objective_versions_and_plan_provenance"
down_revision: str | None = "0010_langgraph_workflow_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rebuild_plan_versions_sqlite(conn: sa.Connection, *, upgrading: bool) -> None:
    """Safely rebuild `plan_versions` on SQLite preserving rows, hashes, indexes, and child FKs."""
    prev_fk = int(conn.execute(sa.text("PRAGMA foreign_keys")).scalar_one())
    prev_legacy = int(conn.execute(sa.text("PRAGMA legacy_alter_table")).scalar_one())
    conn.execute(sa.text("PRAGMA foreign_keys = OFF"))
    conn.execute(sa.text("PRAGMA legacy_alter_table = ON"))
    try:
        conn.execute(sa.text("BEGIN IMMEDIATE"))
        try:
            before_count = int(
                conn.execute(sa.text("SELECT COUNT(*) FROM plan_versions")).scalar_one()
            )
            conn.execute(sa.text("DROP TABLE IF EXISTS _plan_versions_mig_tmp"))
            if upgrading:
                conn.execute(
                    sa.text(
                        """
                        CREATE TABLE _plan_versions_mig_tmp (
                            id VARCHAR(36) NOT NULL,
                            workspace_id VARCHAR(36) NOT NULL,
                            project_id VARCHAR(36) NOT NULL,
                            workflow_id VARCHAR(36) NOT NULL,
                            analytical_plan_id VARCHAR(36) NOT NULL,
                            dataset_version_id VARCHAR(36) NOT NULL,
                            dataset_sha256 VARCHAR(64) NOT NULL,
                            policy_version_id VARCHAR(36) NOT NULL,
                            created_by_user_id VARCHAR(36) NOT NULL,
                            version_number INTEGER NOT NULL,
                            supersedes_plan_version_id VARCHAR(36),
                            assumptions_json TEXT NOT NULL,
                            expected_outputs_json TEXT NOT NULL,
                            rationale VARCHAR(2000),
                            canonical_schema_version VARCHAR(16) NOT NULL,
                            canonical_hash VARCHAR(64) NOT NULL,
                            source_mode VARCHAR(24) DEFAULT 'manual' NOT NULL,
                            objective_version_id VARCHAR(36),
                            ai_usage_record_id VARCHAR(36),
                            status VARCHAR(32) NOT NULL,
                            row_version INTEGER NOT NULL,
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME NOT NULL,
                            CONSTRAINT pk_plan_versions PRIMARY KEY (id),
                            CONSTRAINT ck_plan_versions_positive_version_number
                                CHECK (version_number >= 1),
                            CONSTRAINT ck_plan_versions_valid_status CHECK (status IN (
                                'draft', 'pending_review', 'approved', 'rejected',
                                'revision_required', 'superseded', 'invalidated',
                                'executing', 'completed', 'failed'
                            )),
                            CONSTRAINT ck_plan_versions_positive_row_version
                                CHECK (row_version >= 1),
                            CONSTRAINT ck_plan_versions_valid_source_mode
                                CHECK (source_mode IN ('manual', 'ai_assisted')),
                            CONSTRAINT uq_plan_versions_plan_version_number
                                UNIQUE (analytical_plan_id, version_number),
                            CONSTRAINT fk_plan_versions_workspace_id_workspaces
                                FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_project_id_projects
                                FOREIGN KEY(project_id) REFERENCES projects (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_workflow_id_workflows
                                FOREIGN KEY(workflow_id) REFERENCES workflows (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_analytical_plan_id_analytical_plans
                                FOREIGN KEY(analytical_plan_id) REFERENCES analytical_plans (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_dataset_version_id_dataset_versions
                                FOREIGN KEY(dataset_version_id) REFERENCES dataset_versions (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_policy_version_id_approval_policy_versions
                                FOREIGN KEY(policy_version_id)
                                REFERENCES approval_policy_versions (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_created_by_user_id_users
                                FOREIGN KEY(created_by_user_id) REFERENCES users (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_supersedes_plan_version_id_plan_versions
                                FOREIGN KEY(supersedes_plan_version_id)
                                REFERENCES plan_versions (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_objective_version_id_objective_versions
                                FOREIGN KEY(objective_version_id)
                                REFERENCES objective_versions (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_ai_usage_record_id_ai_usage_records
                                FOREIGN KEY(ai_usage_record_id)
                                REFERENCES ai_usage_records (id)
                                ON DELETE RESTRICT
                        )
                        """
                    )
                )
                conn.execute(
                    sa.text(
                        """
                        INSERT INTO _plan_versions_mig_tmp (
                            id, workspace_id, project_id, workflow_id, analytical_plan_id,
                            dataset_version_id, dataset_sha256, policy_version_id,
                            created_by_user_id, version_number, supersedes_plan_version_id,
                            assumptions_json, expected_outputs_json, rationale,
                            canonical_schema_version, canonical_hash,
                            source_mode, objective_version_id, ai_usage_record_id,
                            status, row_version, created_at, updated_at
                        )
                        SELECT
                            id, workspace_id, project_id, workflow_id, analytical_plan_id,
                            dataset_version_id, dataset_sha256, policy_version_id,
                            created_by_user_id, version_number, supersedes_plan_version_id,
                            assumptions_json, expected_outputs_json, rationale,
                            canonical_schema_version, canonical_hash,
                            'manual', NULL, NULL,
                            status, row_version, created_at, updated_at
                        FROM plan_versions
                        """
                    )
                )
            else:
                conn.execute(
                    sa.text(
                        """
                        CREATE TABLE _plan_versions_mig_tmp (
                            id VARCHAR(36) NOT NULL,
                            workspace_id VARCHAR(36) NOT NULL,
                            project_id VARCHAR(36) NOT NULL,
                            workflow_id VARCHAR(36) NOT NULL,
                            analytical_plan_id VARCHAR(36) NOT NULL,
                            dataset_version_id VARCHAR(36) NOT NULL,
                            dataset_sha256 VARCHAR(64) NOT NULL,
                            policy_version_id VARCHAR(36) NOT NULL,
                            created_by_user_id VARCHAR(36) NOT NULL,
                            version_number INTEGER NOT NULL,
                            supersedes_plan_version_id VARCHAR(36),
                            assumptions_json TEXT NOT NULL,
                            expected_outputs_json TEXT NOT NULL,
                            rationale VARCHAR(2000),
                            canonical_schema_version VARCHAR(16) NOT NULL,
                            canonical_hash VARCHAR(64) NOT NULL,
                            status VARCHAR(32) NOT NULL,
                            row_version INTEGER NOT NULL,
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME NOT NULL,
                            CONSTRAINT pk_plan_versions PRIMARY KEY (id),
                            CONSTRAINT ck_plan_versions_positive_version_number
                                CHECK (version_number >= 1),
                            CONSTRAINT ck_plan_versions_valid_status CHECK (status IN (
                                'draft', 'pending_review', 'approved', 'rejected',
                                'revision_required', 'superseded', 'invalidated',
                                'executing', 'completed', 'failed'
                            )),
                            CONSTRAINT ck_plan_versions_positive_row_version
                                CHECK (row_version >= 1),
                            CONSTRAINT uq_plan_versions_plan_version_number
                                UNIQUE (analytical_plan_id, version_number),
                            CONSTRAINT fk_plan_versions_workspace_id_workspaces
                                FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_project_id_projects
                                FOREIGN KEY(project_id) REFERENCES projects (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_workflow_id_workflows
                                FOREIGN KEY(workflow_id) REFERENCES workflows (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_analytical_plan_id_analytical_plans
                                FOREIGN KEY(analytical_plan_id) REFERENCES analytical_plans (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_dataset_version_id_dataset_versions
                                FOREIGN KEY(dataset_version_id) REFERENCES dataset_versions (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_policy_version_id_approval_policy_versions
                                FOREIGN KEY(policy_version_id)
                                REFERENCES approval_policy_versions (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_created_by_user_id_users
                                FOREIGN KEY(created_by_user_id) REFERENCES users (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_plan_versions_supersedes_plan_version_id_plan_versions
                                FOREIGN KEY(supersedes_plan_version_id)
                                REFERENCES plan_versions (id)
                                ON DELETE RESTRICT
                        )
                        """
                    )
                )
                conn.execute(
                    sa.text(
                        """
                        INSERT INTO _plan_versions_mig_tmp (
                            id, workspace_id, project_id, workflow_id, analytical_plan_id,
                            dataset_version_id, dataset_sha256, policy_version_id,
                            created_by_user_id, version_number, supersedes_plan_version_id,
                            assumptions_json, expected_outputs_json, rationale,
                            canonical_schema_version, canonical_hash,
                            status, row_version, created_at, updated_at
                        )
                        SELECT
                            id, workspace_id, project_id, workflow_id, analytical_plan_id,
                            dataset_version_id, dataset_sha256, policy_version_id,
                            created_by_user_id, version_number, supersedes_plan_version_id,
                            assumptions_json, expected_outputs_json, rationale,
                            canonical_schema_version, canonical_hash,
                            status, row_version, created_at, updated_at
                        FROM plan_versions
                        """
                    )
                )

            conn.execute(sa.text("DROP TABLE plan_versions"))
            conn.execute(sa.text("ALTER TABLE _plan_versions_mig_tmp RENAME TO plan_versions"))

            for stmt in (
                "CREATE INDEX ix_plan_versions_workspace_id ON plan_versions (workspace_id)",
                "CREATE INDEX ix_plan_versions_project_id ON plan_versions (project_id)",
                "CREATE INDEX ix_plan_versions_workflow_id ON plan_versions (workflow_id)",
                "CREATE INDEX ix_plan_versions_analytical_plan_id "
                "ON plan_versions (analytical_plan_id)",
                "CREATE INDEX ix_plan_versions_dataset_version_id "
                "ON plan_versions (dataset_version_id)",
                "CREATE INDEX ix_plan_versions_policy_version_id "
                "ON plan_versions (policy_version_id)",
                "CREATE INDEX ix_plan_versions_created_by_user_id "
                "ON plan_versions (created_by_user_id)",
                "CREATE INDEX ix_plan_versions_ws_proj_created "
                "ON plan_versions (workspace_id, project_id, created_at)",
            ):
                conn.execute(sa.text(stmt))
            if upgrading:
                conn.execute(
                    sa.text(
                        "CREATE INDEX ix_plan_versions_objective_version_id "
                        "ON plan_versions (objective_version_id)"
                    )
                )
                conn.execute(
                    sa.text(
                        "CREATE INDEX ix_plan_versions_ai_usage_record_id "
                        "ON plan_versions (ai_usage_record_id)"
                    )
                )

            after_count = int(
                conn.execute(sa.text("SELECT COUNT(*) FROM plan_versions")).scalar_one()
            )
            if after_count != before_count:
                raise RuntimeError(
                    f"Migration 0011 plan_versions row count mismatch: "
                    f"{before_count} != {after_count}"
                )
            fk_issues = conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
            if fk_issues:
                raise RuntimeError(f"Migration 0011 foreign key check failed: {fk_issues}")
            conn.execute(sa.text("COMMIT"))
        except Exception:
            conn.execute(sa.text("ROLLBACK"))
            raise
    finally:
        conn.execute(sa.text(f"PRAGMA legacy_alter_table = {prev_legacy}"))
        conn.execute(sa.text(f"PRAGMA foreign_keys = {prev_fk}"))


def upgrade() -> None:
    op.create_table(
        "objective_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("objective_text", sa.String(length=2000), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("missing_information_json", sa.Text(), nullable=False),
        sa.Column("source_mode", sa.String(length=24), nullable=False),
        sa.Column("ai_usage_record_id", sa.String(length=36), nullable=True),
        sa.Column("canonical_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "version_number >= 1", name=op.f("ck_objective_versions_positive_version_number")
        ),
        sa.CheckConstraint(
            "status IN ('confirmed', 'needs_clarification')",
            name=op.f("ck_objective_versions_valid_status"),
        ),
        sa.CheckConstraint(
            "source_mode IN ('manual', 'ai_assisted')",
            name=op.f("ck_objective_versions_valid_source_mode"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_objective_versions_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_objective_versions_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_objective_versions_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ai_usage_record_id"],
            ["ai_usage_records.id"],
            name=op.f("fk_objective_versions_ai_usage_record_id_ai_usage_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_objective_versions")),
        sa.UniqueConstraint("project_id", "version_number", name="uq_objective_versions_proj_ver"),
    )
    op.create_index(
        op.f("ix_objective_versions_workspace_id"),
        "objective_versions",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_objective_versions_project_id"),
        "objective_versions",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_objective_versions_created_by_user_id"),
        "objective_versions",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_objective_versions_ai_usage_record_id"),
        "objective_versions",
        ["ai_usage_record_id"],
        unique=False,
    )
    op.create_index(
        "ix_objective_versions_ws_proj_created",
        "objective_versions",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )

    bind = op.get_bind()
    is_offline = bool(op.get_context().as_sql)
    if bind.dialect.name == "sqlite" and not is_offline:
        with op.get_context().autocommit_block():
            _rebuild_plan_versions_sqlite(bind, upgrading=True)
    else:
        op.add_column(
            "plan_versions",
            sa.Column("source_mode", sa.String(length=24), server_default="manual", nullable=False),
        )
        op.add_column(
            "plan_versions",
            sa.Column("objective_version_id", sa.String(length=36), nullable=True),
        )
        op.add_column(
            "plan_versions",
            sa.Column("ai_usage_record_id", sa.String(length=36), nullable=True),
        )
        if bind.dialect.name != "sqlite":
            op.create_check_constraint(
                "ck_plan_versions_valid_source_mode",
                "plan_versions",
                "source_mode IN ('manual', 'ai_assisted')",
            )
            op.create_foreign_key(
                op.f("fk_plan_versions_objective_version_id_objective_versions"),
                "plan_versions",
                "objective_versions",
                ["objective_version_id"],
                ["id"],
                ondelete="RESTRICT",
            )
            op.create_foreign_key(
                op.f("fk_plan_versions_ai_usage_record_id_ai_usage_records"),
                "plan_versions",
                "ai_usage_records",
                ["ai_usage_record_id"],
                ["id"],
                ondelete="RESTRICT",
            )
        op.create_index(
            op.f("ix_plan_versions_objective_version_id"),
            "plan_versions",
            ["objective_version_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_plan_versions_ai_usage_record_id"),
            "plan_versions",
            ["ai_usage_record_id"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_offline = bool(op.get_context().as_sql)
    if not is_offline:
        obj_count = int(
            bind.execute(sa.text("SELECT COUNT(*) FROM objective_versions")).scalar_one()
        )
        if obj_count > 0:
            raise RuntimeError(
                f"Refusing downgrade from 0011: objective_versions contains "
                f"{obj_count} historical row(s)."
            )
        ai_pv_count = int(
            bind.execute(
                sa.text(
                    "SELECT COUNT(*) FROM plan_versions WHERE source_mode = 'ai_assisted' "
                    "OR objective_version_id IS NOT NULL OR ai_usage_record_id IS NOT NULL"
                )
            ).scalar_one()
        )
        if ai_pv_count > 0:
            raise RuntimeError(
                f"Refusing downgrade from 0011: plan_versions contains {ai_pv_count} row(s) "
                "with AI/objective provenance."
            )

    if bind.dialect.name == "sqlite" and not is_offline:
        with op.get_context().autocommit_block():
            _rebuild_plan_versions_sqlite(bind, upgrading=False)
    else:
        op.drop_index(op.f("ix_plan_versions_ai_usage_record_id"), table_name="plan_versions")
        op.drop_index(op.f("ix_plan_versions_objective_version_id"), table_name="plan_versions")
        if bind.dialect.name != "sqlite":
            op.drop_constraint(
                op.f("fk_plan_versions_ai_usage_record_id_ai_usage_records"),
                "plan_versions",
                type_="foreignkey",
            )
            op.drop_constraint(
                op.f("fk_plan_versions_objective_version_id_objective_versions"),
                "plan_versions",
                type_="foreignkey",
            )
            op.drop_constraint("ck_plan_versions_valid_source_mode", "plan_versions", type_="check")
        op.drop_column("plan_versions", "ai_usage_record_id")
        op.drop_column("plan_versions", "objective_version_id")
        op.drop_column("plan_versions", "source_mode")

    op.drop_index("ix_objective_versions_ws_proj_created", table_name="objective_versions")
    op.drop_index(op.f("ix_objective_versions_ai_usage_record_id"), table_name="objective_versions")
    op.drop_index(op.f("ix_objective_versions_created_by_user_id"), table_name="objective_versions")
    op.drop_index(op.f("ix_objective_versions_project_id"), table_name="objective_versions")
    op.drop_index(op.f("ix_objective_versions_workspace_id"), table_name="objective_versions")
    op.drop_table("objective_versions")
