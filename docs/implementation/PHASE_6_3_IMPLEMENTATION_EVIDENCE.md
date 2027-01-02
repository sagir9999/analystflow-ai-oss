# Phase 6.3 — Statistical Hypothesis Testing Implementation Evidence

> **Status:** Ready for Product Owner Review (uncommitted working tree; zero staging, commit, push, or GitHub Actions triggered; Phase 6.4 not started).
> **Base Commit:** `7e012076517b238fc42bd257510f06405ebae56f` (`main`, clean prior to Phase 6.3 edits).
> **Authoritative Precedence:** Committed Phase 1 (`docs/product/`) and Phase 2 (`docs/architecture/`, `docs/development/`, `docs/decisions/`) baselines remain unmodified.

---

## 1. Prior Hosted Closure Record

- **Owner-Reported Hosted Closure (`AnalystFlow AI CI #22`):**
  - Date: `2026-12-29`
  - Commit: `7e01207` (`7e012076517b238fc42bd257510f06405ebae56f`)
  - Branch: `main`
  - Result: `Success` (`4/4` jobs passed, duration `6m 21s`).
  - *Note:* Raw Linux per-test stdout logs were not directly inspected from this local environment (`gh` CLI unavailable).

---

## 2. Authorized Dependency Change (`scipy==1.18.1`)

- **Constraint added to `backend/pyproject.toml`:** `scipy>=1.18,<2`
- **Lockfile (`backend/uv.lock`):** Added `scipy==1.18.1` (`+23` insertions, `0` deletions, zero unrelated upgrades, zero additional transitive dependencies beyond already-locked `numpy==2.5.5`).
- **Attribution (`THIRD_PARTY_NOTICES.md`):** Added `scipy==1.18.1` (`BSD-3-Clause`, MIT-compatible); updated total Python distribution count to `95`.
- **Compatibility & wheels:** Python `3.13.5` (`requires_python >= 3.12`), NumPy `2.5.5` (`>=2.0.0,<2.8`); `cp313` wheels available for Windows (`win_amd64`, `34.93 MiB`) and Linux (`manylinux_2_27_x86_64`, `33.68 MiB`).
- **Vulnerability assessment:** `OSV` API (`scipy 1.18.1`) returned `0` advisories; post-install `pip-audit --skip-editable` returned `No known vulnerabilities found`.
- **Excluded:** No `statsmodels`, `scikit-learn`, `lightgbm`/`xgboost`, or unrelated upgrades.

---

## 3. Exact Registry Inventory & Governance

Runtime verification output:
`MANUAL=42 CORE=24 PHASE_6_2=8 PHASE_6_3=10 AI_PLAN=24 AUTO=0 DISABLED=14 AI_DISABLED=32`

