"""Deterministic LangGraph state machine foundation (`Phase 5.3`).

All authorization, approval verification, job lookup/dispatch, budget checks, and cancellation
decisions read authoritative state from the primary application database via caller-supplied
callbacks. Checkpoints are strictly continuation cursors — NEVER authorization records.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from analystflow.ai.graph.state import (
    GRAPH_SCHEMA_VERSION,
    WorkflowGraphState,
    assert_json_safe_state,
)


@dataclass(frozen=True, slots=True)
class GraphCallbacks:
    """Authoritative DB-backed node hooks injected by `WorkflowOrchestrationService`."""

    validate_context: Callable[[WorkflowGraphState], dict[str, Any]]
    verify_decision: Callable[[WorkflowGraphState, Any], dict[str, Any]]
    observe_or_dispatch: Callable[[WorkflowGraphState], dict[str, Any]]
    record_pause: Callable[[WorkflowGraphState], dict[str, Any]]
    record_failure: Callable[[WorkflowGraphState], dict[str, Any]]
    record_cancel: Callable[[WorkflowGraphState], dict[str, Any]]
    record_finalize: Callable[[WorkflowGraphState], dict[str, Any]]


def build_workflow_graph(
    *,
    checkpointer: BaseCheckpointSaver[Any],
    callbacks: GraphCallbacks,
) -> Any:
    """Compile the deterministic governed LangGraph workflow state machine."""

    def initialize_workflow(state: WorkflowGraphState) -> dict[str, Any]:
        assert_json_safe_state(dict(state))
        if state.get("graph_schema_version") != GRAPH_SCHEMA_VERSION:
            return {
                "last_error_code": "GRAPH_SCHEMA_MISMATCH",
                "status": "paused",
                "pause_reason": "graph_schema_mismatch",
                "next_action": "pause",
            }
        if state.get("cancel_requested"):
            return {"next_action": "cancel"}
        return {"next_action": "validate"}

    def validate_project_context(state: WorkflowGraphState) -> dict[str, Any]:
        assert_json_safe_state(dict(state))
        updates = callbacks.validate_context(state)
        assert_json_safe_state(updates)
        return updates

    def await_gate_interrupt(state: WorkflowGraphState) -> dict[str, Any]:
        # Real LangGraph interrupt boundary: releases worker cleanly, NEVER auto-approves.
        payload = {
            "workflow_id": state.get("workflow_id"),
            "approval_request_id": state.get("pending_approval_request_id"),
            "gate_target_type": state.get("gate_target_type"),
            "expected_canonical_hash": state.get("expected_canonical_hash"),
        }
        human_resume = interrupt(payload)
        updates = callbacks.verify_decision(state, human_resume)
        assert_json_safe_state(updates)
        return updates

    def dispatch_registered_job(state: WorkflowGraphState) -> dict[str, Any]:
        assert_json_safe_state(dict(state))
        updates = callbacks.observe_or_dispatch(state)
        assert_json_safe_state(updates)
        return updates

    def pause_for_budget(state: WorkflowGraphState) -> dict[str, Any]:
        updates = callbacks.record_pause(state)
        assert_json_safe_state(updates)
        return updates

    def handle_recoverable_failure(state: WorkflowGraphState) -> dict[str, Any]:
        updates = callbacks.record_failure(state)
        assert_json_safe_state(updates)
        return updates

    def handle_cancellation(state: WorkflowGraphState) -> dict[str, Any]:
        updates = callbacks.record_cancel(state)
        assert_json_safe_state(updates)
        return updates

    def finalize_workflow(state: WorkflowGraphState) -> dict[str, Any]:
        updates = callbacks.record_finalize(state)
        assert_json_safe_state(updates)
        return updates

    def _route_after_init(state: WorkflowGraphState) -> str:
        action = state.get("next_action")
        if action == "cancel":
            return "handle_cancellation"
        if action == "pause":
            return "pause_for_budget"
        return "validate_project_context"

    def _route_after_validate(state: WorkflowGraphState) -> str:
        action = state.get("next_action")
        if action == "cancel":
            return "handle_cancellation"
        if action == "pause":
            return "pause_for_budget"
        if action == "interrupt":
            return "await_gate_interrupt"
        if action == "dispatch":
            return "dispatch_registered_job"
        if action == "fail":
            return "handle_recoverable_failure"
        return "finalize_workflow"

    def _route_after_interrupt(state: WorkflowGraphState) -> str:
        action = state.get("next_action")
        if action == "cancel":
            return "handle_cancellation"
        if action == "pause":
            return "pause_for_budget"
        if action == "dispatch":
            return "dispatch_registered_job"
        if action == "fail":
            return "handle_recoverable_failure"
        return "finalize_workflow"

    def _route_after_dispatch(state: WorkflowGraphState) -> str:
        action = state.get("next_action")
        if action == "cancel":
            return "handle_cancellation"
        if action == "pause":
            return "pause_for_budget"
        if action == "fail":
            return "handle_recoverable_failure"
        return "finalize_workflow"

    graph = StateGraph(WorkflowGraphState)
    graph.add_node("initialize_workflow", initialize_workflow)
    graph.add_node("validate_project_context", validate_project_context)
    graph.add_node("await_gate_interrupt", await_gate_interrupt)
    graph.add_node("dispatch_registered_job", dispatch_registered_job)
    graph.add_node("pause_for_budget", pause_for_budget)
    graph.add_node("handle_recoverable_failure", handle_recoverable_failure)
    graph.add_node("handle_cancellation", handle_cancellation)
    graph.add_node("finalize_workflow", finalize_workflow)

    graph.add_edge(START, "initialize_workflow")
    graph.add_conditional_edges(
        "initialize_workflow",
        _route_after_init,
        {
            "handle_cancellation": "handle_cancellation",
            "pause_for_budget": "pause_for_budget",
            "validate_project_context": "validate_project_context",
        },
    )
    graph.add_conditional_edges(
        "validate_project_context",
        _route_after_validate,
        {
            "handle_cancellation": "handle_cancellation",
            "pause_for_budget": "pause_for_budget",
            "await_gate_interrupt": "await_gate_interrupt",
            "dispatch_registered_job": "dispatch_registered_job",
            "handle_recoverable_failure": "handle_recoverable_failure",
            "finalize_workflow": "finalize_workflow",
        },
    )
    graph.add_conditional_edges(
        "await_gate_interrupt",
        _route_after_interrupt,
        {
            "handle_cancellation": "handle_cancellation",
            "pause_for_budget": "pause_for_budget",
            "dispatch_registered_job": "dispatch_registered_job",
            "handle_recoverable_failure": "handle_recoverable_failure",
            "finalize_workflow": "finalize_workflow",
        },
    )
    graph.add_conditional_edges(
        "dispatch_registered_job",
        _route_after_dispatch,
        {
            "handle_cancellation": "handle_cancellation",
            "pause_for_budget": "pause_for_budget",
            "handle_recoverable_failure": "handle_recoverable_failure",
            "finalize_workflow": "finalize_workflow",
        },
    )
    graph.add_edge("pause_for_budget", END)
    graph.add_edge("handle_recoverable_failure", END)
    graph.add_edge("handle_cancellation", END)
    graph.add_edge("finalize_workflow", END)

    return graph.compile(checkpointer=checkpointer)
