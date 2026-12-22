"""Create Phase 4.11 analytical plans, executions, results, and validation tables.

Revision ID: 0007_analytical_execution_foundation
Revises: 0006_preprocessing_governance_foundation
Create Date: 2026-12-22 11:10:00+00:00

Notes:
- Creates `analytical_plans`, `plan_versions`, `plan_steps`, `tool_executions`,
  `analytical_results`, `validation_reports`, and `validation_checks`.
- Updates `jobs.ck_jobs_valid_job_type` batch-safely to permit `'execute_analytical_plan'`.
- Preserves existing `0006` governance, workflow, idempotency, audit, and job tables untouched.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_analytical_execution_foundation"
down_revision: str | Sequence[str] | None = "0006_preprocessing_governance_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _build_jobs_table_snapshot(*, job_type_check_sql: str) -> sa.Table:
    """Explicit `jobs` table shape for offline (`--sql`) SQLite batch rebuilds."""
    meta = sa.MetaData()
    tbl = sa.Table(
        "jobs",
        meta,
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
        sa.CheckConstraint(job_type_check_sql, name="ck_jobs_valid_job_type"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_jobs_valid_status",
        ),
        sa.CheckConstraint("fencing_token >= 1", name="ck_jobs_positive_fencing_token"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_jobs_non_negative_attempt_count"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_jobs_positive_max_attempts"),
        sa.CheckConstraint("row_version >= 1", name="ck_jobs_positive_row_version"),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name="fk_jobs_workspace_id_workspaces",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name="fk_jobs_project_id_projects",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name="fk_jobs_dataset_version_id_dataset_versions",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_jobs_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
    )
    sa.Index("ix_jobs_workspace_id", tbl.c.workspace_id)
    sa.Index("ix_jobs_project_id", tbl.c.project_id)
    sa.Index("ix_jobs_workflow_id", tbl.c.workflow_id)
    sa.Index("ix_jobs_dataset_version_id", tbl.c.dataset_version_id)
    sa.Index("ix_jobs_created_by_user_id", tbl.c.created_by_user_id)
    sa.Index(
        "ix_jobs_ws_proj_status_created",
        tbl.c.workspace_id,
        tbl.c.project_id,
        tbl.c.status,
        tbl.c.created_at,
    )
    sa.Index("ix_jobs_dataset_version_type", tbl.c.dataset_version_id, tbl.c.job_type)
    return tbl


def upgrade() -> None:
    """Create Phase 4.11 analytical tables and widen jobs.ck_jobs_valid_job_type."""
    op.create_table(
        "analytical_plans",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("objective", sa.String(length=2000), nullable=True),
        sa.Column("active_plan_version_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'rejected', "
            "'revision_required', 'executing', 'completed', 'failed', 'cancelled')",
            name=op.f("ck_analytical_plans_valid_status"),
        ),
        sa.CheckConstraint(
            "row_version >= 1", name=op.f("ck_analytical_plans_positive_row_version")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_analytical_plans_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_analytical_plans_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_analytical_plans_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_analytical_plans_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analytical_plans")),
    )
    op.create_index(
        op.f("ix_analytical_plans_workspace_id"), "analytical_plans", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_analytical_plans_project_id"), "analytical_plans", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_analytical_plans_workflow_id"), "analytical_plans", ["workflow_id"], unique=False
    )
    op.create_index(
        op.f("ix_analytical_plans_created_by_user_id"),
        "analytical_plans",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analytical_plans_active_plan_version_id"),
        "analytical_plans",
        ["active_plan_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_analytical_plans_ws_proj_created",
        "analytical_plans",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_analytical_plans_wf_created",
        "analytical_plans",
        ["workflow_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "plan_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=False),
        sa.Column("analytical_plan_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_version_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_sha256", sa.String(length=64), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("supersedes_plan_version_id", sa.String(length=36), nullable=True),
        sa.Column("assumptions_json", sa.Text(), nullable=False),
        sa.Column("expected_outputs_json", sa.Text(), nullable=False),
        sa.Column("rationale", sa.String(length=2000), nullable=True),
        sa.Column("canonical_schema_version", sa.String(length=16), nullable=False),
        sa.Column("canonical_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "version_number >= 1", name=op.f("ck_plan_versions_positive_version_number")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'rejected', "
            "'revision_required', 'superseded', 'invalidated', 'executing', 'completed', 'failed')",
            name=op.f("ck_plan_versions_valid_status"),
        ),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_plan_versions_positive_row_version")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_plan_versions_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_plan_versions_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_plan_versions_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["analytical_plan_id"],
            ["analytical_plans.id"],
            name=op.f("fk_plan_versions_analytical_plan_id_analytical_plans"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_plan_versions_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["approval_policy_versions.id"],
            name=op.f("fk_plan_versions_policy_version_id_approval_policy_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_plan_versions_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_plan_version_id"],
            ["plan_versions.id"],
            name=op.f("fk_plan_versions_supersedes_plan_version_id_plan_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_versions")),
        sa.UniqueConstraint(
            "analytical_plan_id",
            "version_number",
            name="uq_plan_versions_plan_version_number",
        ),
    )
    op.create_index(
        op.f("ix_plan_versions_workspace_id"), "plan_versions", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_plan_versions_project_id"), "plan_versions", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_plan_versions_workflow_id"), "plan_versions", ["workflow_id"], unique=False
    )
    op.create_index(
        op.f("ix_plan_versions_analytical_plan_id"),
        "plan_versions",
        ["analytical_plan_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_plan_versions_dataset_version_id"),
        "plan_versions",
        ["dataset_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_plan_versions_policy_version_id"),
        "plan_versions",
        ["policy_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_plan_versions_created_by_user_id"),
        "plan_versions",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_plan_versions_ws_proj_created",
        "plan_versions",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "plan_steps",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("plan_version_id", sa.String(length=36), nullable=False),
        sa.Column("step_key", sa.String(length=64), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("tool_id", sa.String(length=128), nullable=False),
        sa.Column("tool_version", sa.String(length=32), nullable=False),
        sa.Column("parameters_json", sa.Text(), nullable=False),
        sa.Column("depends_on_step_keys_json", sa.Text(), nullable=False),
        sa.Column("rationale", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("step_order >= 1", name=op.f("ck_plan_steps_positive_step_order")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_plan_steps_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_plan_steps_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_version_id"],
            ["plan_versions.id"],
            name=op.f("fk_plan_steps_plan_version_id_plan_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_steps")),
        sa.UniqueConstraint("plan_version_id", "step_key", name="uq_plan_steps_version_key"),
        sa.UniqueConstraint("plan_version_id", "step_order", name="uq_plan_steps_version_order"),
    )
    op.create_index(
        op.f("ix_plan_steps_workspace_id"), "plan_steps", ["workspace_id"], unique=False
    )
    op.create_index(op.f("ix_plan_steps_project_id"), "plan_steps", ["project_id"], unique=False)
    op.create_index(
        op.f("ix_plan_steps_plan_version_id"), "plan_steps", ["plan_version_id"], unique=False
    )

    op.create_table(
        "tool_executions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("plan_version_id", sa.String(length=36), nullable=False),
        sa.Column("plan_step_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_version_id", sa.String(length=36), nullable=False),
        sa.Column("approval_request_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("tool_id", sa.String(length=128), nullable=False),
        sa.Column("tool_version", sa.String(length=32), nullable=False),
        sa.Column("parameters_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("fencing_token", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name=op.f("ck_tool_executions_valid_status"),
        ),
        sa.CheckConstraint(
            "fencing_token >= 1", name=op.f("ck_tool_executions_positive_fencing_token")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_tool_executions_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_tool_executions_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_tool_executions_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_tool_executions_job_id_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_version_id"],
            ["plan_versions.id"],
            name=op.f("fk_tool_executions_plan_version_id_plan_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_step_id"],
            ["plan_steps.id"],
            name=op.f("fk_tool_executions_plan_step_id_plan_steps"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_tool_executions_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_request_id"],
            ["approval_requests.id"],
            name=op.f("fk_tool_executions_approval_request_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_tool_executions_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tool_executions")),
        sa.UniqueConstraint("plan_version_id", "plan_step_id", name="uq_tool_exec_plan_step"),
    )
    op.create_index(
        op.f("ix_tool_executions_workspace_id"), "tool_executions", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_tool_executions_project_id"), "tool_executions", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_tool_executions_workflow_id"), "tool_executions", ["workflow_id"], unique=False
    )
    op.create_index(op.f("ix_tool_executions_job_id"), "tool_executions", ["job_id"], unique=False)
    op.create_index(
        op.f("ix_tool_executions_plan_version_id"),
        "tool_executions",
        ["plan_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_executions_plan_step_id"), "tool_executions", ["plan_step_id"], unique=False
    )
    op.create_index(
        op.f("ix_tool_executions_dataset_version_id"),
        "tool_executions",
        ["dataset_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_executions_approval_request_id"),
        "tool_executions",
        ["approval_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_tool_executions_created_by_user_id"),
        "tool_executions",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_tool_executions_wf_created",
        "tool_executions",
        ["workflow_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_tool_executions_ws_proj_status",
        "tool_executions",
        ["workspace_id", "project_id", "status"],
        unique=False,
    )

    op.create_table(
        "analytical_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("tool_execution_id", sa.String(length=36), nullable=False),
        sa.Column("plan_version_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_version_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_sha256", sa.String(length=64), nullable=False),
        sa.Column("tool_id", sa.String(length=128), nullable=False),
        sa.Column("tool_version", sa.String(length=32), nullable=False),
        sa.Column("method_name", sa.String(length=200), nullable=False),
        sa.Column("valid_sample_count", sa.Integer(), nullable=False),
        sa.Column("values_json", sa.Text(), nullable=False),
        sa.Column("units_json", sa.Text(), nullable=False),
        sa.Column("undefined_explanations_json", sa.Text(), nullable=False),
        sa.Column("warnings_json", sa.Text(), nullable=False),
        sa.Column("reproducibility_json", sa.Text(), nullable=False),
        sa.Column("governance_status", sa.String(length=32), nullable=False),
        sa.Column("result_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "governance_status IN ('pending_gate', 'blocked')",
            name=op.f("ck_analytical_results_valid_governance_status"),
        ),
        sa.CheckConstraint(
            "valid_sample_count >= 0",
            name=op.f("ck_analytical_results_non_negative_sample_count"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_analytical_results_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_analytical_results_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_analytical_results_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tool_execution_id"],
            ["tool_executions.id"],
            name=op.f("fk_analytical_results_tool_execution_id_tool_executions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["plan_version_id"],
            ["plan_versions.id"],
            name=op.f("fk_analytical_results_plan_version_id_plan_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_analytical_results_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analytical_results")),
        sa.UniqueConstraint("tool_execution_id", name="uq_analytical_results_tool_execution_id"),
    )
    op.create_index(
        op.f("ix_analytical_results_workspace_id"),
        "analytical_results",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analytical_results_project_id"), "analytical_results", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_analytical_results_workflow_id"),
        "analytical_results",
        ["workflow_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analytical_results_tool_execution_id"),
        "analytical_results",
        ["tool_execution_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analytical_results_plan_version_id"),
        "analytical_results",
        ["plan_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analytical_results_dataset_version_id"),
        "analytical_results",
        ["dataset_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_analytical_results_wf_created",
        "analytical_results",
        ["workflow_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_analytical_results_ws_proj",
        "analytical_results",
        ["workspace_id", "project_id"],
        unique=False,
    )

    op.create_table(
        "validation_reports",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("tool_execution_id", sa.String(length=36), nullable=False),
        sa.Column("analytical_result_id", sa.String(length=36), nullable=False),
        sa.Column("has_critical_failure", sa.Boolean(), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_validation_reports_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_validation_reports_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_validation_reports_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tool_execution_id"],
            ["tool_executions.id"],
            name=op.f("fk_validation_reports_tool_execution_id_tool_executions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["analytical_result_id"],
            ["analytical_results.id"],
            name=op.f("fk_validation_reports_analytical_result_id_analytical_results"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_validation_reports")),
        sa.UniqueConstraint("tool_execution_id", name="uq_validation_reports_tool_execution_id"),
    )
    op.create_index(
        op.f("ix_validation_reports_workspace_id"),
        "validation_reports",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_validation_reports_project_id"), "validation_reports", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_validation_reports_workflow_id"),
        "validation_reports",
        ["workflow_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_validation_reports_tool_execution_id"),
        "validation_reports",
        ["tool_execution_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_validation_reports_analytical_result_id"),
        "validation_reports",
        ["analytical_result_id"],
        unique=False,
    )
    op.create_index(
        "ix_validation_reports_wf_created",
        "validation_reports",
        ["workflow_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "validation_checks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("validation_report_id", sa.String(length=36), nullable=False),
        sa.Column("check_code", sa.String(length=64), nullable=False),
        sa.Column("level", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "level IN ('input', 'methodology', 'numerical', 'cross_result', "
            "'interpretation', 'governance')",
            name=op.f("ck_validation_checks_valid_level"),
        ),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'critical')",
            name=op.f("ck_validation_checks_valid_severity"),
        ),
        sa.ForeignKeyConstraint(
            ["validation_report_id"],
            ["validation_reports.id"],
            name=op.f("fk_validation_checks_validation_report_id_validation_reports"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_validation_checks")),
    )
    op.create_index(
        op.f("ix_validation_checks_validation_report_id"),
        "validation_checks",
        ["validation_report_id"],
        unique=False,
    )

    jobs_v6 = _build_jobs_table_snapshot(
        job_type_check_sql="job_type IN ('profile_dataset_version', 'execute_transformation')"
    )
    with op.batch_alter_table("jobs", schema=None, copy_from=jobs_v6) as batch_op:
        batch_op.drop_constraint(op.f("ck_jobs_valid_job_type"), type_="check")
        batch_op.create_check_constraint(
            op.f("ck_jobs_valid_job_type"),
            "job_type IN ('profile_dataset_version', 'execute_transformation', "
            "'execute_analytical_plan')",
        )


def downgrade() -> None:
    """Reverse Phase 4.11 analytical tables and restore Phase 4.8 jobs.job_type check."""
    jobs_v7 = _build_jobs_table_snapshot(
        job_type_check_sql=(
            "job_type IN ('profile_dataset_version', 'execute_transformation', "
            "'execute_analytical_plan')"
        )
    )
    with op.batch_alter_table("jobs", schema=None, copy_from=jobs_v7) as batch_op:
        batch_op.drop_constraint(op.f("ck_jobs_valid_job_type"), type_="check")
        batch_op.create_check_constraint(
            op.f("ck_jobs_valid_job_type"),
            "job_type IN ('profile_dataset_version', 'execute_transformation')",
        )

    op.drop_index(op.f("ix_validation_checks_validation_report_id"), table_name="validation_checks")
    op.drop_table("validation_checks")

    op.drop_index("ix_validation_reports_wf_created", table_name="validation_reports")
    op.drop_index(
        op.f("ix_validation_reports_analytical_result_id"), table_name="validation_reports"
    )
    op.drop_index(op.f("ix_validation_reports_tool_execution_id"), table_name="validation_reports")
    op.drop_index(op.f("ix_validation_reports_workflow_id"), table_name="validation_reports")
    op.drop_index(op.f("ix_validation_reports_project_id"), table_name="validation_reports")
    op.drop_index(op.f("ix_validation_reports_workspace_id"), table_name="validation_reports")
    op.drop_table("validation_reports")

    op.drop_index("ix_analytical_results_ws_proj", table_name="analytical_results")
    op.drop_index("ix_analytical_results_wf_created", table_name="analytical_results")
    op.drop_index(op.f("ix_analytical_results_dataset_version_id"), table_name="analytical_results")
    op.drop_index(op.f("ix_analytical_results_plan_version_id"), table_name="analytical_results")
    op.drop_index(op.f("ix_analytical_results_tool_execution_id"), table_name="analytical_results")
    op.drop_index(op.f("ix_analytical_results_workflow_id"), table_name="analytical_results")
    op.drop_index(op.f("ix_analytical_results_project_id"), table_name="analytical_results")
    op.drop_index(op.f("ix_analytical_results_workspace_id"), table_name="analytical_results")
    op.drop_table("analytical_results")

    op.drop_index("ix_tool_executions_ws_proj_status", table_name="tool_executions")
    op.drop_index("ix_tool_executions_wf_created", table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_created_by_user_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_approval_request_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_dataset_version_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_plan_step_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_plan_version_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_job_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_workflow_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_project_id"), table_name="tool_executions")
    op.drop_index(op.f("ix_tool_executions_workspace_id"), table_name="tool_executions")
    op.drop_table("tool_executions")

    op.drop_index(op.f("ix_plan_steps_plan_version_id"), table_name="plan_steps")
    op.drop_index(op.f("ix_plan_steps_project_id"), table_name="plan_steps")
    op.drop_index(op.f("ix_plan_steps_workspace_id"), table_name="plan_steps")
    op.drop_table("plan_steps")

    op.drop_index("ix_plan_versions_ws_proj_created", table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_created_by_user_id"), table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_policy_version_id"), table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_dataset_version_id"), table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_analytical_plan_id"), table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_workflow_id"), table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_project_id"), table_name="plan_versions")
    op.drop_index(op.f("ix_plan_versions_workspace_id"), table_name="plan_versions")
    op.drop_table("plan_versions")

    op.drop_index("ix_analytical_plans_wf_created", table_name="analytical_plans")
    op.drop_index("ix_analytical_plans_ws_proj_created", table_name="analytical_plans")
    op.drop_index(op.f("ix_analytical_plans_active_plan_version_id"), table_name="analytical_plans")
    op.drop_index(op.f("ix_analytical_plans_created_by_user_id"), table_name="analytical_plans")
    op.drop_index(op.f("ix_analytical_plans_workflow_id"), table_name="analytical_plans")
    op.drop_index(op.f("ix_analytical_plans_project_id"), table_name="analytical_plans")
    op.drop_index(op.f("ix_analytical_plans_workspace_id"), table_name="analytical_plans")
    op.drop_table("analytical_plans")
