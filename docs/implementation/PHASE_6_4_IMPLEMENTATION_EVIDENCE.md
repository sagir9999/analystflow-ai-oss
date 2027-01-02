# Phase 6.4 — Linear Regression & Regression Model Evaluation Implementation Evidence

> **Status:** Ready for Product Owner Review (uncommitted working tree; zero staging, commit, push, or GitHub Actions triggered; Phase 6.5 not started).
> **Base Commit:** `0e4246ca269217e3eb562660d72bb41c3fa1ca7a` (`main`, clean prior to Phase 6.4 edits).
> **Authoritative Precedence:** Committed Phase 1 (`docs/product/`) and Phase 2 (`docs/architecture/`, `docs/development/`, `docs/decisions/`) baselines remain unmodified.

---

## 1. Prior Hosted Closure Record

- **Owner-Confirmed Hosted Closure (`AnalystFlow AI CI #23`):**
  - Date: `2027-01-02`
  - Commit: `0e4246c` (`0e4246ca269217e3eb562660d72bb41c3fa1ca7a`)
  - Branch: `main`
  - Result: `Success` (`4/4` jobs passed, duration `5m 36s`).
  - *Note:* Raw Linux per-test stdout logs were not directly inspected from this local environment (`gh` CLI unavailable).

---

## 2. Scope, Dependencies & Registry Inventory

- **Zero new dependencies:** Implemented strictly using locked `numpy==2.5.5` and `scipy==1.18.1` (`backend/pyproject.toml`, `backend/uv.lock`, `THIRD_PARTY_NOTICES.md`, `frontend/package.json`, and `frontend/package-lock.json` are untouched).
- **Zero migrations / zero new API routes / zero frontend source changes:** Alembic head remains `0011_objective_versions_and_plan_provenance`; OpenAPI snapshot stays exact at `69` paths.
- **Exact verified registry inventory:**
  `MANUAL=45 CORE=24 PHASE_6_2=8 PHASE_6_3=10 PHASE_6_4=3 AI_PLAN=24 AUTO=0 DISABLED=11 AI_DISABLED=32`

