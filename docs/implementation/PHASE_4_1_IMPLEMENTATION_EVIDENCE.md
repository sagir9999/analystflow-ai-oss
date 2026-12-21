# AnalystFlow AI — Phase 4.1 Implementation Evidence

> **Status:** **Non-baseline Phase 4.1 implementation evidence (uncommitted working-tree checkpoint awaiting review)**
> **Baseline Preservation Notice:** This document records Phase 4.1 environment, analytical contract/registry foundation, numerical serialization policy, and smoke test evidence only. All `21` committed Phase 1/2 baseline documents under `docs/product/`, `docs/architecture/`, `docs/development/`, and `docs/decisions/` remain byte-identical.
> **Approved Predecessor Checkpoint:** *private-archive Phase 3 approval checkpoint* (`docs: approve local application foundation and record implementation evidence`, parent *private-archive commit (test: verify integrated application foundation)*).

---

## 1. Authorized Analytical Dependencies (`backend/pyproject.toml` & `backend/uv.lock`)

All packages resolved from PyPI (`https://pypi.org/simple`) on Python `3.13.5` (`win_amd64` + pure-Python wheels locally; `manylinux` x86_64 wheels verified in PyPI metadata for Linux CI parity) with zero prereleases and zero source compilation:

| Package | Category | Locked Version | License | PyPI Vulns / Audit | Role in Phase 4.1+ |
|---|---|---:|---|---|---|
| `duckdb` | Direct runtime | `2.0.1` | MIT | `0` known | Bounded in-process analytical SQL queries (`threads=1`, external access disabled in smoke config) |
| `pandas` | Direct runtime | `3.1.2` | BSD-3-Clause | `0` known | Tabular dataframe manipulation and missingness representation (`NaN`/`None` semantics) |
| `numpy` | Direct runtime | `2.5.5` | BSD-3-Clause / 0BSD / MIT / Zlib / CC0-1.0 | `0` known | Typed numerical arrays and scalar unboxing verification |
| `openpyxl` | Direct runtime | `3.1.5` | MIT | `0` known | Bounded XLSX inspection (`read_only=True`, `data_only=True`, no formula/macro execution) |
| `defusedxml` | Direct runtime | `0.7.1` | PSFL | `0` known | Promoted to direct dependency; verifies `openpyxl.xml.DEFUSEDXML == True` XML-bomb protection |
| `et-xmlfile` | Transitive (`openpyxl`) | `2.0.0` | MIT | `0` known | XML streaming write helper required by `openpyxl` |
| `python-dateutil` | Transitive (`pandas`) | `4.0.0` | BSD-3-Clause | `0` known | Date parsing helper required by `pandas` |
| `tzdata` | Transitive (`pandas`) | `2026.6` | Apache-2.0 | `0` known | IANA timezone database required by `pandas` on Windows |

- Deferred analytical/ML/visualization/AI packages (`scipy`, `pyarrow`, `scikit-learn`, `statsmodels`, `plotly`, `matplotlib`, `seaborn`, `polars`, `xgboost`, `tensorflow`, `pytorch`, `langgraph`, `langchain`, `openai`) remain **not installed**.
- Frontend dependencies (`frontend/package.json`, `frontend/package-lock.json`) and source files remain **unchanged**.

---

## 2. Analytical Package Architecture (`backend/src/analystflow/analytical/`)

Implemented modules follow `ANALYTICAL_ENGINE.md`, `HUMAN_GOVERNANCE.md`, and `REPOSITORY_STRUCTURE.md` without introducing speculative empty directories, database migrations, dataset uploads, or execution API endpoints:

1. **`contracts.py`:** Defines `ToolCategory` (`11` namespaces), `ToolLifecycle` (`planned -> implemented -> validated -> enabled`), `ReleaseScope` (`Core MVP`, `Conditional V1`, `Later`), `RiskTier` (`R0`–`R4`), `ApprovalGate` (`G1`–`G4`), `EligibilityStatus` (`eligible`, `requires_review`, `ineligible`), `ExecutionStatus`, `ValidationLevel` (6 levels), `ValidationSeverity`, `ToolDescriptor`, `ResourceBudget.from_settings(Settings)` (1 job, 1024 MiB, 120s / 300s, 2 retries), `ExecutionContextBinding`, `ExecutionRequest`, `ValidationSummary`, and `ExecutionResult` strictly separating execution completion (`execution_status`), non-waivable analytical validity (`analytical_valid`), and human governance (`governance_status`).
2. **`numerical.py`:** Implements `sanitize_json_value`, `dumps_json_strict`, `sanitize_exact_count`, `normalize_float`, `normalize_decimal`, `format_utc_timestamp`, and `NumericalTolerancePolicy`. Missing/undefined values remain `None` (`null`), `-0.0` normalizes to `0.0`, `NaN`/`±Infinity` raise `NonFiniteNumberError`, exact integer counts reject booleans/floats, fixed-precision `Decimal` strings preserve exact numeric text, NumPy scalars convert cleanly to native Python primitives, and naive datetimes are rejected in favor of canonical `YYYY-MM-DDTHH:MM:SS.ffffffZ`. Full RFC 8785 `canonical_proposal_v1` canonicalization remains reserved for Phase 5 governance.
3. **`catalog.py`:** Declaratively encodes all `87` unique `namespace:tool_name` entries reconciled directly against `ANALYTICAL_ENGINE.md` (`55` Core MVP, `32` Conditional V1, including `business:contribution`, `business:variance_analysis`, and `business:pareto_analysis` under `Conditional V1`), initialized strictly as `ToolLifecycle.PLANNED`.
4. **`registry.py`:** Implements deterministic `AnalyticalToolRegistry` and `build_default_analytical_registry()` without dynamic imports, `eval`, or `exec`. Enforces duplicate `(tool_id, version)` rejection, unknown/unsupported version errors, strictly ordered step-by-step lifecycle transitions, `ENABLED`-only AI proposal (`list_ai_proposable_tools() == ()` in Phase 4.1), release-scope blocking, and **zero enabled production tools**.

---

## 3. Verification Scope & Explicit Boundaries

- **Smoke Tests (`backend/tests/test_analytical_smoke.py`):** Verified DuckDB 2.0.1 in-memory parameterized aggregation with `threads=1`, `memory_limit='256MB'`, `enable_external_access=false`, `autoinstall_known_extensions=false`, and `autoload_known_extensions=false`; Pandas 3.1.2 / NumPy 2.5.5 DataFrame missingness and scalar unboxing; and OpenPyXL 3.1.5 + `defusedxml` 0.7.1 temp `.xlsx` read/write (`DEFUSEDXML=True`, `EntitiesForbidden` XML-bomb block).
- **Explicit Non-Claims:** Phase 4.1 establishes environment, contracts, registry controls, and numerical boundaries only. `BENCH-001`–`BENCH-007`, dataset uploads (`FR-DAT-*`), preprocessing (`FR-PRE-*`), statistical/KPI tools (`FR-ANA-*`), OS worker cgroups/Job Objects (`SEC-OS-01`), hosted CI, and PostgreSQL compatibility remain unimplemented and open obligations.
