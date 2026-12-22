# Phase 4.10 Implementation Evidence — Registered Analytical & Statistical Engine

> **Status:** Approved and finalized for checkpoint commit (`2026-12-22`, awaiting manual hosted GitHub Actions CI verification).

## 1. Authorization, Base Commit, and Hosted CI Closure

- **Active repository:** `analystflow-ai-oss` (`main`)
- **Base commit (`HEAD == origin/main`):** `105344079421c818bfcde7673c5b9d0976b3a957` (Phase 4.9)
- **Prior hosted CI closure (Product Owner-reported):**
  - Workflow: `AnalystFlow AI CI #6` (`2026-12-22`)
  - Commit: `105344079421c818bfcde7673c5b9d0976b3a957`
  - Branch: `main`
  - Overall result: **Success** (`4/4` jobs passed, duration `3m 22s`)
  - *Note:* Recorded strictly as Product Owner-reported overall status; raw per-test Linux stdout logs were not directly inspected from this local environment.

## 2. Scope Reconciliation Against Approved Baselines

Verified directly against `docs/architecture/ANALYTICAL_ENGINE.md` (87 unique planned tools: `55` Core MVP, `32` Conditional V1) and `backend/pyproject.toml` (locked: `duckdb>=2.0,<3`, `numpy>=2.0,<3`, `pandas>=3.1,<4`; zero `scipy`/`statsmodels`/`scikit-learn` authorized):

- **Implemented in Phase 4.10 (all `24` Core MVP analytical/statistical/EDA/business tools — zero new dependencies):**
  - `descriptive:*` (`12`): `summary`, `mean`, `median`, `mode`, `variance`, `stddev`, `range`, `quantiles`, `frequency`, `skewness`, `kurtosis`, `grouped_summary`
  - `eda:*` (`6`): `univariate`, `bivariate`, `cross_tabulation`, `grouped_comparison`, `correlation_matrix`, `distribution_comparison`
  - `correlation:*` (`2`): `pearson`, `spearman`
  - `business:*` Core MVP (`4`): `grouped_kpis`, `growth_rate`, `trend_analysis`, `profitability`
- **Kept `PLANNED` and DISABLED (all `32` `Conditional V1` tools — zero scope expansion):**
  - All **`10` `statistics:*` hypothesis-testing tools** (`ttest_one_sample`, `ttest_independent`, `ttest_paired`, `ttest_welch`, `anova_one_way`, `chi_square`, `fisher_exact`, `mann_whitney`, `wilcoxon`, `kruskal_wallis`) are classified **`Conditional V1`** in `ANALYTICAL_ENGINE.md` lines 62–71 and **must remain disabled**.
  - Both **`2` `regression:*` tools** (`linear_simple`, `linear_multiple`) are classified **`Conditional V1`** in `ANALYTICAL_ENGINE.md` lines 72–73 and **must remain disabled**.
  - All **`10` `ml:*` tools**, **`8` Conditional V1 `business:*` tools** (`contribution`, `horizontal_analysis`, `common_size`, `liquidity_ratios`, `solvency_ratios`, `efficiency_ratios`, `variance_analysis`, `pareto_analysis`), and **`2` `preprocessing:*` scaling tools** (`standard_scale`, `minmax_scale`) remain `PLANNED` and fail closed (`TOOL_NOT_AVAILABLE`).

## 3. Requirement Traceability