| Registry / Eligibility Tier | Count | Notes |
| --- | ---: | --- |
| Manually available (`MANUAL_ENABLED_ANALYTICAL_TOOL_IDS`) | **45** | `24` Core MVP + `8` Phase 6.2 + `10` Phase 6.3 + `3` Phase 6.4 |
| AI-proposable (`build_ai_planning_registry()`) | **24** | Core MVP only; all `3` Phase 6.4 tools strictly excluded |
| Autonomous AI execution-enabled (`build_default_analytical_registry()`) | **0** | Frozen at zero enabled tools |
| Remaining disabled `Conditional V1` (`DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **11** | `preprocessing:{standard,minmax}_scale` + `9` remaining `ml:*` tools |
| AI-blocked `Conditional V1` (`AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **32** | All `Conditional V1` tools blocked from AI planning & gateway |

---

## 3. Implemented Tools & Statistical / Leakage Controls

All `3` tools live in `backend/src/analystflow/analytical/engine/regression_models.py` with strict `extra="forbid"` Pydantic parameter schemas in `parameters.py`.

| Tool ID | Requirement Refs | Implementation & Invariants |
| --- | --- | --- |
| `regression:linear_simple` | `FR-ANA-005`, `FR-ANA-012`, `FR-VAL-003`, `FR-VAL-005` | SVD-based thin OLS (`scipy.linalg.svd(..., full_matrices=False)`, no $X^TX$ inversion), scale-aware rank tolerance (`max(n, p) * eps * s_max`), strictly scale-invariant near-perfect-fit residual tolerance (`max(n, 1) * eps * sst_ref` without `max(1.0, ...)` floor → verified across `1e-8` and `1e8` target rescaling), conventional OLS inference label (`conventional_ols_homoscedastic_normal`), explicit centered vs uncentered $R^2$ / adjusted $R^2$ when `fit_intercept=False`, Shapiro–Wilk (`unavailable` outside `3 <= n <= 5000`), Koenker Breusch–Pagan LM (`n * R_aux^2 ~ chi2(k)`), Durbin–Watson (`DW_ORDER_UNSPECIFIED` warning unless `order_column` or chronological split), bounded leverage & Cook's distance summaries, optional `split_mode` (`none` / `random` / `chronological` / `group`) |
| `regression:linear_multiple` | `FR-ANA-005`, `FR-ANA-012`, `FR-VAL-003`, `FR-VAL-005` | Same SVD OLS engine with up to `50` predictors, exact collinearity/rank deficiency blocking (`RANK_DEFICIENT` → `governance_status="blocked"`), raw & standardized condition numbers ($\kappa = s_{\max}/s_{\min}$), exact SVD-based $VIF_j = 1 / (1 - R_j^2)$ (`infinite` reported `None` when $R_j^2 \ge 1 - \text{tol}$; `MULTICOLLINEARITY_WARNING` when $\kappa_{\text{std}} > 30$ or $\max VIF > 10$) |
| `ml:regression_evaluation` | `FR-ANA-012`, `FR-VAL-005`, `FR-VAL-006` | Requires identifiable `split_column` (`train_label` / `eval_label`); centered out-of-sample $R^2$, MAE, MSE, RMSE, bias, optional MAPE (`actual == 0` excluded with `abs(actual)` denominator and explicit exclusion counts); training-partition-only mean baseline (or external `baseline_column` with provenance disclosure); explicitly states split hygiene checks do **not** verify external predictions are leakage-free |

### Pre-Exclusion Leakage Guards
- Duplicate `row_id_column` checks execute on the **full** dataframe **before** dropping missing targets/features.
- Group disjointness (`group_column`) and strict chronological inequality (**`max(train_time) < min(test_time)`**, rejecting timestamp ties) execute on split partitions **before** listwise `NaN` exclusion.
- Inference-only runs (`split_mode="none"`) are labeled `evaluation_scope="in_sample_inference_only"`.

### Explicitly Documented Formulas
- `condition_number_formula`: `s_max / s_min from SVD`
- `vif_formula`: `1 / (1 - R_j^2) via SVD OLS on centered predictors`
- `breusch_pagan_formula`: `LM = n * R_aux^2 (aux OLS of e^2 on [1, X]) ~ chi2(df=k)`
- `leverage_formula`: `h_ii = sum_r U[i, r]^2 (thin SVD left singular vectors)`
- `cooks_distance_formula`: `D_i = (e_i^2 / (p * MSE)) * (h_ii / (1 - h_ii)^2)`
- `durbin_watson_formula`: `sum((e_t - e_{t-1})^2) / sum(e_t^2)`

---

## 4. Changed Files (`15` Total — Reconciled Inventory)

### New Files (`3`)
- `backend/src/analystflow/analytical/engine/regression_models.py`
- `backend/tests/test_regression_phase64.py`
- `docs/implementation/PHASE_6_4_IMPLEMENTATION_EVIDENCE.md` *(this document)*

### Modified Files (`12`)
- `backend/src/analystflow/analytical/engine/__init__.py`
- `backend/src/analystflow/analytical/engine/computations.py`
- `backend/src/analystflow/analytical/engine/parameters.py`
- `backend/src/analystflow/analytical/engine/runner.py`
- `backend/src/analystflow/services/analytical_execution_service.py`
- `backend/tests/test_analytical_engine_phase410.py`
- `backend/tests/test_analytical_execution_phase411.py`
- `backend/tests/test_business_analytics_phase62.py`
- `backend/tests/test_phase56_integrated_acceptance.py`
- `backend/tests/test_statistical_tests_phase63.py`
- `frontend/tests/e2e/analytical-workflow.e2e.spec.ts`
- `README.md`

*(Total: `3` new + `12` modified = **`15`** files, reconciling the planning estimate.)*

---

## 5. Observed Validation Results

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Resource guards | System check before suites | `FreeRAM_GB=5.29–5.45/15.89` (`>= 3 GB`), `FreeDiskC_GB=20.05–20.10` (`>= 10 GB`) |
| Lock & Python deps | `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` | `Resolved 96 packages`, `All installed packages are compatible`, **`No known vulnerabilities found`** (`analystflow-ai` skipped as editable) |
| Ruff lint & format | `ruff check .` / `ruff format --check .` | `All checks passed!`, `163 files already formatted` |
| Full Pyright | `pyright` (entire repo) | **`0 errors, 0 warnings, 0 informations`** |
| Phase 6.4 targeted suite | `pytest tests/test_regression_phase64.py -q` | **`8 passed, 0 failed, 0 warnings`** (independent hand-derived `BENCH-006` checks + `1e-8`/`1e8` rescaling invariance + HTTP `G1` flow; executed in `307`-passed suite & `207`-passed regression suite) |
| Full backend pytest + coverage | `pytest --cov=analystflow --cov-report=term-missing -q` | **`307 passed, 1 skipped, 0 failed, 0 warnings`** (**`88.85%`** cov; `regression_models.py` `82%`, `statistical_tests.py` `81%`, `business_analytics.py` `89%`, `computations.py` `91%`, `runner.py` `89%`; zero SQLite `ResourceWarning`s) |
| Backend regression suite | `pytest -m "regression and not e2e" -q` | **`207 passed, 0 failed, 0 warnings`** (`5.0s` profiling SLA intact) |
| OpenAPI contract parity | `export_openapi.py --check` | `OPENAPI_CONTRACT_PARITY=ok paths=69` |
| Registry inventory | Runtime count script | `MANUAL=45 CORE=24 PHASE_6_2=8 PHASE_6_3=10 PHASE_6_4=3 AI_PLAN=24 AUTO=0 DISABLED=11 AI_DISABLED=32` |
| Frontend typecheck & lint | `npm run typecheck`, `npm run lint` | Passed cleanly |
| Frontend Vitest | `npx vitest run` | `21 passed (21)`, **`98 passed (98)`** (`18.49s`) |
| Frontend dependency audits | `npm audit --audit-level=moderate` & `npm audit --omit=dev` | **`found 0 vulnerabilities`** on both |
| Next.js production build | `npm run build` | Compiled & typechecked cleanly |
| Playwright E2E suite | `npm run test:e2e` | **`22 passed (1.1m)`**, `0` failed (incl. updated `E2E-ANA-02` verifying `ml:random_forest` remains disabled) |
| Protected scope & local DB | `git diff --name-only`, local DB stat | `PROTECTED_DIFF=` empty; `APP_DB=65536 bytes 2026-12-08T13:15:01.1195633Z`; `CP_DIR_EXISTS=False` |

---

## 6. Disclosures & Remaining Limitations

1. **Manual-only scope:** All `3` Phase 6.4 tools remain strictly excluded from AI planning proposals and autonomous execution.
2. **Inline `BENCH-006` fixture disclosure:** Committed `benchmarks/` files currently cover `BENCH-001` and `BENCH-002` only; `BENCH-006` acceptance is verified via inline synthetic datasets and independent hand-derived closed-form checks in `test_regression_phase64.py`.
3. **External prediction lineage:** `ml:regression_evaluation` explicitly reports `external_predictions_verified_leakage_free: false` even when split checks pass.
4. **Conventional OLS inference:** Coefficient SEs, $t$-stats, p-values, and CIs assume homoscedastic, independent, normal errors; heteroscedasticity-robust (HC) standard errors are not implemented in Phase 6.4.
5. **Scale-invariant tolerances & shared eval observations:** Removed `max(1.0, ...)` floor from `sse_tol`, `sst`, `sst_j`, `sst_e2`, `np.ptp(residuals)`, and `r2_*` checks; verified consistent inference across `1e-8` and `1e8` target rescaling. Confirmed model and baseline metrics always evaluate on the exact same post-listwise `y_ev` rows.
6. **Local SQLite / hosted limitations:** Unchanged from Phases 4–5 (mock AI only, unencrypted local SQLite, no OS worker cgroup isolation, `FR-WFL-006` crash recovery deferred to Phase 8).
