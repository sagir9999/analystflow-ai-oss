"""Dedicated authorized AI planning tool registry (`Phase 5.4`).

Security & governance invariants:
- `build_default_analytical_registry()` remains FROZEN at `0` enabled tools.
- Only the `24` implemented, `BENCH-001`-verified Core MVP analytical tools are promoted to
  `ENABLED` in this planning-only registry via explicit Product Owner authorization reference.
- Every promoted tool binds a fail-closed sentinel handler that ALWAYS raises
  `ToolExecutionBlockedError`; this registry can NEVER execute any analytical tool directly.
- All `32` `Conditional V1` tools and all `preprocessing:*` tools remain strictly excluded.
"""

from __future__ import annotations

from analystflow.analytical.catalog import PLANNED_ANALYTICAL_CATALOG
from analystflow.analytical.contracts import (
    ExecutionRequest,
    ExecutionResult,
    ReleaseScope,
    ToolLifecycle,
)
from analystflow.analytical.engine.runner import (
    AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    CORE_MVP_ANALYTICAL_TOOL_IDS,
)
from analystflow.analytical.registry import AnalyticalToolRegistry, ToolExecutionBlockedError

AI_PLANNING_VALIDATION_REF = "phase-4.10-bench-001"
AI_PLANNING_AUTHORIZATION_REF = "po-auth-phase-5.4-draft-planning-only"


def _planning_only_blocked_handler(request: ExecutionRequest) -> ExecutionResult:
    """Fail-closed sentinel: AI planning registry may propose drafts only, never execute."""
    raise ToolExecutionBlockedError(
        f"Tool '{request.tool_id}@{request.version}' cannot execute through the AI planning "
        "registry; explicit human Gate G1 approval and analytical worker execution are required."
    )


def build_ai_planning_registry() -> AnalyticalToolRegistry:
    """Build a frozen, draft-planning-only registry enabling strictly 24 Core MVP tools."""
    registry = AnalyticalToolRegistry()
    for desc in PLANNED_ANALYTICAL_CATALOG:
        registry.register(desc)
        if (
            desc.tool_id in CORE_MVP_ANALYTICAL_TOOL_IDS
            and desc.tool_id not in AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS
            and desc.release_scope == ReleaseScope.CORE_MVP
        ):
            registry.promote_lifecycle(
                desc.tool_id,
                desc.version,
                ToolLifecycle.IMPLEMENTED,
                handler=_planning_only_blocked_handler,
            )
            registry.promote_lifecycle(
                desc.tool_id,
                desc.version,
                ToolLifecycle.VALIDATED,
                validation_evidence_ref=AI_PLANNING_VALIDATION_REF,
            )
            registry.promote_lifecycle(
                desc.tool_id,
                desc.version,
                ToolLifecycle.ENABLED,
                authorization_ref=AI_PLANNING_AUTHORIZATION_REF,
            )
    registry.freeze()
    return registry
