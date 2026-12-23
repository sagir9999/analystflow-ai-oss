"""Phase 5.2 durable AI budgets, usage records, conversations, and messages foundation.

Revision ID: 0009_ai_usage_budget_conversation_foundation
Revises: 0008_project_deletion_foundation
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_ai_usage_budget_conversation_foundation"
down_revision: str | None = "0008_project_deletion_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "budgets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("scope_type", sa.String(length=24), nullable=False),
        sa.Column("period_key", sa.String(length=16), nullable=False),
        sa.Column("limit_usd_micro", sa.BigInteger(), nullable=False),
        sa.Column("spent_usd_micro", sa.BigInteger(), nullable=False),
        sa.Column("reserved_usd_micro", sa.BigInteger(), nullable=False),
        sa.Column("max_calls_per_workflow", sa.Integer(), nullable=False),
        sa.Column("max_input_tokens_per_workflow", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens_per_workflow", sa.Integer(), nullable=False),
        sa.Column("max_concurrent_calls", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "scope_type IN ('workspace_monthly', 'project')",
            name=op.f("ck_budgets_valid_scope_type"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'exhausted', 'suspended')",
            name=op.f("ck_budgets_valid_status"),
        ),
        sa.CheckConstraint("limit_usd_micro >= 0", name=op.f("ck_budgets_non_negative_limit")),
        sa.CheckConstraint("spent_usd_micro >= 0", name=op.f("ck_budgets_non_negative_spent")),
        sa.CheckConstraint(
            "reserved_usd_micro >= 0", name=op.f("ck_budgets_non_negative_reserved")
        ),
        sa.CheckConstraint(
            "max_calls_per_workflow >= 0", name=op.f("ck_budgets_non_negative_max_calls")
        ),
        sa.CheckConstraint(
            "max_input_tokens_per_workflow >= 0",
            name=op.f("ck_budgets_non_negative_max_in_tokens"),
        ),
        sa.CheckConstraint(
            "max_output_tokens_per_workflow >= 0",
            name=op.f("ck_budgets_non_negative_max_out_tokens"),
        ),
        sa.CheckConstraint(
            "max_concurrent_calls >= 1", name=op.f("ck_budgets_positive_max_concurrent")
        ),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_budgets_positive_row_version")),
        sa.CheckConstraint(
            "(scope_type = 'project' AND project_id IS NOT NULL AND period_key = 'lifetime') "
            "OR (scope_type = 'workspace_monthly' AND project_id IS NULL)",
            name=op.f("ck_budgets_coherent_scope_period"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_budgets_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_budgets_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budgets")),
    )
    op.create_index(op.f("ix_budgets_workspace_id"), "budgets", ["workspace_id"], unique=False)
    op.create_index(op.f("ix_budgets_project_id"), "budgets", ["project_id"], unique=False)
    op.create_index("ix_budgets_ws_proj", "budgets", ["workspace_id", "project_id"], unique=False)
    op.create_index(
        "uq_budgets_ws_monthly_period",
        "budgets",
        ["workspace_id", "period_key"],
        unique=True,
        sqlite_where=sa.text("project_id IS NULL"),
        postgresql_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "uq_budgets_project_lifetime",
        "budgets",
        ["workspace_id", "project_id"],
        unique=True,
        sqlite_where=sa.text("project_id IS NOT NULL"),
        postgresql_where=sa.text("project_id IS NOT NULL"),
    )

    op.create_table(
        "ai_usage_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("actor_user_id", sa.String(length=36), nullable=False),
        sa.Column("budget_workspace_id", sa.String(length=36), nullable=True),
        sa.Column("budget_project_id", sa.String(length=36), nullable=True),
        sa.Column("request_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("period_key", sa.String(length=16), nullable=False),
        sa.Column("purpose", sa.String(length=48), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("policy_decision", sa.String(length=16), nullable=False),
        sa.Column("denial_reason", sa.String(length=128), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("reserved_input_tokens", sa.Integer(), nullable=False),
        sa.Column("reserved_output_tokens", sa.Integer(), nullable=False),
        sa.Column("reserved_cost_usd_micro", sa.BigInteger(), nullable=False),
        sa.Column("actual_input_tokens", sa.Integer(), nullable=True),
        sa.Column("actual_output_tokens", sa.Integer(), nullable=True),
        sa.Column("actual_cost_usd_micro", sa.BigInteger(), nullable=True),
        sa.Column("overrun_usd_micro", sa.BigInteger(), nullable=False),
        sa.Column("usage_estimated", sa.Boolean(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("owner_instance_id", sa.String(length=64), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("slot_released", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "classification IN ('public', 'internal', 'confidential', 'highly_sensitive')",
            name=op.f("ck_ai_usage_records_valid_classification"),
        ),
        sa.CheckConstraint(
            "policy_decision IN ('allowed', 'denied')",
            name=op.f("ck_ai_usage_records_valid_policy_decision"),
        ),
        sa.CheckConstraint(
            "outcome IN ('reserved', 'succeeded', 'denied', 'budget_exceeded', "
            "'timeout', 'provider_error', 'invalid_output', "
            "'stale_reconciled_unknown', 'released')",
            name=op.f("ck_ai_usage_records_valid_outcome"),
        ),
        sa.CheckConstraint(
            "reserved_input_tokens >= 0",
            name=op.f("ck_ai_usage_records_non_negative_res_in_tokens"),
        ),
        sa.CheckConstraint(
            "reserved_output_tokens >= 0",
            name=op.f("ck_ai_usage_records_non_negative_res_out_tokens"),
        ),
        sa.CheckConstraint(
            "reserved_cost_usd_micro >= 0",
            name=op.f("ck_ai_usage_records_non_negative_res_cost"),
        ),
        sa.CheckConstraint(
            "actual_input_tokens IS NULL OR actual_input_tokens >= 0",
            name=op.f("ck_ai_usage_records_non_negative_act_in_tokens"),
        ),
        sa.CheckConstraint(
            "actual_output_tokens IS NULL OR actual_output_tokens >= 0",
            name=op.f("ck_ai_usage_records_non_negative_act_out_tokens"),
        ),
        sa.CheckConstraint(
            "actual_cost_usd_micro IS NULL OR actual_cost_usd_micro >= 0",
            name=op.f("ck_ai_usage_records_non_negative_act_cost"),
        ),
        sa.CheckConstraint(
            "overrun_usd_micro >= 0",
            name=op.f("ck_ai_usage_records_non_negative_overrun"),
        ),
        sa.CheckConstraint(
            "duration_ms >= 0", name=op.f("ck_ai_usage_records_non_negative_duration")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_ai_usage_records_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_ai_usage_records_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_ai_usage_records_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_ai_usage_records_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["budget_workspace_id"],
            ["budgets.id"],
            name=op.f("fk_ai_usage_records_budget_workspace_id_budgets"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["budget_project_id"],
            ["budgets.id"],
            name=op.f("fk_ai_usage_records_budget_project_id_budgets"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_usage_records")),
        sa.UniqueConstraint("workspace_id", "idempotency_key", name="uq_ai_usage_records_ws_idem"),
        sa.UniqueConstraint("workspace_id", "request_id", name="uq_ai_usage_records_ws_req"),
    )
    op.create_index(
        op.f("ix_ai_usage_records_workspace_id"),
        "ai_usage_records",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_usage_records_project_id"),
        "ai_usage_records",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_usage_records_workflow_id"),
        "ai_usage_records",
        ["workflow_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_usage_records_actor_user_id"),
        "ai_usage_records",
        ["actor_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_ai_usage_records_ws_period",
        "ai_usage_records",
        ["workspace_id", "period_key", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_ai_usage_records_ws_proj",
        "ai_usage_records",
        ["workspace_id", "project_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_ai_usage_records_ws_wf",
        "ai_usage_records",
        ["workspace_id", "workflow_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_ai_usage_records_unreleased_slots",
        "ai_usage_records",
        ["workspace_id", "slot_released", "lease_expires_at"],
        unique=False,
    )

    op.create_table(
        "conversations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("workflow_id", sa.String(length=36), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'closed')",
            name=op.f("ck_conversations_valid_status"),
        ),
        sa.CheckConstraint("row_version >= 1", name=op.f("ck_conversations_positive_row_version")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_conversations_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_conversations_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"],
            ["workflows.id"],
            name=op.f("fk_conversations_workflow_id_workflows"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_conversations_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_conversations")),
    )
    op.create_index(
        op.f("ix_conversations_workspace_id"), "conversations", ["workspace_id"], unique=False
    )
    op.create_index(
        op.f("ix_conversations_project_id"), "conversations", ["project_id"], unique=False
    )
    op.create_index(
        op.f("ix_conversations_workflow_id"), "conversations", ["workflow_id"], unique=False
    )
    op.create_index(
        op.f("ix_conversations_created_by_user_id"),
        "conversations",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_conversations_ws_proj_created",
        "conversations",
        ["workspace_id", "project_id", "created_at", "id"],
        unique=False,
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("ai_usage_record_id", sa.String(length=36), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("contains_pii_flag", sa.Boolean(), nullable=False),
        sa.Column("trust_level", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'system')",
            name=op.f("ck_messages_valid_role"),
        ),
        sa.CheckConstraint(
            "sequence_number >= 1",
            name=op.f("ck_messages_positive_sequence_number"),
        ),
        sa.CheckConstraint(
            "classification IN ('public', 'internal', 'confidential', 'highly_sensitive')",
            name=op.f("ck_messages_valid_classification"),
        ),
        sa.CheckConstraint(
            "trust_level IN ('untrusted', 'system_notice')",
            name=op.f("ck_messages_valid_trust_level"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_messages_conversation_id_conversations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_messages_workspace_id_workspaces"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_messages_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_messages_actor_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["ai_usage_record_id"],
            ["ai_usage_records.id"],
            name=op.f("fk_messages_ai_usage_record_id_ai_usage_records"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_messages")),
        sa.UniqueConstraint("conversation_id", "sequence_number", name="uq_messages_conv_seq"),
    )
    op.create_index(
        op.f("ix_messages_conversation_id"), "messages", ["conversation_id"], unique=False
    )
    op.create_index(op.f("ix_messages_workspace_id"), "messages", ["workspace_id"], unique=False)
    op.create_index(op.f("ix_messages_project_id"), "messages", ["project_id"], unique=False)
    op.create_index(
        op.f("ix_messages_ai_usage_record_id"),
        "messages",
        ["ai_usage_record_id"],
        unique=False,
    )
    op.create_index(
        "ix_messages_ws_proj_conv",
        "messages",
        ["workspace_id", "project_id", "conversation_id", "sequence_number"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table_name, count_sql in (
        ("messages", "SELECT COUNT(*) FROM messages"),
        ("conversations", "SELECT COUNT(*) FROM conversations"),
        ("ai_usage_records", "SELECT COUNT(*) FROM ai_usage_records"),
        ("budgets", "SELECT COUNT(*) FROM budgets"),
    ):
        count = int(bind.execute(sa.text(count_sql)).scalar_one())
        if count > 0:
            raise RuntimeError(
                f"Refusing downgrade from 0009: {table_name} contains {count} historical row(s)."
            )

    op.drop_index("ix_messages_ws_proj_conv", table_name="messages")
    op.drop_index(op.f("ix_messages_ai_usage_record_id"), table_name="messages")
    op.drop_index(op.f("ix_messages_project_id"), table_name="messages")
    op.drop_index(op.f("ix_messages_workspace_id"), table_name="messages")
    op.drop_index(op.f("ix_messages_conversation_id"), table_name="messages")
    op.drop_table("messages")

    op.drop_index("ix_conversations_ws_proj_created", table_name="conversations")
    op.drop_index(op.f("ix_conversations_created_by_user_id"), table_name="conversations")
    op.drop_index(op.f("ix_conversations_workflow_id"), table_name="conversations")
    op.drop_index(op.f("ix_conversations_project_id"), table_name="conversations")
    op.drop_index(op.f("ix_conversations_workspace_id"), table_name="conversations")
    op.drop_table("conversations")

    op.drop_index("ix_ai_usage_records_unreleased_slots", table_name="ai_usage_records")
    op.drop_index("ix_ai_usage_records_ws_wf", table_name="ai_usage_records")
    op.drop_index("ix_ai_usage_records_ws_proj", table_name="ai_usage_records")
    op.drop_index("ix_ai_usage_records_ws_period", table_name="ai_usage_records")
    op.drop_index(op.f("ix_ai_usage_records_actor_user_id"), table_name="ai_usage_records")
    op.drop_index(op.f("ix_ai_usage_records_workflow_id"), table_name="ai_usage_records")
    op.drop_index(op.f("ix_ai_usage_records_project_id"), table_name="ai_usage_records")
    op.drop_index(op.f("ix_ai_usage_records_workspace_id"), table_name="ai_usage_records")
    op.drop_table("ai_usage_records")

    op.drop_index("uq_budgets_project_lifetime", table_name="budgets")
    op.drop_index("uq_budgets_ws_monthly_period", table_name="budgets")
    op.drop_index("ix_budgets_ws_proj", table_name="budgets")
    op.drop_index(op.f("ix_budgets_project_id"), table_name="budgets")
    op.drop_index(op.f("ix_budgets_workspace_id"), table_name="budgets")
    op.drop_table("budgets")