| Registry / Eligibility Tier | Count | Notes |
| --- | ---: | --- |
| Manually available (`MANUAL_ENABLED_ANALYTICAL_TOOL_IDS`) | **42** | `24` Core MVP + `8` Phase 6.2 `business:*` + `10` Phase 6.3 `statistics:*` |
| AI-proposable (`build_ai_planning_registry()`) | **24** | Core MVP only; all `10` Phase 6.3 tools strictly excluded |
| Autonomous AI execution-enabled (`build_default_analytical_registry()`) | **0** | Frozen at zero enabled tools |
| Remaining disabled `Conditional V1` (`DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **14** | `regression:*`, `ml:*`, `preprocessing:{standard,minmax}_scale` |
| AI-blocked `Conditional V1` (`AI_DISABLED_CONDITIONAL_ANALYTICAL_TOOL_IDS`) | **32** | All `Conditional V1` tools blocked from AI planning & gateway |

- **Gate enforcement:** Mandatory Gate `G1` approval prior to execution; results persist strictly as `pending_gate` or `blocked` (`G3` deferred). Zero migrations (head `0011`), zero new API routes (`69` OpenAPI paths).

---

## 4. Implemented Statistical Tools & Mandatory Corrections

All `10` tools live in `backend/src/analystflow/analytical/engine/statistical_tests.py` with strict `extra="forbid"` Pydantic schemas in `parameters.py`. Every non-significant result explicitly states it does **not** prove $H_0$ is true; zero-variance / degenerate inputs set `governance_status="blocked"`; CI sidedness matches `alternative` (`two-sided`, `one-sided-lower`, `one-sided-upper` with `None` for unbounded side).

| Tool ID | Key Methodology, Effect Size & Exact SciPy `1.18.1` Rule |
| --- | --- |
| `statistics:ttest_one_sample` | Student's $t$ (`df = n-1`), Cohen's $d = (\bar{x}-\mu_0)/s$ (`ddof=1`), $(1-\alpha)$ CI, Shapiro-Wilk normality (`unavailable` outside `3 <= n <= 5000`); zero variance / $n < 2$ → `blocked` |
| `statistics:ttest_independent` | Pooled Student's $t$ (`equal_var=True`, `df = n1+n2-2`), Cohen's $d$ (pooled) + Hedges' $g$, Brown-Forsythe Levene warning recommending `ttest_welch` when $p < \alpha$ |
| `statistics:ttest_welch` | Welch's $t$ (`equal_var=False`), Welch-Satterthwaite `df`, unpooled Cohen's $d$ + Hedges' $g$, $(1-\alpha)$ CI |
| `statistics:ttest_paired` | Paired $t$ on listwise-aligned pairs (optional `pair_id_column` rejects duplicates), Cohen's $d_z = \bar{d}/s_d$, Shapiro-Wilk on differences (`unavailable` outside `3 <= n <= 5000`) |
| `statistics:anova_one_way` | Fisher's $F$ (`df_between=k-1`, `df_within=N-k`), $\eta^2 = SS_B/SS_T$, $\omega^2 = (SS_B - df_B MS_W)/(SS_T + MS_W)$; warns on heteroscedasticity/non-normality and explicitly clarifies Kruskal–Wallis is **not** an equivalent test of population means |
| `statistics:chi_square` | Pearson $\chi^2$ (`dof=(r-1)(c-1)`), bounded table dimensions ($\le 50\times 50$), Cochran rule warning (`EXPECTED_CELL_LT_5`), explicit `yates_correction_applied` ($2\times 2$ only), Cramér's $V = \sqrt{\chi^2_{\text{uncorrected}} / (N \cdot \min(r-1, c-1))}$ |
| `statistics:fisher_exact` | Strictly $2\times 2$, exact hypergeometric p-value, uncorrected sample odds ratio distinguishing `finite`, `zero` (`0.0`), `infinite` (`None`), and `undefined` (`None`) with zero silent continuity correction |
| `statistics:mann_whitney` | Exact SciPy `1.18.1` `_mwu_choose_method` rule: `asymptotic` if `(n1 > 8 and n2 > 8)` or ties exist, else `exact`; reports `method_used`; $r_{rb} = (2U_1)/(n_1 n_2) - 1$ (reversal negates $r_{rb}$); warns not a general test of medians |
| `statistics:wilcoxon` | $H_0$: **symmetry of paired differences around zero**; exact SciPy `1.18.1` `_wilcoxon_nd` rule (`n > 50` → `asymptotic`; no ties/zeros → `exact`; `n <= 13` with ties/zeros → deterministic `PermutationMethod()`; `14..50` with ties/zeros → `asymptotic`); explicit `zero_method` (`wilcox`/`pratt`/`zsplit`); $r_{rb} = (W_+ - W_-)/(W_+ + W_-)$ (column swap negates $r_{rb}$); warns symmetry required |
| `statistics:kruskal_wallis` | Tie-adjusted $H$ (`df=k-1`), raw $\varepsilon^2 = (H - k + 1)/(N - k)$, warns on `n_i < 5` and explicitly notes not a general test of medians or means without identical-shape assumptions |

*Shapiro–Wilk note:* Reported as `status="unavailable"` with `p_value=None` outside `3 <= n <= 5000` (we do **not** claim SciPy universally refuses `n > 5000`).

---

## 5. Changed Files (`18` Total)

### New Files (`3`)
- `backend/src/analystflow/analytical/engine/statistical_tests.py`
- `backend/tests/test_statistical_tests_phase63.py`
- `docs/implementation/PHASE_6_3_IMPLEMENTATION_EVIDENCE.md` *(this document)*

### Modified Files (`15`)
- `backend/pyproject.toml`
- `backend/uv.lock`
- `frontend/package-lock.json` *(Option A targeted dev-only patch: `minimatch` `11.0.11 → 11.0.33`, `@isaacs/nonrecursive-glob-match` `1.1.0 → 1.1.15`, required dep `brace-expansion` `5.1.4 → 5.1.6`, root `"license": "MIT"` metadata; `package.json` untouched)*
- `THIRD_PARTY_NOTICES.md`
- `README.md`
- `backend/src/analystflow/analytical/engine/__init__.py`
- `backend/src/analystflow/analytical/engine/computations.py`
- `backend/src/analystflow/analytical/engine/parameters.py`
- `backend/src/analystflow/analytical/engine/runner.py`
- `backend/src/analystflow/services/analytical_execution_service.py`
- `backend/tests/test_analytical_engine_phase410.py`
- `backend/tests/test_analytical_execution_phase411.py`
- `backend/tests/test_business_analytics_phase62.py`
- `backend/tests/test_phase56_integrated_acceptance.py`
- `frontend/tests/e2e/analytical-workflow.e2e.spec.ts`

*(Count: `15` modified + `3` new = `18` total files.)*

---

## 6. Observed Validation Results

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Resource guards | System check before suites | `FreeRAM_GB=5.04–5.58/15.89` (`>= 3 GB`), `FreeDiskC_GB=17.45–17.54` (`>= 10 GB`) |
| Lock & Python deps | `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` | `Resolved 96 packages`, `All installed packages are compatible`, **`No known vulnerabilities found`** (`analystflow-ai` skipped as editable) |
| Ruff lint & format | `ruff check .` / `ruff format --check .` | `All checks passed!`, `161 files already formatted` |
| Full Pyright | `pyright` (entire repo) | **`0 errors, 0 warnings, 0 informations`** |
| Phase 6.3 targeted suite | `pytest tests/test_statistical_tests_phase63.py -q` | **`13 passed, 0 failed, 0 warnings`** (independent hand-derived / `math.comb` exact checks + inline `BENCH-005` survey + HTTP G1 flow) |
| Full backend pytest + coverage | `pytest --cov=analystflow --cov-report=term-missing -q` | **`299 passed, 1 skipped, 0 failed, 0 warnings`** (**`89.06%`** cov; `statistical_tests.py` `81%`, `business_analytics.py` `89%`, `computations.py` `91%`, `runner.py` `88%`; zero SQLite `ResourceWarning`s) |
| Backend regression suite | `pytest -m "regression and not e2e" -q` | **`199 passed, 0 failed, 0 warnings`** (`3m 29s`, `5.0s` profiling SLA intact) |
| OpenAPI contract parity | `export_openapi.py --check` | `OPENAPI_CONTRACT_PARITY=ok paths=69` |
| Registry inventory | Runtime count script | `MANUAL=42 CORE=24 PHASE_6_2=8 PHASE_6_3=10 AI_PLAN=24 AUTO=0 DISABLED=14 AI_DISABLED=32` |
| Frontend `npm ci` | `npm ci` (`PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`) | `added 441 packages, and audited 448 packages in 58s`, `found 0 vulnerabilities` |
| Frontend typecheck & lint | `npm run typecheck`, `npm run lint` | Passed cleanly |
| Frontend Vitest | `npx vitest run` | `21 passed (21)`, **`98 passed (98)`** (`20.88s`) |
| Frontend dependency audit | `npm audit --audit-level=moderate` & `npm audit --omit=dev` | **`found 0 vulnerabilities`** on both gates (after Option A lockfile patch) |
| Next.js production build | `npm run build` | Compiled & typechecked cleanly |
| Playwright E2E suite | `npm run test:e2e` | **`22 passed (54.7s)`**, `0 failed` (incl. updated `E2E-ANA-02` verifying `regression:linear_simple` remains disabled) |
| Protected scope & local DB | `git diff --name-only`, local DB stat | `PROTECTED_DIFF=` empty; `APP_DB=65536 bytes 2026-12-08T13:15:01.1195633Z`; `CP_DIR_EXISTS=False` |

---

## 7. Known Limitations & Disclosures

1. **Manual-only scope:** All `10` Phase 6.3 `statistics:*` tools remain strictly excluded from AI planning proposals and autonomous execution.
2. **Inline `BENCH-005` fixture:** Committed `benchmarks/` files currently cover `BENCH-001` and `BENCH-002` only; `BENCH-005` survey acceptance is verified through inline synthetic datasets and independent hand-derived / exact `math.comb` assertions in `test_statistical_tests_phase63.py`.
3. **Option A npm dev-dependency remediation applied:** Earlier `npm audit` on `2027-01-02` flagged `2 moderate` dev-only transitive advisories in `@isaacs/nonrecursive-glob-match@1.1.0` (`GHSA-69rp-mmxg-f33g`) and `minimatch@11.0.11` (`GHSA-p9q2-3w37-w9wr`, `GHSA-49wm-jrhm-7jr8`, `GHSA-69rp-mmxg-f33g`, `GHSA-x3pc-7mcg-p4r2`) under `@typescript-eslint/typescript-estree@8.75.0`. Resolved via `npm update --package-lock-only minimatch @isaacs/nonrecursive-glob-match` (`minimatch` `11.0.11 → 11.0.33`, `@isaacs/nonrecursive-glob-match` `1.1.0 → 1.1.15`, plus `brace-expansion` `5.1.4 → 5.1.6` required directly by `minimatch@11.0.33`); licenses unchanged (`BlueOak-1.0.0`, `MIT`), `package.json` & `ci.yml` untouched, and both `npm audit --audit-level=moderate` and `--omit=dev` report `found 0 vulnerabilities`.
4. **No new UI widgets:** Frontend `AnalyticalWorkspace` dynamically consumes the updated `42 / 14 / 0` tool catalog and schema endpoints.
5. **Local SQLite / hosted limitations:** Unchanged from Phases 4–5 (mock AI only, unencrypted local SQLite, no OS worker cgroup isolation, `FR-WFL-006` crash recovery deferred to Phase 8).
