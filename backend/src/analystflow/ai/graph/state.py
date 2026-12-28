"""Minimal JSON-safe LangGraph state schema and approved lifecycle transition table.

Aligned strictly with `docs/architecture/AI_ORCHESTRATION.md` and
`docs/architecture/HUMAN_GOVERNANCE.md`. Checkpoints NEVER contain raw dataset values,
prompts, conversation contents, credentials, or arbitrary Python objects.
"""

from __future__ import annotations

from typing import Any, TypedDict

GRAPH_SCHEMA_VERSION = "1.0"

ALLOWED_STATE_KEYS: frozenset[str] = frozenset(
    {
        "graph_schema_version",
        "workflow_id",
        "workspace_id",
        "project_id",
        "lineage_id",
        "thread_id",
        "stage",
        "status",
        "dataset_version_id",
        "plan_version_id",
        "transformation_proposal_id",
        "pending_approval_request_id",
        "last_approval_decision_id",
        "expected_canonical_hash",
        "active_job_id",
        "retry_count",
        "max_retries",
        "last_error_code",
        "pause_reason",
        "cancel_requested",
        "decision_outcome",
        "gate_target_type",
        "next_action",
    }
)


class WorkflowGraphState(TypedDict, total=False):
    """Strictly JSON-safe continuation cursor persisted in isolated SQLite checkpoints."""

    graph_schema_version: str
    workflow_id: str
    workspace_id: str
    project_id: str
    lineage_id: str
    thread_id: str
    stage: str
    status: str
    dataset_version_id: str | None
    plan_version_id: str | None
    transformation_proposal_id: str | None
    pending_approval_request_id: str | None
    last_approval_decision_id: str | None
    expected_canonical_hash: str | None
    active_job_id: str | None
    retry_count: int
    max_retries: int
    last_error_code: str | None
    pause_reason: str | None
    cancel_requested: bool
    decision_outcome: str | None
    gate_target_type: str | None
    next_action: str | None


# Exact approved transition table from docs/architecture/HUMAN_GOVERNANCE.md:59-83.
LEGAL_WORKFLOW_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"queued", "cancelling", "cancelled"}),
    "queued": frozenset({"running", "paused", "cancelling", "cancelled"}),
    "running": frozenset(
        {
            "awaiting_clarification",
            "awaiting_approval",
            "validation_failed",
            "paused",
            "failed",
            "completed",
            "published",
            "cancelling",
            "cancelled",
        }
    ),
    "awaiting_clarification": frozenset({"queued", "cancelling", "cancelled"}),
    "awaiting_approval": frozenset(
        {
            "awaiting_approval",
            "queued",
            "revision_required",
            "rejected",
            "cancelling",
            "cancelled",
        }
    ),
    "revision_required": frozenset({"queued", "cancelling", "cancelled"}),
    "rejected": frozenset({"revision_required", "cancelling", "cancelled"}),
    "validation_failed": frozenset({"revision_required", "cancelling", "cancelled"}),
    "paused": frozenset({"queued", "cancelling", "cancelled"}),
    "failed": frozenset({"queued", "cancelling", "cancelled"}),
    "cancelling": frozenset({"cancelled"}),
    "cancelled": frozenset(),
    "completed": frozenset({"awaiting_approval"}),
    "published": frozenset(),
}

TERMINAL_WORKFLOW_STATUSES: frozenset[str] = frozenset({"cancelled", "published"})


def is_legal_transition(from_status: str, to_status: str) -> bool:
    """Return True iff `(from_status -> to_status)` is permitted by HUMAN_GOVERNANCE.md."""
    return to_status in LEGAL_WORKFLOW_TRANSITIONS.get(from_status, frozenset())


def assert_json_safe_state(state: dict[str, Any]) -> None:
    """Fail closed if unexpected keys or non-primitive objects attempt to enter checkpoints."""
    unexpected = set(state.keys()) - ALLOWED_STATE_KEYS
    if unexpected:
        raise ValueError(f"Disallowed key(s) in LangGraph checkpoint state: {sorted(unexpected)}")
    for key, value in state.items():
        if value is not None and not isinstance(value, (str, int, bool)):
            raise ValueError(
                f"Non-primitive value for checkpoint key '{key}': {type(value).__name__}"
            )
