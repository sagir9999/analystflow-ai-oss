# Phase 6.5a — Scaling, Classification & Classification Evaluation Implementation Evidence

> **Status:** Ready for Product Owner Review (uncommitted working tree; zero staging, commit, push, or GitHub Actions triggered; Phase 6.5b not started).
> **Base Commit:** `ee23f749461554ba9af842f51b2e53d96b6f5b15` (`main`, clean prior to Phase 6.5a edits).
> **Authoritative Precedence:** Committed Phase 1 (`docs/product/`) and Phase 2 (`docs/architecture/`, `docs/development/`, `docs/decisions/`) baselines remain unmodified.

---

## 1. Prior Hosted Closure Record

- **Owner-Confirmed Hosted Closure (`AnalystFlow AI CI #24`):**
  - Date: `2027-01-02`
  - Commit: `ee23f74` (`ee23f749461554ba9af842f51b2e53d96b6f5b15`)
  - Branch: `main`
  - Result: `Success` (`4/4` jobs passed, duration `5m 19s`).
  - *Note:* Raw Linux per-test stdout logs were not directly inspected from this local environment (`gh` CLI unavailable).

---

## 2. Authorized Dependencies & Registry Inventory

- **Authorized Phase 6.5a dependency addition (`backend/pyproject.toml`, `backend/uv.lock`, `THIRD_PARTY_NOTICES.md`):**
  - Added `scikit-learn>=1.10,<2` locked to **`scikit-learn==1.10.0`** (`BSD-3-Clause`).
  - Verified required transitive dependencies (`+62` insertions, `0` deletions in `backend/uv.lock`, zero unrelated upgrades):
    - `joblib==1.6.0` (`BSD-3-Clause`)
    - `cloudpickle==3.1.3` (`BSD-3-Clause`, transitive via `joblib`)
    - `narwhals==2.31.0` (`MIT`)
    - `threadpoolctl==3.8.0` (`BSD-3-Clause`)
  - **Zero `statsmodels`**, zero frontend dependency changes (`frontend/package.json` and `frontend/package-lock.json` untouched).
  - **Zero `pickle`, `cloudpickle`, or `joblib` model serialization:** bounded JSON analytical summaries only.
- **Zero migrations / zero new API routes / zero frontend source changes:** Alembic head remains `0011_objective_versions_and_plan_provenance`; OpenAPI snapshot stays exact at `69` paths.
- **Exact verified registry inventory:**
  `MANUAL=51 CORE=24 PHASE_6_2=8 PHASE_6_3=10 PHASE_6_4=3 PHASE_6_5A=6 AI_PLAN=24 AUTO=0 DISABLED=5 AI_DISABLED=32`