| Requirement IDs | Scope Implemented | Verification Evidence |
| --- | --- | --- |
| `FR-ANA-001` | 12 Core MVP `descriptive:*` tools with explicit `ddof`, interpolation, multimodal tie warning, adjusted Fisher-Pearson skewness `G1` & excess kurtosis `G2` | `test_analytical_engine_phase410.py` (`6/6`), `BENCH-001` exact `1e-12` parity |
| `FR-ANA-002` | 6 Core MVP `eda:*` tools (univariate numeric/categorical, bivariate, cross-tabulation, grouped comparison, correlation matrix, distribution comparison) | `test_analytical_engine_phase410.py` |
| `FR-ANA-003`, `FR-BI-006`, `ANA-008` | `correlation:pearson` & `correlation:spearman` (average tie ranks, constant → `null`, `[-1, 1]` clamp, non-dismissible `CORRELATION_NOT_CAUSATION` warning) | `test_analytical_engine_phase410.py` |
| `FR-ANA-011` | 4 Core MVP `business:*` tools (`grouped_kpis`, `growth_rate`, `trend_analysis`, `profitability`; zero denominators → `null` + explanation) | `test_analytical_engine_phase410.py` |
| `ANA-013`, `FR-VAL-001`–`009` | Undefined metrics return `None` + `UndefinedMetricExplanation`; missing/non-finite excluded without substituting zero; strict `ValidationSummary` | `test_analytical_engine_phase410.py` |
| `FR-WFL-004`, `NFR-SEC-013` | Default AI/public registry stays frozen with `0` enabled tools; all `32` Conditional V1 & unregistered tools fail closed; `governance_status="pending_gate"` (never `"approved"`) | `test_analytical_engine_phase410.py` |

## 4. Numerical Conventions, Error Handling & Resource Controls

- **Variance & standard deviation:** Explicit `ddof` parameter (`0` population, `1` sample); `ddof=1` requires `n >= 2` (returns `None` + explanation otherwise).
- **Skewness & kurtosis:** Bias-corrected Fisher-Pearson `G1` (`n >= 3`) and excess Fisher kurtosis `G2` (`normal = 0.0`, `n >= 4`); zero-variance columns return `None` + explanation.
- **Correlation:** Pairwise finite mask (`NaN`/`Inf` excluded, never substituted with zero); constant variables return `None`; Spearman uses average tie ranks; `CORRELATION_NOT_CAUSATION` non-dismissible warning attached to `pearson`, `spearman`, `bivariate`, and `correlation_matrix`.
- **Business KPIs:** `growth_rate` = `(current - prior) / prior` (zero prior → `None`), `trend_analysis` = `(current / base) * 100` (zero base → `None`), `profitability` = `(revenue - cost) / revenue` (zero revenue → `None`, non-finite rows excluded).
- **Security & integrity:** Read-only DuckDB `:memory:` (`memory_limit='512MB'`, `threads=1`, `preserve_insertion_order=true`), SHA-256 verification before reading (`ArtifactIntegrityError`), `max_input_bytes` (`256 MiB`, `DATASET_TOO_LARGE`), `max_rows` (`100,000`), `max_columns` (`100`), cooperative `timeout_seconds` (`120.0 s`, `EXECUTION_TIMEOUT`), `max_output_bytes` (`4 MiB`, `OUTPUT_TOO_LARGE`), strict `extra="forbid"` Pydantic parameter validation (`INVALID_TOOL_PARAMETERS`), `dumps_json_strict(..., allow_nan=False)`, and zero cell-value logging (`capsys`).
- **Reproducibility:** Every `ExecutionResult` records `dataset_sha256`, `tool_id`, `tool_version`, `normalized_parameters`, `code_revision`, `uv_lock_sha256`, and microsecond UTC `executed_at_utc`.
- **Governance boundary:** Internal module only (`backend/src/analystflow/analytical/engine/`). **No** public analytical API endpoints, **no** migrations, **no** AI-agent access, and **no** frontend analytical dashboards added.

## 5. Benchmark Results (Disposable Temp Storage)

### `BENCH-001` Clean Numerical Parity (`benchmarks/reference_results/bench_001_reference.json`)
- Dataset: `bench_001_clean_numerical.csv` (`5` rows: `[10, 20, 30, 40, 50]`)
- Exact integer match: `count=5`
- Floating-point parity (`abs_tol=1e-12`): `sum=150.0`, `mean=30.0`, `median=30.0`, `min=10.0`, `max=50.0`, `range=40.0`, `population_variance=200.0`, `sample_variance=250.0`, `population_std_dev=14.142135623730951`, `sample_std_dev=15.811388300841896`, `pearson_r=1.0`, `spearman_rho=1.0` — **All passed (`abs_error <= 1e-12`)**.

