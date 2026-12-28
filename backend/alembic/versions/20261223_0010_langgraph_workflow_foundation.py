"""Phase 5.3 LangGraph workflow orchestration columns and `workflow_steps` table.

Revision ID: 0010_langgraph_workflow_foundation
Revises: 0009_ai_usage_budget_conversation_foundation
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_langgraph_workflow_foundation"
down_revision: str | None = "0009_ai_usage_budget_conversation_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rebuild_workflows_sqlite(conn: sa.Connection, *, upgrading: bool) -> None:
    """Safely rebuild `workflows` on SQLite while preserving all rows, indexes, and child FKs."""
    prev_fk = int(conn.execute(sa.text("PRAGMA foreign_keys")).scalar_one())
    prev_legacy = int(conn.execute(sa.text("PRAGMA legacy_alter_table")).scalar_one())
    conn.execute(sa.text("PRAGMA foreign_keys = OFF"))
    conn.execute(sa.text("PRAGMA legacy_alter_table = ON"))
    try:
        conn.execute(sa.text("BEGIN IMMEDIATE"))
        try:
            before_count = int(conn.execute(sa.text("SELECT COUNT(*) FROM workflows")).scalar_one())
            conn.execute(sa.text("DROP TABLE IF EXISTS _workflows_mig_tmp"))
            if upgrading:
                conn.execute(
                    sa.text(
                        """
                        CREATE TABLE _workflows_mig_tmp (
                            id VARCHAR(36) NOT NULL,
                            workspace_id VARCHAR(36) NOT NULL,
                            project_id VARCHAR(36) NOT NULL,
                            created_by_user_id VARCHAR(36) NOT NULL,
                            status VARCHAR(32) NOT NULL,
                            stage VARCHAR(32) NOT NULL,
                            thread_id VARCHAR(64),
                            lineage_id VARCHAR(64),
                            graph_schema_version VARCHAR(16),
                            retry_count INTEGER DEFAULT '0' NOT NULL,
                            max_retries INTEGER DEFAULT '2' NOT NULL,
                            pause_reason VARCHAR(64),
                            last_error_code VARCHAR(64),
                            cancel_requested_at DATETIME,
                            row_version INTEGER NOT NULL,
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME NOT NULL,
                            CONSTRAINT pk_workflows PRIMARY KEY (id),
                            CONSTRAINT ck_workflows_valid_status CHECK (status IN (
                                'draft', 'queued', 'running', 'awaiting_approval',
                                'awaiting_clarification', 'revision_required', 'rejected',
                                'validation_failed', 'paused', 'failed', 'cancelling', 'cancelled',
                                'completed', 'published'
                            )),
                            CONSTRAINT ck_workflows_valid_stage CHECK (stage IN (
                                'ingestion_profiling', 'planning_g1', 'preparation_g2',
                                'execution_g3', 'reporting_g4', 'publication_passport'
                            )),
                            CONSTRAINT ck_workflows_positive_row_version CHECK (row_version >= 1),
                            CONSTRAINT ck_workflows_non_negative_retry_count
                                CHECK (retry_count >= 0),
                            CONSTRAINT ck_workflows_non_negative_max_retries
                                CHECK (max_retries >= 0),
                            CONSTRAINT fk_workflows_workspace_id_workspaces
                                FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_workflows_project_id_projects
                                FOREIGN KEY(project_id) REFERENCES projects (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_workflows_created_by_user_id_users
                                FOREIGN KEY(created_by_user_id) REFERENCES users (id)
                                ON DELETE RESTRICT
                        )
                        """
                    )
                )
                conn.execute(
                    sa.text(
                        """
                        INSERT INTO _workflows_mig_tmp (
                            id, workspace_id, project_id, created_by_user_id,
                            status, stage, thread_id, lineage_id, graph_schema_version,
                            retry_count, max_retries, pause_reason, last_error_code,
                            cancel_requested_at, row_version, created_at, updated_at
                        )
                        SELECT
                            id, workspace_id, project_id, created_by_user_id,
                            status, stage, NULL, NULL, NULL,
                            0, 2, NULL, NULL,
                            NULL, row_version, created_at, updated_at
                        FROM workflows
                        """
                    )
                )
            else:
                conn.execute(
                    sa.text(
                        """
                        CREATE TABLE _workflows_mig_tmp (
                            id VARCHAR(36) NOT NULL,
                            workspace_id VARCHAR(36) NOT NULL,
                            project_id VARCHAR(36) NOT NULL,
                            created_by_user_id VARCHAR(36) NOT NULL,
                            status VARCHAR(32) NOT NULL,
                            stage VARCHAR(32) NOT NULL,
                            row_version INTEGER NOT NULL,
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME NOT NULL,
                            CONSTRAINT pk_workflows PRIMARY KEY (id),
                            CONSTRAINT ck_workflows_valid_status CHECK (status IN (
                                'draft', 'queued', 'running', 'awaiting_approval',
                                'awaiting_clarification', 'revision_required', 'rejected',
                                'validation_failed', 'paused', 'failed', 'cancelling', 'cancelled',
                                'completed', 'published'
                            )),
                            CONSTRAINT ck_workflows_valid_stage CHECK (stage IN (
                                'ingestion_profiling', 'planning_g1', 'preparation_g2',
                                'execution_g3', 'reporting_g4', 'publication_passport'
                            )),
                            CONSTRAINT ck_workflows_positive_row_version CHECK (row_version >= 1),
                            CONSTRAINT fk_workflows_workspace_id_workspaces
                                FOREIGN KEY(workspace_id) REFERENCES workspaces (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_workflows_project_id_projects
                                FOREIGN KEY(project_id) REFERENCES projects (id)
                                ON DELETE RESTRICT,
                            CONSTRAINT fk_workflows_created_by_user_id_users
                                FOREIGN KEY(created_by_user_id) REFERENCES users (id)
                                ON DELETE RESTRICT
                        )
                        """
                    )
                )
                conn.execute(
                    sa.text(
                        """
                        INSERT INTO _workflows_mig_tmp (
                            id, workspace_id, project_id, created_by_user_id,
                            status, stage, row_version, created_at, updated_at
                        )
                        SELECT
                            id, workspace_id, project_id, created_by_user_id,
                            status, stage, row_version, created_at, updated_at
                        FROM workflows
                        """
                    )
                )

            conn.execute(sa.text("DROP TABLE workflows"))
            conn.execute(sa.text("ALTER TABLE _workflows_mig_tmp RENAME TO workflows"))
            conn.execute(
                sa.text("CREATE INDEX ix_workflows_workspace_id ON workflows (workspace_id)")
            )
            conn.execute(sa.text("CREATE INDEX ix_workflows_project_id ON workflows (project_id)"))
            conn.execute(
                sa.text(
                    "CREATE INDEX ix_workflows_created_by_user_id ON workflows (created_by_user_id)"
                )
            )
            conn.execute(
                sa.text(
                    "CREATE INDEX ix_workflows_ws_proj_created "
                    "ON workflows (workspace_id, project_id, created_at)"
                )
            )
            if upgrading:
                conn.execute(
                    sa.text(
                        "CREATE UNIQUE INDEX uq_workflows_thread_id "
                        "ON workflows (thread_id) WHERE thread_id IS NOT NULL"
                    )
                )

            after_count = int(conn.execute(sa.text("SELECT COUNT(*) FROM workflows")).scalar_one())
            if after_count != before_count:
                raise RuntimeError(
                    f"Migration 0010 workflows row count mismatch: {before_count} != {after_count}"
                )
            fk_issues = conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
            if fk_issues:
                raise RuntimeError(f"Migration 0010 foreign key check failed: {fk_issues}")
            conn.execute(sa.text("COMMIT"))
        except Exception:
            conn.execute(sa.text("ROLLBACK"))
            raise
    finally:
        conn.execute(sa.text(f"PRAGMA legacy_alter_table = {prev_legacy}"))
        conn.execute(sa.text(f"PRAGMA foreign_keys = {prev_fk}"))


def upgrade() -> None:
    bind = op.get_bind()
    is_offline = bool(op.get_context().as_sql)
    if bind.dialect.name == "sqlite" and not is_offline:
        with op.get_context().autocommit_block():
            _rebuild_workflows_sqlite(bind, upgrading=True)
    else:
        op.add_column("workflows", sa.Column("thread_id", sa.String(length=64), nullable=True))
        op.add_column("workflows", sa.Column("lineage_id", sa.String(length=64), nullable=True))
        op.add_column(
            "workflows", sa.Column("graph_schema_version", sa.String(length=16), nullable=True)
        )
        op.add_column(
            "workflows",
            sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        )
        op.add_column(
            "workflows",
            sa.Column("max_retries", sa.Integer(), server_default="2", nullable=False),
        )
        op.add_column("workflows", sa.Column("pause_reason", sa.String(length=64), nullable=True))
        op.add_column(
            "workflows", sa.Column("last_error_code", sa.String(length=64), nullable=True)
        )
        op.add_column(
            "workflows",
            sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        )
        if bind.dialect.name != "sqlite":
            op.create_check_constraint(
                "ck_workflows_non_negative_retry_count", "workflows", "retry_count >= 0"
            )
            op.create_check_constraint(
                "ck_workflows_non_negative_max_retries", "workflows", "max_retries >= 0"
            )
        op.create_index(
            "uq_workflows_thread_id",
            "workflows",
            ["thread_id"],
            unique=True,
            sqlite_where=sa.text("thread_id IS NOT NULL"),
            postgresql_where=sa.text("thread_id IS NOT NULL"),
        )

    op.create_table(
        "workflow_steps",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=False),
        sa.Column("step_key", sa.String(length=64), nullable=False),
        sa.Column("node_name", sa.String(length=64), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column("approval_request_id", sa.String(length=36), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "sequence_number >= 1", name=op.f("ck_workflow_steps_positive_sequence_number")
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name=op.f("ck_workflow_steps_non_negative_attempt_count")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'interrupted', "
            "'succeeded', 'failed', 'skipped', 'cancelled')",
            name=op.f("ck_workflow_steps_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workflow_steps_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_workflow_steps_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_workflow_steps_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_workflow_steps_job_id_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_request_id"],
            ["approval_requests.id"],
            name=op.f("fk_workflow_steps_approval_request_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workflow_steps")),
        sa.UniqueConstraint("workflow_id", "step_key", name="uq_workflow_steps_wf_key"),
        sa.UniqueConstraint("workflow_id", "sequence_number", name="uq_workflow_steps_wf_seq"),
    )
    op.create_index(
        op.f("ix_workflow_steps_workspace_id"), "workflow_steps", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_workflow_steps_project_id"), "workflow_steps", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_workflow_steps_workflow_id"), "workflow_steps", ["workflow_id"], unique=False
    )
    op.create_index(op.f("ix_workflow_steps_job_id"), "workflow_steps", ["job_id"], unique=False)
    op.create_index(
        op.f("ix_workflow_steps_approval_request_id"),
        "workflow_steps",
        ["approval_request_id"],
        unique=False,
    )
    op.create_index(
        "ix_workflow_steps_ws_proj_wf",
        "workflow_steps",
        ["workspace_id", "project_id", "workflow_id", "sequence_number"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    is_offline = bool(op.get_context().as_sql)
    if not is_offline:
        step_count = int(bind.execute(sa.text("SELECT COUNT(*) FROM workflow_steps")).scalar_one())
        if step_count > 0:
            raise RuntimeError(
                f"Refusing downgrade from 0010: workflow_steps contains "
                f"{step_count} historical row(s)."
            )
        wf_data_count = int(
            bind.execute(
                sa.text(
                    "SELECT COUNT(*) FROM workflows WHERE thread_id IS NOT NULL "
                    "OR lineage_id IS NOT NULL OR graph_schema_version IS NOT NULL "
                    "OR pause_reason IS NOT NULL OR last_error_code IS NOT NULL "
                    "OR cancel_requested_at IS NOT NULL OR retry_count > 0"
                )
            ).scalar_one()
        )
        if wf_data_count > 0:
            raise RuntimeError(
                f"Refusing downgrade from 0010: workflows contains {wf_data_count} row(s) "
                "with orchestration metadata."
            )

    op.drop_index("ix_workflow_steps_ws_proj_wf", table_name="workflow_steps")
    op.drop_index(op.f("ix_workflow_steps_approval_request_id"), table_name="workflow_steps")
    op.drop_index(op.f("ix_workflow_steps_job_id"), table_name="workflow_steps")
    op.drop_index(op.f("ix_workflow_steps_workflow_id"), table_name="workflow_steps")
    op.drop_index(op.f("ix_workflow_steps_project_id"), table_name="workflow_steps")
    op.drop_index(op.f("ix_workflow_steps_workspace_id"), table_name="workflow_steps")
    op.drop_table("workflow_steps")

    if bind.dialect.name == "sqlite" and not is_offline:
        with op.get_context().autocommit_block():
            _rebuild_workflows_sqlite(bind, upgrading=False)
    else:
        op.drop_index("uq_workflows_thread_id", table_name="workflows")
        if bind.dialect.name != "sqlite":
            op.drop_constraint("ck_workflows_non_negative_max_retries", "workflows", type_="check")
            op.drop_constraint("ck_workflows_non_negative_retry_count", "workflows", type_="check")
        op.drop_column("workflows", "cancel_requested_at")
        op.drop_column("workflows", "last_error_code")
        op.drop_column("workflows", "pause_reason")
        op.drop_column("workflows", "max_retries")
        op.drop_column("workflows", "retry_count")
        op.drop_column("workflows", "graph_schema_version")
        op.drop_column("workflows", "lineage_id")
        op.drop_column("workflows", "thread_id")