| Registry / Eligibility Tier | Count | Notes |
| --- | ---: | --- |
| Manually available (`MANUAL_ENABLED_ANALYTICAL_TOOL_IDS`) | **51** | `24` Core MVP + `8` Phase 6.2 + `10` Phase 6.3 + `3` Phase 6.4 + `6` Phase 6.5a |
| AI-proposable (`build_ai_planning_registry()`) | **24** | Core MVP only; all `6` Phase 6.5a tools strictly excluded |
| Autonomous AI execution-enabled (`build_default_analytical_registry()`) | **0** | Frozen at zero enabled tools |
| Remaining disabled `Conditional V1` (`DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **5** | `ml:kmeans`, `ml:clustering_evaluation`, `ml:forecast_naive`, `ml:forecast_moving_average`, `ml:forecast_evaluation` (Phase 6.5b) |
| AI-blocked `Conditional V1` (`AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **32** | All `Conditional V1` tools blocked from AI planning & gateway |

---

## 3. Implemented Tools, Governance & Resource Safeguards

All `6` tools live in `backend/src/analystflow/analytical/engine/ml_scaling_models.py` with strict `extra="forbid"` Pydantic parameter schemas in `parameters.py`.

| Tool ID | Implementation & Safeguards |
| --- | --- |
| `preprocessing:standard_scale` | Read-only training-only z-score (`ddof=0`) parameter summary; constant training features skipped safely (`CONSTANT_FEATURE_SKIPPED`); eval outliers cannot affect fitted train mean/std; explicit `material_transformation_persisted=False`, `required_gates=["G1", "G2"]`, and non-dismissible `G2_REQUIRED_FOR_PERSISTENCE` warning |
| `preprocessing:minmax_scale` | Read-only training-only min-max parameter summary with explicit `feature_range_min < feature_range_max`; same constant-feature skip, pre-exclusion leakage checks, and `G1`/`G2` disclosure |
| `ml:logistic_regression` | Single-threaded seeded `LogisticRegression(solver="lbfgs", max_iter<=1000, C<=1e6)` with training-only `StandardScaler`, `ConvergenceWarning` capture (`converged=False` + `CONVERGENCE_WARNING`), standardized coefficients interpretability summary |
| `ml:decision_tree` | Bounded seeded `DecisionTreeClassifier(max_depth<=20, min_samples_leaf<=100)`, Gini feature importances summary |
| `ml:random_forest` | Bounded single-threaded seeded `RandomForestClassifier(n_estimators<=200, max_depth<=20, min_samples_leaf<=100, n_jobs=1)`, Gini feature importances summary |
| `ml:classification_evaluation` | Requires identifiable `split_column` (`train_label` / `eval_label`); accuracy, macro/weighted precision/recall/F1, confusion matrix; binary ROC-AUC strictly from continuous `score_column` (never hard labels; `unavailable_no_scores` when omitted); training-only majority-class baseline (deterministic smallest sorted label tie-break) or external `baseline_column` with unverified provenance disclosure (`external_predictions_verified_leakage_free=False`) |

### Cross-Cutting Safety & ML Correctness Controls
- **Single-threaded execution:** `n_jobs=1` where supported and `threadpoolctl.threadpool_limits(limits=1)` around model fitting and prediction; zero multiprocessing fan-out.
- **No model serialization:** `serialization_disabled=True` recorded in output; no `pickle`, `cloudpickle`, or `joblib` persistence.
- **Bounded inputs & complexity:** `_MAX_ML_ROWS=50_000`, `_MAX_CLASSES=20`, up to `50` predictors, bounded iterations/depth/estimators.
- **Leakage prevention:** Target, split, `row_id`, group, and time columns strictly rejected if listed in `feature_columns`. Pre-exclusion duplicate `row_id`, group disjointness, and strict `max(train_time) < min(test_time)` checks execute **before** listwise `NaN` dropping.
- **Standalone preprocessing untouched:** Existing `preprocessing_service` V1→V2 governance path and tests (`test_preprocessing_engine.py`, `test_preprocessing_governance_api.py`) remain unmodified.
- **Fair evaluation & AUC discipline:** Model and majority-class baseline always evaluate on identical post-listwise `y_ev` rows. Binary ROC-AUC uses continuous probabilities/scores with explicit `positive_class`; multiclass runs report `roc_auc_status="not_applicable_multiclass"`. Single-class training partitions return `governance_status="blocked"`; unseen evaluation classes emit `UNSEEN_EVAL_CLASS`.

---

## 4. Changed Files (`19` Total — Reconciled Inventory)

### New Files (`3`)
- `backend/src/analystflow/analytical/engine/ml_scaling_models.py`
- `backend/tests/test_ml_scaling_phase65a.py`
- `docs/implementation/PHASE_6_5A_IMPLEMENTATION_EVIDENCE.md` *(this document)*

### Modified Files (`16`)
- `THIRD_PARTY_NOTICES.md`
- `backend/pyproject.toml`
- `backend/uv.lock`
- `backend/src/analystflow/analytical/engine/__init__.py`
- `backend/src/analystflow/analytical/engine/computations.py`
- `backend/src/analystflow/analytical/engine/parameters.py`
- `backend/src/analystflow/analytical/engine/runner.py`
- `backend/src/analystflow/services/analytical_execution_service.py`
- `backend/tests/test_analytical_engine_phase410.py`
- `backend/tests/test_analytical_execution_phase411.py`
- `backend/tests/test_business_analytics_phase62.py`
- `backend/tests/test_phase56_integrated_acceptance.py`
- `backend/tests/test_regression_phase64.py`
- `backend/tests/test_statistical_tests_phase63.py`
- `frontend/tests/e2e/analytical-workflow.e2e.spec.ts`
- `README.md`

---

## 5. Observed Validation Results

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Resource guards | System check before suites | `FreeRAM_GB=4.31–4.89/15.89` (`>= 3 GB`), `FreeDiskC_GB=20.71–20.87` (`>= 10 GB`) |
| Lock & Python deps | `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` | `Resolved 101 packages`, `Checked 100 packages` (`All installed packages are compatible`), **`No known vulnerabilities found`** (`analystflow-ai` skipped as editable) |
| Ruff lint & format | `ruff check .` / `ruff format --check .` | `All checks passed!`, `165 files already formatted` |
| Full Pyright | `pyright` (entire repo) | **`0 errors, 0 warnings, 0 informations`** |
| Phase 6.5a targeted suite | `pytest tests/test_ml_scaling_phase65a.py -q` | **`7 passed, 0 failed`** (inventory/AI denial, training-only scaling + G2 disclosure, `BENCH-007` classifiers, multiclass/single-class/unseen/convergence, hand-computed eval + leakage guards, HTTP `G1` flow) |
| Full backend pytest + coverage | `pytest --cov=analystflow --cov-report=term-missing -q` | **`314 passed, 1 skipped, 0 failed`** (**`88.73%`** total cov; `ml_scaling_models.py` `83%`, `regression_models.py` `82%`, `statistical_tests.py` `81%`, `business_analytics.py` `89%`, `computations.py` `91%`, `runner.py` `89%`) |
| Backend regression suite | `pytest -m "regression and not e2e" -q` | **`214 passed, 0 failed`** (`5.0s` profiling SLA intact) |
| OpenAPI contract parity | `export_openapi.py --check` | `OPENAPI_CONTRACT_PARITY=ok paths=69` |
| Registry inventory | Runtime count script | `MANUAL=51 CORE=24 PHASE_6_2=8 PHASE_6_3=10 PHASE_6_4=3 PHASE_6_5A=6 AI_PLAN=24 AUTO=0 DISABLED=5 AI_DISABLED=32` |
| Frontend typecheck & lint | `npm run typecheck`, `npm run lint` | Passed cleanly |
| Frontend Vitest | `npx vitest run` | `21 passed (21)`, **`98 passed (98)`** (`20.55s`) |
| Frontend dependency audits | `npm audit --audit-level=moderate` & `npm audit --omit=dev` | **`found 0 vulnerabilities`** on both |
| Next.js production build | `npm run build` | Compiled & typechecked cleanly (`Next.js 16.5.1`) |
| Playwright E2E suite | `npm run test:e2e` | **`22 passed (1.3m)`**, `0` failed (incl. updated `E2E-ANA-02` verifying `ml:kmeans` remains disabled) |
| Protected scope & local DB | `git diff --name-only`, local DB stat | `PROTECTED_DIFF=` empty; persistent `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` untouched (`65536 bytes`, `2026-12-08T13:15:01.1195633Z`); `CP_DIR_EXISTS=False` |

---

## 6. Disclosures & Remaining Limitations

1. **Manual-only scope:** All `6` Phase 6.5a tools remain strictly excluded from AI planning proposals and autonomous execution.
2. **Inline `BENCH-007` fixture disclosure:** Committed `benchmarks/` files currently cover `BENCH-001` and `BENCH-002` only; `BENCH-007` acceptance is verified via inline synthetic datasets and independent hand-derived checks in `test_ml_scaling_phase65a.py`.
3. **Read-only scaling summaries (Gate `G2`):** `preprocessing:standard_scale` and `preprocessing:minmax_scale` executed inside analytical plans return fitted parameters and transformed evaluation ranges only (`material_transformation_persisted=False`). Persisting a transformed dataset version (`V2+`) requires explicit Gate `G2` approval via the standalone preprocessing governance workflow.
4. **External prediction lineage:** `ml:classification_evaluation` explicitly reports `external_predictions_verified_leakage_free: false` even when split checks pass.
5. **Phase 6.5b deferred:** The remaining `5` disabled `Conditional V1` tools (`ml:kmeans`, `ml:clustering_evaluation`, `ml:forecast_naive`, `ml:forecast_moving_average`, `ml:forecast_evaluation`) are not implemented yet.
6. **Local SQLite / hosted limitations:** Unchanged from Phases 4–5 (mock AI only, unencrypted local SQLite, no OS worker cgroup isolation, `FR-WFL-006` crash recovery deferred to Phase 8).
