"""Create Phase 4.8 workflows, preprocessing, G2 governance, idempotency, and audit tables.

Revision ID: 0006_preprocessing_governance_foundation
Revises: 0005_dataset_profiling_foundation
Create Date: 2026-12-22 06:50:00+00:00

Notes:
- Sequencing decision (Option A, Product Owner approved 2026-12-22): brings minimal
  Phase 5-compatible `workflows` draft persistence forward so API_SPECIFICATION.md
  `/api/v1/workflows/{id}/transformations` routes exist without provisional URLs or LangGraph.
- Creates `workflows`, `approval_policy_versions`, `transformation_proposals`,
  `approval_requests`, `approval_decisions`, `approval_invalidations`,
  `transformation_executions`, `idempotency_records`, and `audit_events`.
- Updates `jobs.ck_jobs_valid_job_type` batch-safely to permit `'execute_transformation'`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_preprocessing_governance_foundation"
down_revision: str | Sequence[str] | None = "0005_dataset_profiling_foundation"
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
    """Create Phase 4.8 governance/preprocessing tables and widen jobs.job_type check."""
    op.create_table(
        "workflows",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'queued', 'running', 'awaiting_approval', "
            "'awaiting_clarification', 'revision_required', 'rejected', "
            "'validation_failed', 'paused', 'failed', 'cancelling', 'cancelled', "
            "'completed', 'published')",
            name=op.f("ck_workflows_valid_status"),
        ),
        sa.CheckConstraint(
            "stage IN ('ingestion_profiling', 'planning_g1', 'preparation_g2', "
            "'execution_g3', 'reporting_g4', 'publication_passport')",
            name=op.f("ck_workflows_valid_stage"),
        ),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_workflows_positive_row_version")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workflows_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_workflows_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_workflows_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workflows")),
    )
    op.create_index(op.f("ix_workflows_workspace_id"), "workflows", ["workspace_id"], unique=False)
    op.create_index(op.f("ix_workflows_project_id"), "workflows", ["project_id"], unique=False)
    op.create_index(
        op.f("ix_workflows_created_by_user_id"), "workflows", ["created_by_user_id"], unique=False
    )
    op.create_index(
        "ix_workflows_ws_proj_created",
        "workflows",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "approval_policy_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("policy_key", sa.String(length=64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("rules_json", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "version_number >= 1", name=op.f("ck_approval_policy_versions_positive_version_number")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_policy_versions")),
        sa.UniqueConstraint(
            "policy_key", "version_number", name="uq_approval_policy_versions_key_version"
        ),
    )
    op.create_index(
        op.f("ix_approval_policy_versions_policy_key"),
        "approval_policy_versions",
        ["policy_key"],
        unique=False,
    )

    op.create_table(
        "transformation_proposals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("parent_dataset_version_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("proposal_version", sa.Integer(), nullable=False),
        sa.Column("supersedes_proposal_id", sa.String(length=36), nullable=True),
        sa.Column("recipe_json", sa.Text(), nullable=False),
        sa.Column("preview_json", sa.Text(), nullable=False),
        sa.Column("materiality_tier", sa.String(length=8), nullable=False),
        sa.Column("requires_g2", sa.Boolean(), nullable=False),
        sa.Column("g2_skip_justification", sa.String(length=500), nullable=True),
        sa.Column("canonical_schema_version", sa.String(length=16), nullable=False),
        sa.Column("canonical_hash", sa.String(length=64), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "proposal_version >= 1",
            name=op.f("ck_transformation_proposals_positive_proposal_version"),
        ),
        sa.CheckConstraint(
            "materiality_tier IN ('R0', 'R1', 'R2', 'R3', 'R4')",
            name=op.f("ck_transformation_proposals_valid_tier"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_review', 'approved', 'rejected', "
            "'revision_required', 'superseded', 'executed', 'failed')",
            name=op.f("ck_transformation_proposals_valid_status"),
        ),
        sa.CheckConstraint(
            "row_version >= 1", name=op.f("ck_transformation_proposals_positive_row_version")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_transformation_proposals_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_transformation_proposals_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_transformation_proposals_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dataset_id"],
            ["datasets.id"],
            name=op.f("fk_transformation_proposals_dataset_id_datasets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_transformation_proposals_parent_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_transformation_proposals_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_proposal_id"],
            ["transformation_proposals.id"],
            name=op.f(
                "fk_transformation_proposals_supersedes_proposal_id_transformation_proposals"
            ),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["approval_policy_versions.id"],
            name=op.f("fk_transformation_proposals_policy_version_id_approval_policy_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transformation_proposals")),
    )
    op.create_index(
        op.f("ix_transformation_proposals_workspace_id"),
        "transformation_proposals",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_proposals_project_id"),
        "transformation_proposals",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_proposals_workflow_id"),
        "transformation_proposals",
        ["workflow_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_proposals_dataset_id"),
        "transformation_proposals",
        ["dataset_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_proposals_parent_dataset_version_id"),
        "transformation_proposals",
        ["parent_dataset_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_proposals_created_by_user_id"),
        "transformation_proposals",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_proposals_policy_version_id"),
        "transformation_proposals",
        ["policy_version_id"],
        unique=False,
    )
    op.create_index(
        "ix_transformation_proposals_wf_created",
        "transformation_proposals",
        ["workflow_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_transformation_proposals_ws_proj",
        "transformation_proposals",
        ["workspace_id", "project_id"],
        unique=False,
    )

    op.create_table(
        "approval_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("gate", sa.String(length=8), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("proposal_version", sa.Integer(), nullable=False),
        sa.Column("canonical_hash", sa.String(length=64), nullable=False),
        sa.Column("dependency_refs_json", sa.Text(), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("requested_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("rationale", sa.String(length=1000), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "gate IN ('G1', 'G2', 'G3', 'G4')", name=op.f("ck_approval_requests_valid_gate")
        ),
        sa.CheckConstraint(
            "proposal_version >= 1", name=op.f("ck_approval_requests_positive_proposal_version")
        ),
        sa.CheckConstraint(
            "status IN ('created', 'pending', 'approved', 'rejected', "
            "'revision_required', 'cancelled', 'superseded', 'invalidated')",
            name=op.f("ck_approval_requests_valid_status"),
        ),
        sa.CheckConstraint(
            "row_version >= 1", name=op.f("ck_approval_requests_positive_row_version")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_approval_requests_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_approval_requests_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_approval_requests_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["approval_policy_versions.id"],
            name=op.f("fk_approval_requests_policy_version_id_approval_policy_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
            name=op.f("fk_approval_requests_requested_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_requests")),
    )
    op.create_index(
        op.f("ix_approval_requests_workspace_id"),
        "approval_requests",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_project_id"), "approval_requests", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_approval_requests_workflow_id"), "approval_requests", ["workflow_id"], unique=False
    )
    op.create_index(
        op.f("ix_approval_requests_policy_version_id"),
        "approval_requests",
        ["policy_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_requested_by_user_id"),
        "approval_requests",
        ["requested_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_requests_ws_proj_status",
        "approval_requests",
        ["workspace_id", "project_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_approval_requests_target",
        "approval_requests",
        ["target_type", "target_id"],
        unique=False,
    )

    op.create_table(
        "approval_decisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("approval_request_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("comments", sa.String(length=1000), nullable=True),
        sa.Column("canonical_hash", sa.String(length=64), nullable=False),
        sa.Column("policy_version_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('approve', 'reject', 'revision_required', "
            "'modify_proposal', 'request_explanation', 'defer', 'cancel')",
            name=op.f("ck_approval_decisions_valid_decision"),
        ),
        sa.ForeignKeyConstraint(
            ["approval_request_id"],
            ["approval_requests.id"],
            name=op.f("fk_approval_decisions_approval_request_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_approval_decisions_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_approval_decisions_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_approval_decisions_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["policy_version_id"],
            ["approval_policy_versions.id"],
            name=op.f("fk_approval_decisions_policy_version_id_approval_policy_versions"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_decisions")),
    )
    op.create_index(
        op.f("ix_approval_decisions_approval_request_id"),
        "approval_decisions",
        ["approval_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_decisions_workspace_id"),
        "approval_decisions",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_decisions_project_id"), "approval_decisions", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_approval_decisions_actor_user_id"),
        "approval_decisions",
        ["actor_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_decisions_request_created",
        "approval_decisions",
        ["approval_request_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "approval_invalidations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("approval_request_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("reason_detail", sa.String(length=500), nullable=False),
        sa.Column("triggered_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["approval_request_id"],
            ["approval_requests.id"],
            name=op.f("fk_approval_invalidations_approval_request_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_approval_invalidations_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_approval_invalidations_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["triggered_by_user_id"],
            ["users.id"],
            name=op.f("fk_approval_invalidations_triggered_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_invalidations")),
    )
    op.create_index(
        op.f("ix_approval_invalidations_approval_request_id"),
        "approval_invalidations",
        ["approval_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_invalidations_workspace_id"),
        "approval_invalidations",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_invalidations_project_id"),
        "approval_invalidations",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        "ix_approval_invalidations_request_created",
        "approval_invalidations",
        ["approval_request_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "transformation_executions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=False),
        sa.Column("proposal_id", sa.String(length=36), nullable=False),
        sa.Column("approval_request_id", sa.String(length=36), nullable=True),
        sa.Column("approval_decision_id", sa.String(length=36), nullable=True),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("parent_dataset_version_id", sa.String(length=36), nullable=False),
        sa.Column("output_dataset_version_id", sa.String(length=36), nullable=True),
        sa.Column("output_artifact_id", sa.String(length=36), nullable=True),
        sa.Column("output_sha256", sa.String(length=64), nullable=True),
        sa.Column("recipe_json", sa.Text(), nullable=False),
        sa.Column("parameters_digest", sa.String(length=64), nullable=False),
        sa.Column("materiality_tier", sa.String(length=8), nullable=False),
        sa.Column("g2_skipped", sa.Boolean(), nullable=False),
        sa.Column("g2_skip_justification", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name=op.f("ck_transformation_executions_valid_status"),
        ),
        sa.CheckConstraint(
            "materiality_tier IN ('R0', 'R1', 'R2', 'R3', 'R4')",
            name=op.f("ck_transformation_executions_valid_tier"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_transformation_executions_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_transformation_executions_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_transformation_executions_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["transformation_proposals.id"],
            name=op.f("fk_transformation_executions_proposal_id_transformation_proposals"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_request_id"],
            ["approval_requests.id"],
            name=op.f("fk_transformation_executions_approval_request_id_approval_requests"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_decision_id"],
            ["approval_decisions.id"],
            name=op.f("fk_transformation_executions_approval_decision_id_approval_decisions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_transformation_executions_job_id_jobs"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parent_dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_transformation_executions_parent_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["output_dataset_version_id"],
            ["dataset_versions.id"],
            name=op.f("fk_transformation_executions_output_dataset_version_id_dataset_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["output_artifact_id"],
            ["artifacts.id"],
            name=op.f("fk_transformation_executions_output_artifact_id_artifacts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transformation_executions")),
        sa.UniqueConstraint("proposal_id", name="uq_transformation_executions_proposal_id"),
        sa.UniqueConstraint("job_id", name="uq_transformation_executions_job_id"),
    )
    op.create_index(
        op.f("ix_transformation_executions_workspace_id"),
        "transformation_executions",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_executions_project_id"),
        "transformation_executions",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_executions_workflow_id"),
        "transformation_executions",
        ["workflow_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_executions_parent_dataset_version_id"),
        "transformation_executions",
        ["parent_dataset_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_transformation_executions_output_dataset_version_id"),
        "transformation_executions",
        ["output_dataset_version_id"],
        unique=False,
    )

    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("operation", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("response_status_code", sa.Integer(), nullable=False),
        sa.Column("response_body_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_idempotency_records_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_idempotency_records_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_idempotency_records")),
        sa.UniqueConstraint(
            "actor_user_id",
            "operation",
            "target_id",
            "idempotency_key",
            name="uq_idempotency_records_scope_key",
        ),
    )
    op.create_index(
        op.f("ix_idempotency_records_workspace_id"),
        "idempotency_records",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_idempotency_records_actor_user_id"),
        "idempotency_records",
        ["actor_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_idempotency_records_expires_at",
        "idempotency_records",
        ["expires_at"],
        unique=False,
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_audit_events_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_audit_events_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_audit_events_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_audit_events_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_workspace_id"), "audit_events", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_audit_events_project_id"), "audit_events", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_audit_events_workflow_id"), "audit_events", ["workflow_id"], unique=False
    )
    op.create_index(
        op.f("ix_audit_events_actor_user_id"), "audit_events", ["actor_user_id"], unique=False
    )
    op.create_index(
        "ix_audit_events_ws_proj_created",
        "audit_events",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_audit_events_entity",
        "audit_events",
        ["entity_type", "entity_id"],
        unique=False,
    )

    jobs_v5 = _build_jobs_table_snapshot(
        job_type_check_sql="job_type IN ('profile_dataset_version')"
    )
    with op.batch_alter_table("jobs", schema=None, copy_from=jobs_v5) as batch_op:
        batch_op.drop_constraint(op.f("ck_jobs_valid_job_type"), type_="check")
        batch_op.create_check_constraint(
            op.f("ck_jobs_valid_job_type"),
            "job_type IN ('profile_dataset_version', 'execute_transformation')",
        )


def downgrade() -> None:
    """Reverse Phase 4.8 tables and restore Phase 4.5 jobs.job_type check constraint."""
    jobs_v6 = _build_jobs_table_snapshot(
        job_type_check_sql="job_type IN ('profile_dataset_version', 'execute_transformation')"
    )
    with op.batch_alter_table("jobs", schema=None, copy_from=jobs_v6) as batch_op:
        batch_op.drop_constraint(op.f("ck_jobs_valid_job_type"), type_="check")
        batch_op.create_check_constraint(
            op.f("ck_jobs_valid_job_type"),
            "job_type IN ('profile_dataset_version')",
        )

    op.drop_index("ix_audit_events_entity", table_name="audit_events")
    op.drop_index("ix_audit_events_ws_proj_created", table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_actor_user_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_workflow_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_project_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_workspace_id"), table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_index("ix_idempotency_records_expires_at", table_name="idempotency_records")
    op.drop_index(op.f("ix_idempotency_records_actor_user_id"), table_name="idempotency_records")
    op.drop_index(op.f("ix_idempotency_records_workspace_id"), table_name="idempotency_records")
    op.drop_table("idempotency_records")

    op.drop_index(
        op.f("ix_transformation_executions_output_dataset_version_id"),
        table_name="transformation_executions",
    )
    op.drop_index(
        op.f("ix_transformation_executions_parent_dataset_version_id"),
        table_name="transformation_executions",
    )
    op.drop_index(
        op.f("ix_transformation_executions_workflow_id"), table_name="transformation_executions"
    )
    op.drop_index(
        op.f("ix_transformation_executions_project_id"), table_name="transformation_executions"
    )
    op.drop_index(
        op.f("ix_transformation_executions_workspace_id"), table_name="transformation_executions"
    )
    op.drop_table("transformation_executions")

    op.drop_index("ix_approval_invalidations_request_created", table_name="approval_invalidations")
    op.drop_index(op.f("ix_approval_invalidations_project_id"), table_name="approval_invalidations")
    op.drop_index(
        op.f("ix_approval_invalidations_workspace_id"), table_name="approval_invalidations"
    )
    op.drop_index(
        op.f("ix_approval_invalidations_approval_request_id"),
        table_name="approval_invalidations",
    )
    op.drop_table("approval_invalidations")

    op.drop_index("ix_approval_decisions_request_created", table_name="approval_decisions")
    op.drop_index(op.f("ix_approval_decisions_actor_user_id"), table_name="approval_decisions")
    op.drop_index(op.f("ix_approval_decisions_project_id"), table_name="approval_decisions")
    op.drop_index(op.f("ix_approval_decisions_workspace_id"), table_name="approval_decisions")
    op.drop_index(
        op.f("ix_approval_decisions_approval_request_id"), table_name="approval_decisions"
    )
    op.drop_table("approval_decisions")

    op.drop_index("ix_approval_requests_target", table_name="approval_requests")
    op.drop_index("ix_approval_requests_ws_proj_status", table_name="approval_requests")
    op.drop_index(op.f("ix_approval_requests_requested_by_user_id"), table_name="approval_requests")
    op.drop_index(op.f("ix_approval_requests_policy_version_id"), table_name="approval_requests")
    op.drop_index(op.f("ix_approval_requests_workflow_id"), table_name="approval_requests")
    op.drop_index(op.f("ix_approval_requests_project_id"), table_name="approval_requests")
    op.drop_index(op.f("ix_approval_requests_workspace_id"), table_name="approval_requests")
    op.drop_table("approval_requests")

    op.drop_index("ix_transformation_proposals_ws_proj", table_name="transformation_proposals")
    op.drop_index("ix_transformation_proposals_wf_created", table_name="transformation_proposals")
    op.drop_index(
        op.f("ix_transformation_proposals_policy_version_id"),
        table_name="transformation_proposals",
    )
    op.drop_index(
        op.f("ix_transformation_proposals_created_by_user_id"),
        table_name="transformation_proposals",
    )
    op.drop_index(
        op.f("ix_transformation_proposals_parent_dataset_version_id"),
        table_name="transformation_proposals",
    )
    op.drop_index(
        op.f("ix_transformation_proposals_dataset_id"), table_name="transformation_proposals"
    )
    op.drop_index(
        op.f("ix_transformation_proposals_workflow_id"), table_name="transformation_proposals"
    )
    op.drop_index(
        op.f("ix_transformation_proposals_project_id"), table_name="transformation_proposals"
    )
    op.drop_index(
        op.f("ix_transformation_proposals_workspace_id"), table_name="transformation_proposals"
    )
    op.drop_table("transformation_proposals")

    op.drop_index(
        op.f("ix_approval_policy_versions_policy_key"), table_name="approval_policy_versions"
    )
    op.drop_table("approval_policy_versions")

    op.drop_index("ix_workflows_ws_proj_created", table_name="workflows")
    op.drop_index(op.f("ix_workflows_created_by_user_id"), table_name="workflows")
    op.drop_index(op.f("ix_workflows_project_id"), table_name="workflows")
    op.drop_index(op.f("ix_workflows_workspace_id"), table_name="workflows")
    op.drop_table("workflows")
