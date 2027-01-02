"""Internal registered analytical & statistical engine.

Scope:
- 24 Core MVP analytical tools (`12 descriptive:*`, `6 eda:*`, `2 correlation:*`, `4 business:*`)
  enabled for manual governed plans and AI-assisted draft planning (G1 approval required).
- 8 Phase 6.2 Conditional V1 `business:*` tools enabled strictly for manual governed plans.
- 10 Phase 6.3 Conditional V1 `statistics:*` tools enabled strictly for manual governed plans.
- 3 Phase 6.4 Conditional V1 regression/evaluation tools enabled strictly for manual governed plans.
- 6 Phase 6.5a Conditional V1 scaling/classification tools enabled for manual governed plans.
- 5 Phase 6.5b Conditional V1 clustering/forecasting tools enabled for manual governed plans.
- 0 remaining Conditional V1 tools disabled (56/56 manually enabled).
- Default AI/public analytical registry remains untouched and frozen at 0 enabled tools.
"""

from analystflow.analytical.engine.runner import (
    AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    CORE_MVP_ANALYTICAL_TOOL_IDS,
    DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    MANUAL_ENABLED_ANALYTICAL_TOOL_IDS,
    PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS,
    PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS,
    PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS,
    PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS,
    PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS,
    build_internal_analytical_registry,
    execute_internal_analytical_tool,
    is_core_mvp_analytical_tool,
    is_manual_analytical_tool,
)

__all__ = [
    "AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS",
    "CORE_MVP_ANALYTICAL_TOOL_IDS",
    "DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS",
    "MANUAL_ENABLED_ANALYTICAL_TOOL_IDS",
    "PHASE_6_2_BUSINESS_ANALYTICAL_TOOL_IDS",
    "PHASE_6_3_STATISTICS_ANALYTICAL_TOOL_IDS",
    "PHASE_6_4_REGRESSION_ANALYTICAL_TOOL_IDS",
    "PHASE_6_5A_ML_ANALYTICAL_TOOL_IDS",
    "PHASE_6_5B_ML_ANALYTICAL_TOOL_IDS",
    "build_internal_analytical_registry",
    "execute_internal_analytical_tool",
    "is_core_mvp_analytical_tool",
    "is_manual_analytical_tool",
]
