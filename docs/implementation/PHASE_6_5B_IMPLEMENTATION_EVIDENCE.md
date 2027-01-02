# Phase 6.5b — Clustering & Forecasting (Final 5 Conditional V1 Tools) Implementation Evidence

> **Status:** Ready for Product Owner Review (uncommitted working tree; zero staging, commit, push, or GitHub Actions triggered; Phase 6.6 not started).
> **Base Commit:** `bb42d2a7f89776a7451313a342c921a2a2ba53ba` (`main`, clean prior to Phase 6.5b edits).
> **Authoritative Precedence:** Committed Phase 1 (`docs/product/`) and Phase 2 (`docs/architecture/`, `docs/development/`, `docs/decisions/`) baselines remain unmodified.

---

## 1. Prior Hosted Closure Record

- **Owner-Confirmed Hosted Closure (`AnalystFlow AI CI #25`):**
  - Date: `2027-01-02`
  - Commit: `bb42d2a` (`bb42d2a7f89776a7451313a342c921a2a2ba53ba`)
  - Branch: `main`
  - Result: `Success` (`4/4` jobs passed, duration `6m 00s`).
  - *Note:* Raw Linux per-test stdout logs were not directly inspected from this local environment (`gh` CLI unavailable).

---

## 2. Dependencies & Final Analytical Registry Inventory

- **Zero new dependencies:** Implemented strictly using existing locked packages (`numpy==2.5.5`, `scipy==1.18.1`, `pandas==3.1.2`, `scikit-learn==1.10.0`, `threadpoolctl==3.8.0`). `backend/pyproject.toml`, `backend/uv.lock`, `frontend/package.json`, and `frontend/package-lock.json` are untouched.
- **Zero migrations / zero new API routes / zero frontend source changes:** Alembic head remains `0011_objective_versions_and_plan_provenance`; OpenAPI snapshot stays exact at `69` paths.
- **Exact verified final registry inventory:**
  `MANUAL=56 CORE=24 PHASE_6_2=8 PHASE_6_3=10 PHASE_6_4=3 PHASE_6_5A=6 PHASE_6_5B=5 AI_PLAN=24 AUTO=0 DISABLED=0 AI_DISABLED=32`

