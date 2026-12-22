"""Internal Phase 4.10 Core MVP registered analytical & statistical engine.

Scope strictly follows ANALYTICAL_ENGINE.md:
- 24 Core MVP analytical tools (`12 descriptive:*`, `6 eda:*`, `2 correlation:*`, `4 business:*`).
- Zero Conditional V1 / Later tools enabled (`statistics:*`, `regression:*`, `ml:*`,
  Conditional V1 `business:*`, and scaling tools remain PLANNED and disabled).
- Zero new third-party dependencies (uses existing locked DuckDB, Pandas, NumPy).
- Internal execution only; public APIs, AI-agent access, and G1/G3 workflows remain deferred.
"""

from analystflow.analytical.engine.runner import (
    CORE_MVP_ANALYTICAL_TOOL_IDS,
    DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS,
    build_internal_analytical_registry,
    execute_internal_analytical_tool,
    is_core_mvp_analytical_tool,
)

__all__ = [
    "CORE_MVP_ANALYTICAL_TOOL_IDS",
    "DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS",
    "build_internal_analytical_registry",
    "execute_internal_analytical_tool",
    "is_core_mvp_analytical_tool",
]