### `100,000 × 100` Synthetic Parquet Benchmark (`79,243,394` bytes — `BENCH-009` subset)
- `descriptive:summary`: **`1.087 s`** (`n=100,000`)
- `correlation:pearson`: **`3.133 s`** (`n=100,000`)
- `descriptive:grouped_summary`: **`1.732 s`** (`4` groups)
- **Total elapsed:** **`5.952 s`** (vs `120 s` standard operation timeout)
- **Peak Python `tracemalloc`:** **`156.24 MiB`** (vs `1,024 MiB` worker budget)
- **Memory measurement limitation:** `tracemalloc` tracks **Python-heap allocations only** and does **not** measure total native process memory (OS RSS, DuckDB C++ allocator, or external native C/NumPy/Arrow buffers).

### Additional Approved Benchmark Mapping
- **`BENCH-003` (Sales KPIs):** Grouped aggregations (`descriptive:grouped_summary`, `eda:grouped_comparison`, `business:grouped_kpis`), period-over-period growth (`business:growth_rate`), base-period index trend (`business:trend_analysis`), and basic margin (`business:profitability`) verified with closed-form expected values.
- **`BENCH-002` / `BENCH-008` / `BENCH-010`:** Covered by earlier phases (`BENCH-002` profiling/outlier flags in Phases 4.5 & 4.8; `BENCH-008` upload/injection guards in Phases 4.4–4.9; `BENCH-010` durable jobs/approvals/idempotency in Phase 4.8).
- **`BENCH-004`–`007`:** `Conditional V1` scope (finance ratios, survey inference, regression, classification) — intentionally disabled.

### Final Technical Review Hardening Applied
- **`parameters.py`:** Added `math.isfinite(q)` check to `DescriptiveQuantilesParams` so `NaN`/`Inf` cannot bypass `[0.0, 1.0]` validation; removed unused dead fields (`ddof` on `DescriptiveSummaryParams`; `group_column`/`max_groups` on `BusinessProfitabilityParams`).
- **`computations.py`:** Capped `descriptive:mode` output to `100` sorted tied modes (`total_modes`, `modes_truncated`, non-dismissible `MODES_TRUNCATED` warning); added truncation flags and non-dismissible warnings to `eda:univariate` categorical (`TOP_VALUES_TRUNCATED`), `eda:distribution_comparison` (`GROUPS_TRUNCATED`), `business:growth_rate` (`PERIODS_TRUNCATED`), and `business:trend_analysis` (`PERIODS_TRUNCATED`); enforced numeric non-boolean rejection and `±inf` exclusion in `business:growth_rate` and `business:trend_analysis`; propagated exact dropped `missing_n` and `non_finite_n` counts from `_group_records` into validation checks.
- **`test_analytical_engine_phase410.py`:** Upgraded to `7` tests with independent closed-form numerical assertions for **all `24` Core MVP tools**, including exact adjusted Fisher-Pearson `G1 = sqrt(3)*(8/9)` and excess kurtosis `G2 = 26/9`, average-tie Spearman `rho = 4.5 / sqrt(22.5)`, cell-by-cell contingency counts, `include_null=False` frequency proportions, mixed non-finite exclusion in `business:profitability`, and high-cardinality truncation/bounds checks.

## 6. Validation Results (Exact Observed Outputs)

### Backend (Final Re-Run After Technical Review Fixes)
- `uv lock --check`: **Passed** (`Resolved 68 packages`)
- `uv pip check`: **Passed** (`Checked 68 packages`, all compatible)
- `ruff check . ..\scripts`: **All checks passed!**
- `ruff format --check . ..\scripts`: **`115 files already formatted`**
- `pyright`: **`0 errors, 0 warnings, 0 informations`**
- `pytest -m "not e2e" --cov=src/analystflow`: **`190 passed, 1 skipped, 1 warning`** (`368.43s`), **Total coverage: `90.27%`** (`computations.py` `90%`, `parameters.py` `96%`, `runner.py` `89%`)
- `pytest -m regression`: **`96 passed, 95 deselected, 1 warning`** (`203.50s`)
- `pip-audit --local`: **`No known vulnerabilities found`** (`analystflow-ai` local editable skipped)