| Registry / Eligibility Tier | Count | Notes |
| --- | ---: | --- |
| Manually available (`MANUAL_ENABLED_ANALYTICAL_TOOL_IDS`) | **56** | `24` Core MVP + `8` P6.2 + `10` P6.3 + `3` P6.4 + `6` P6.5a + `5` P6.5b (`56/56` analytical/ML tools) |
| AI-proposable (`build_ai_planning_registry()`) | **24** | Core MVP only; all `32` `Conditional V1` tools strictly excluded |
| Autonomous AI execution-enabled (`build_default_analytical_registry()`) | **0** | Frozen at zero enabled tools |
| Remaining disabled `Conditional V1` (`DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **0** | All `56` analytical/ML catalog tools enabled for manual governed plans |
| AI-blocked `Conditional V1` (`AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **32** | All `32` `Conditional V1` tools remain blocked from AI planning & gateway |
| Non-analytical-plan catalog tools (`ingestion:*`, G2 `preprocessing:*`, `profile:*`, `visualization:*`) | **31** | Handled by dedicated pipelines/G2 workflows; remain disabled in the analytical-plan selector (`56 + 31 = 87` total catalog) |

---

## 3. Implemented Tools, Numerical Rigor & Governance Safeguards

All `5` tools live in `backend/src/analystflow/analytical/engine/clustering_forecasting.py` with strict `extra="forbid"` Pydantic schemas in `parameters.py`.

| Tool ID | Implementation & Safeguards |
| --- | --- |
| `ml:kmeans` | Mandatory `seed`, bounded `n_clusters` (`2..12`), `max_iter` (`10..500`), `n_init` (`1..20`), rows (`<= 50,000`), `threadpoolctl.threadpool_limits(limits=1)`, zero model serialization (`serialization_disabled=True`); explicit `scale_features` (`standard`/`minmax`/`none`, emitting `UNSCALED_CLUSTERING_WARNING` when `"none"`); strict exclusion of `row_id_column` and `exclude_columns`; constant features skipped safely; degenerate/insufficient-distinct-points return `blocked`; reports `inertia`, `silhouette_score` (deterministic subsampling disclosed via `silhouette_subsampled`, `silhouette_sample_size_used`, `SILHOUETTE_SUBSAMPLED`), `davies_bouldin_score`, `calinski_harabasz_score`, `cluster_distribution`, and non-dismissible `CLUSTER_LABELS_ARBITRARY` warning |
| `ml:clustering_evaluation` | Computes empirical inertia, silhouette (with deterministic subsampling disclosure), Davies–Bouldin, Calinski–Harabasz, and cluster distribution on supplied `cluster_column` (strictly excluded from `feature_columns`); single-cluster assignments return `blocked` (`SINGLE_CLUSTER_UNDEFINED`) with `null` indices; discloses `external_assignments_provenance="external_supplied_unverified_lineage"` and `CLUSTER_LABELS_ARBITRARY` |
| `ml:forecast_naive` | Unique timestamps, strict chronological split (`max(train_time) < min(eval_time)`), frequency (`expected_frequency`) and `seasonal_period` validation, missing/non-finite target rejection (`MISSING_TIME_SERIES_VALUES`); explicit `fixed_origin` (never touches `y_eval`) vs `rolling` (1-step-ahead using strictly prior observed actuals only); transparent `MAE`, `MSE`, `RMSE`, `bias` (`forecast_minus_actual`), `MAPE` (zero-actual excluded), `sMAPE` (`200_pct_symmetric`), and `MASE` (denominator strictly from training partition only); compares against train-mean baseline on identical `y_eval` rows |
| `ml:forecast_moving_average` | Bounded `window` (`2..365`), same strict timestamp/frequency/missingness checks; explicit `fixed_origin` recursive (appends predicted `y_hat[h]` only, never `y_eval`) vs `rolling` (appends observed `y_eval[h]` only after predicting step `h`); compares against matched naive baseline (`same forecast_mode` & `seasonal_period`) on identical `y_eval` rows |
| `ml:forecast_evaluation` | Unique timestamps, strict chronological split (`max(train_time) < min(eval_time)`), frequency & `seasonal_period` validation, identical eval cohort for forecast and baseline (external `baseline_column` or training-only seasonal naive); `MASE` denominator strictly from `y_train` only; discloses `external_predictions_verified_leakage_free=False` and `EXTERNAL_PREDICTION_LINEAGE_UNVERIFIED` |

### Disabled-Tool & AI-Gateway Test Updates
- `test_ai_gateway_phase51.py` switched from `DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS` to `AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS` so AI gateway blocking of `Conditional V1` tools remains strictly tested with zero weakened assertions.
- `test_analytical_engine_phase410.py`, `test_analytical_execution_phase411.py`, and `test_ml_scaling_phase65a.py` updated to assert unregistered tools (`ml:unregistered_model`, `custom:arbitrary_sql`, `forecast:arima`) fail closed (`TOOL_NOT_AVAILABLE` / HTTP `404`), while `test_clustering_forecasting_phase65b.py` explicitly verifies all `32` `Conditional V1` tools remain AI-blocked.
- `E2E-ANA-02` in `frontend/tests/e2e/analytical-workflow.e2e.spec.ts` asserts `56 Core MVP tools available · 0 Conditional V1 tools disabled · 0 AI-enabled tools.`, all `5` Phase 6.5b tool options are enabled, and the `31` non-analytical-plan catalog tools remain disabled.

---

## 4. Changed Files (`18` Total — Reconciled Inventory)

### New Files (`3`)
- `backend/src/analystflow/analytical/engine/clustering_forecasting.py`
- `backend/tests/test_clustering_forecasting_phase65b.py`
- `docs/implementation/PHASE_6_5B_IMPLEMENTATION_EVIDENCE.md` *(this document)*

### Modified Files (`15`)
- `backend/src/analystflow/analytical/engine/__init__.py`
- `backend/src/analystflow/analytical/engine/computations.py`
- `backend/src/analystflow/analytical/engine/parameters.py`
- `backend/src/analystflow/analytical/engine/runner.py`
- `backend/src/analystflow/services/analytical_execution_service.py`
- `backend/tests/test_ai_gateway_phase51.py`
- `backend/tests/test_analytical_engine_phase410.py`
- `backend/tests/test_analytical_execution_phase411.py`
- `backend/tests/test_business_analytics_phase62.py`
- `backend/tests/test_ml_scaling_phase65a.py`
- `backend/tests/test_phase56_integrated_acceptance.py`
- `backend/tests/test_regression_phase64.py`
- `backend/tests/test_statistical_tests_phase63.py`
- `frontend/tests/e2e/analytical-workflow.e2e.spec.ts`
- `README.md`

---

## 5. Observed Validation Results

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Resource guards | System check before suites | `FreeRAM_GB=4.32–4.37/15.89` (`>= 3 GB`), `FreeDiskC_GB=20.68–21.02` (`>= 10 GB`) |
| Lock & Python deps | `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` | `Resolved 101 packages`, `Checked 100 packages` (`All installed packages are compatible`), **`No known vulnerabilities found`** (`analystflow-ai` skipped as editable) |
| Ruff lint & format | `ruff check .` / `ruff format --check .` | `All checks passed!`, `167 files already formatted` |
| Full Pyright | `pyright` (entire repo) | **`0 errors, 0 warnings, 0 informations`** |
| Phase 6.5b targeted suite | `pytest tests/test_clustering_forecasting_phase65b.py -v` | **`7 passed in 9.72s`**, `0` warnings (exact hand-derived clustering inertia/`79/99` silhouette, subsampling disclosure, fixed-origin vs rolling anti-leakage mutation proof, train-only `MASE`, zero-actual `MAPE`/`sMAPE`, AI blocking of all `32` `Conditional V1` tools, HTTP `G1` flow) |
| Full backend pytest + coverage | `pytest --cov=analystflow --cov-report=term-missing -q` | **`321 passed, 1 skipped, 0 failed`**, **`88.47%`** total cov (`clustering_forecasting.py` `78%`, `ml_scaling_models.py` `83%`, `regression_models.py` `82%`, `statistical_tests.py` `81%`, `business_analytics.py` `89%`, `computations.py` `91%`, `runner.py` `87%`; `1` pre-existing Pydantic `UnsupportedFieldAttributeWarning` in `test_foundation_integration.py`) |
| Backend regression suite | `pytest -m "regression and not e2e" -q` | **`221 passed, 0 failed`** |
| Profiling `5.0s` SLA | `pytest tests/test_dataset_profiling_api.py -k benchmark -v` | **`1 passed`**, **`0.89s`** call duration (`7.00s` total pytest overhead), `0` warnings |
| OpenAPI contract parity | `export_openapi.py --check` | `OPENAPI_CONTRACT_PARITY=ok paths=69` |
| Registry inventory | Runtime count script | `MANUAL=56 CORE=24 PHASE_6_2=8 PHASE_6_3=10 PHASE_6_4=3 PHASE_6_5A=6 PHASE_6_5B=5 AI_PLAN=24 AUTO=0 DISABLED=0 AI_DISABLED=32` |
| Frontend typecheck & lint | `npm run typecheck`, `npm run lint` | Passed cleanly |
| Frontend Vitest | `npx vitest run` | `21 passed (21)`, **`98 passed (98)`** (`22.10s`) |
| Frontend dependency audits | `npm audit --audit-level=moderate` & `npm audit --omit=dev` | **`found 0 vulnerabilities`** on both |
| Next.js production build | `npm run build` | Compiled & typechecked cleanly (`Next.js 16.5.1`) |
| Playwright E2E suite | `npm run test:e2e` | **`22 passed (1.0m)`**, `0` failed (updated `E2E-ANA-02` verifying all `5` Phase 6.5b tools enabled & `31` non-plan catalog tools disabled) |
| Protected scope & local DB | `git diff --name-only`, local DB stat | `PROTECTED_DIFF=` empty (incl. `pyproject.toml`, `uv.lock`, `frontend/package*.json`); persistent `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` untouched (`65536 bytes`, `2026-12-08T13:15:01.1195633Z`); `CP_DIR_EXISTS=False` |

---

## 6. Disclosures & Known Limitations

1. **Manual-only scope:** All `5` Phase 6.5b tools (`32/32` `Conditional V1` tools overall) remain strictly blocked from AI planning proposals and autonomous execution.
2. **Inline benchmark fixtures:** Committed `benchmarks/` files cover `BENCH-001` and `BENCH-002`; Phase 6.5b clustering and forecasting known-answer checks use inline synthetic fixtures in `test_clustering_forecasting_phase65b.py`.
3. **External assignment/prediction lineage:** `ml:clustering_evaluation` and `ml:forecast_evaluation` explicitly disclose that external assignments/predictions are not verified free of upstream leakage (`external_predictions_verified_leakage_free=False`).
4. **Hardcoded `<optgroup>` labels in analytical UI:** Because frontend source files were not changed in Phase 6.5b, the dynamic banner accurately displays `56 Core MVP tools available · 0 Conditional V1 tools disabled · 0 AI-enabled tools.`, while the `<optgroup>` text labels in `frontend/src/components/analytical/analytical-workspace.tsx` still contain legacy static strings (`Core MVP (Manual Governed — 24)` / `Conditional V1 (Disabled — 32)`). Cleanup is recommended in a subsequent UI/closure increment.
5. **Pre-existing Pydantic warning:** Full backend pytest reports `1` pre-existing `UnsupportedFieldAttributeWarning` in `test_foundation_integration.py` (unrelated to Phase 6.5b; `test_clustering_forecasting_phase65b.py` emitted `0` warnings after adopting `pd.option_context("future.infer_freq_returns_offset", True)`).
6. **Local SQLite / hosted limitations:** Unchanged from Phases 4–5 (mock AI only, unencrypted local SQLite, no OS worker cgroup isolation, `FR-WFL-006` crash recovery deferred to Phase 8).