### Frontend & Live E2E (Untouched `frontend/`)
- `npm run typecheck` (`tsc --noEmit`): **Passed**
- `npm run lint` (`eslint .`): **Passed**
- `npm run test` (`vitest run`, isolated sequential runs with zero concurrent backend load):
  - **Run 1:** **`12 passed (12)` files, `58 passed (58)` tests** (`22.61s`, `VITEST_RUN_1_EXIT=0`)
  - **Run 2:** **`12 passed (12)` files, `58 passed (58)` tests** (`14.23s`, `VITEST_RUN_2_EXIT=0`)
  - *(Note: prior concurrent run hit 1 transient `1000ms` `waitFor` timeout in `tests/integration-workflows.test.tsx:104`; zero assertions weakened and zero timeouts increased — both isolated runs passed cleanly)*
- `npm audit --audit-level=moderate`: **`found 0 vulnerabilities`**
- `npm run build` (`next build`, Next.js `16.5.1` Turbopack): **Passed** (`Compiled successfully in 25.2s`, `Finished TypeScript in 3.9s`, `9/9` static pages in `730ms`)
- `npm run test:e2e` (`node scripts/run-e2e.mjs`, `1` worker): **`12 passed (46.2s)`** (`E2E-APP-01/02`, `E2E-SEC-01/02`, `E2E-ACC-01/02`, `E2E-DAT-01/02/03`, `E2E-INT-01`, `E2E-PRE-01/02`)

### Repository, Security & Integrity
- `scripts/check_secrets.py`: **`SECRET_SCAN_STATUS=clean`**
- `scripts/export_openapi.py --check`: **`OPENAPI_CONTRACT_PARITY=ok paths=32`**
- `git diff --check`: **Clean**
- Protected scope diff (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`, `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `pyproject.toml`, `uv.lock`, `frontend/`, `.github/workflows/ci.yml`, `FRONTEND_EXPERIENCE_WORKSTREAM.md`): **Empty (`PROTECTED_SCOPE=clean`)**
- Private archive (`analystflow-ai`): **`c706dcfe2fb9e9ed2df399fa072b460c5de88710`**, clean
- Persistent local DB: **`65536` bytes**, revision **`0003_workspace_project_foundation`** (untouched)

## 7. Changed File Inventory

### New Files (6 incl. this report)
- `backend/src/analystflow/analytical/engine/__init__.py`
- `backend/src/analystflow/analytical/engine/computations.py`
- `backend/src/analystflow/analytical/engine/parameters.py`
- `backend/src/analystflow/analytical/engine/runner.py`
- `backend/tests/test_analytical_engine_phase410.py`
- `docs/implementation/PHASE_4_10_IMPLEMENTATION_EVIDENCE.md`

### Modified Files (1)
- `README.md`

## 8. Remaining Limitations & Explicit Exclusions

- **`statistics:*` (10 hypothesis tests) and `regression:*` (2 tools) remain disabled (`Conditional V1`)** per approved `ANALYTICAL_ENGINE.md`; enabling them requires explicit Product Owner scope authorization (and evaluation of whether `scipy`/`statsmodels` should be added).
- **No public analytical execution API endpoints, durable analytical job wiring, or frontend analytical dashboards** in Phase 4.10.
- **No AI orchestration / LangGraph / report generation.**
- **Default AI-proposable registry remains frozen with `0` enabled tools.**
- **Cooperative timeout & DuckDB memory limit only** (no OS-level cgroups/Job Objects sandbox `SEC-OS-01`). **`tracemalloc` measures Python-heap allocations only and does not measure total native process memory** (OS RSS, DuckDB C++ allocator, or external native buffers).
- **Hosted Linux CI not yet run** on these unstaged Phase 4.10 changes.
