# Phase 6.6 — Frontend Analytical Integration Implementation Evidence

> **Status:** Ready for Product Owner Review (uncommitted working tree; zero staging, commit, push, or GitHub Actions triggered; Phase 6.7 not started).
> **Base Commit:** `9db27b1b52760e6b87187acdaa35230fd381a654` (`main`, clean prior to Phase 6.6 edits).
> **Authoritative Precedence:** Committed Phase 1 (`docs/product/`) and Phase 2 (`docs/architecture/`, `docs/development/`, `docs/decisions/`) baselines remain unmodified.

---

## 1. Prior Hosted Closure Record

- **Owner-Confirmed Hosted Closure (`AnalystFlow AI CI #26`):**
  - Date: `2027-01-02`
  - Commit: `9db27b1` (`9db27b1b52760e6b87187acdaa35230fd381a654`)
  - Branch: `main`
  - Result: `Success` (`4/4` jobs passed, duration `7m 04s`).
  - *Note:* Raw Linux per-test stdout logs were not directly inspected from this local environment (`gh` CLI unavailable).

---

## 2. Scope, Dependencies & Governance Preservation

- **Zero backend / API / migration / dependency changes:** `BACKEND_DIFF_COUNT=0`; `backend/pyproject.toml`, `backend/uv.lock`, `backend/alembic/` (`0011`), `contracts/openapi.foundation.json` (`69` paths), `frontend/package.json`, and `frontend/package-lock.json` remain completely untouched.
- **Catalogue-driven, verified-only governance metadata:**
  - `ToolPicker` and `tool-catalog.ts` display **only** verified backend-returned fields (`release_scope`, `materiality_tier`, `available_for_manual_plans`, `enabled_for_ai_agents`, `description`).
  - Per-tool `required_gates` are **never inferred** from `namespace` or `release_scope` in the picker; `G2` persistence status and `required_gates` are rendered verbatim **only** when returned in actual backend results (e.g., `preprocessing:standard_scale` / `minmax_scale`).
  - Static legacy strings (`24 Core MVP tools`, `Conditional V1 (Disabled — 32)`, stale `"AI-generated plans are prohibited"`, stale `"Cancellation, retries... not enabled"`) replaced with truthful dynamic copy.
- **Exact analytical catalog breakdown (verified in Vitest against live exported 87-tool fixture):**
  - `56` manual analytical tools selectable across `8` dynamic categories (`business`: `12`, `correlation`: `2`, `descriptive`: `12`, `eda`: `6`, `ml`: `10`, `preprocessing`: `2`, `regression`: `2`, `statistics`: `10`).
  - `24` `Core MVP` (AI-proposable) · `32` `Conditional V1` (manual-only, AI-blocked).
  - `0` AI execution-enabled tools · `31` non-plan catalog tools disabled in a clearly labeled `<optgroup>` (`ingestion:*`, G2 `preprocessing:*`, `profile:*`, `visualization:*`).
  - Mandatory Gate `G1` before plan execution; Gate `G2` required for material dataset persistence; Gate `G3`/`G4` deferred to Phase 7.

---

## 3. Implemented Components & Schema / Result Safety

| File | Role & Guarantees |
| --- | --- |
| `frontend/src/lib/analytical/tool-catalog.ts` | Dynamic namespace summaries, search/scope/category filtering, `buildInitialParamsFromSchema` (populates **only** backend-defined `default` values — never fabricates required fields), `resolvePropMeta` supporting `anyOf`/nullable, `minimum`/`maximum`, **`exclusiveMinimum`/`exclusiveMaximum`**, `minLength`/`maxLength`, `minItems`/`maxItems`, explicit `null` vs omitted validation, and predictor-vs-role/excluded overlap warnings |
| `frontend/src/components/analytical/tool-picker.tsx` | Accessible search input, `role="group"` release-scope & dynamic category chips with `aria-pressed`, `aria-live="polite"` result count, `<select aria-label="Step N tool">` grouped dynamically by namespace (keeping active selection visible if filtered out; `31` non-plan tools disabled), verified metadata strip |
| `frontend/src/components/analytical/schema-param-editor.tsx` | Grouped `<fieldset>` parameter sections, `aria-invalid`/`aria-describedby` bound hints & errors, explicit **`set null` / `omit`** controls on nullable optional fields, typed dataset column chips (`name · dtype`) for multi-column fields and dtype-labeled `<datalist>` for single-column fields, `seedToken` + `latestToolRef` guard so stale schema responses never overwrite another tool's parameters or saved plan revisions, `Edit Raw JSON` toggle preserved |
| `frontend/src/components/analytical/result-renderers.tsx` | All **7 specialized result families** (`business`, `statistics`, `regression`, `scaling`, `classification`, `clustering`, `forecasting`) plus bounded `SafeKeyValueTable` fallback (max `60` keys, truncated string serialization > `240` chars, max `50` rows/table with JSON Export pointer); renders only backend-provided values including nulls, units, formulas, confusion matrices, baseline comparisons on identical rows, arbitrary-label & subsampling disclosures, train-only MASE denominator, and unverified external provenance |
| `frontend/src/components/analytical/analytical-results-view.tsx` | Routes specialized families cleanly, preserves existing Core MVP charts/tables, highlights `non_dismissible` warnings distinctly, keeps **`pending_gate (not G3 approved)`** and **`blocked (validation failure)`** prominent |
| `frontend/src/components/analytical/analytical-workspace.tsx` | Replaces hardcoded `defaultParamsForTool`, wires `ToolPicker`, passes `columnMetadata` (`name`, `dtype`, `logical_type`), validates draft steps client-side against cached tool schemas prior to submit (backend remains sole authority), preserves revision/idempotency/polling/cache-eviction invariants |

---

## 4. Changed Files (`11` Total — Reconciled Inventory)

### New Files (`6`)
- `frontend/src/lib/analytical/tool-catalog.ts`
- `frontend/src/components/analytical/tool-picker.tsx`
- `frontend/src/components/analytical/result-renderers.tsx`
- `frontend/tests/analytical-catalog-ui.test.tsx`
- `frontend/tests/fixtures/analytical-schemas-56.json`
- `docs/implementation/PHASE_6_6_IMPLEMENTATION_EVIDENCE.md` *(this document)*

### Modified Files (`5`)
- `frontend/src/components/analytical/analytical-workspace.tsx`
- `frontend/src/components/analytical/schema-param-editor.tsx`
- `frontend/src/components/analytical/analytical-results-view.tsx`
- `frontend/tests/e2e/analytical-workflow.e2e.spec.ts`
- `README.md`

---

## 5. Observed Validation Results

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Resource guards | Preflight & pre-validation checks | Initial check `FreeRAM_GB=2.70/15.89` (paused); frontend `FreeRAM_GB=3.66–3.96/15.89`; finalization backend `FreeRAM_GB=5.11/15.89` (`>= 3 GB`), `FreeDiskC_GB=20.28–20.31` (`>= 10 GB`) |
| 56-schema fixture parity | Live backend vs `analytical-schemas-56.json` | **`FIXTURE_PARITY=EXACT TOOLS=87 SCHEMAS=56`** (`MANUAL=56 CORE=24 AI_PLAN=24 AUTO=0 DISABLED=0 AI_DISABLED=32`) |
| Ruff lint & format | `ruff check .` / `ruff format --check .` | `All checks passed!`, `167 files already formatted` |
| Full Pyright | `pyright` (entire repo) | **`0 errors, 0 warnings, 0 informations`** |
| Lock & Python deps | `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` | `Resolved 101 packages`, `Checked 100 packages` (`All installed packages are compatible`), **`No known vulnerabilities found`** (`analystflow-ai` skipped as editable) |
| Full backend pytest + coverage | `pytest --cov=analystflow --cov-report=term-missing -q` | **`321 passed, 1 skipped, 0 failed`**, **`88.47%`** total cov |
| Backend regression suite | `pytest -m "regression and not e2e" -q` | **`221 passed, 0 failed`** |
| Profiling `5.0s` SLA | `pytest tests/test_dataset_profiling_api.py -k benchmark -v` | **`1 passed`**, **`1.32s`** call duration (`9.52s` total pytest overhead), `0` warnings |
| Frontend typecheck | `npm run typecheck` | Passed cleanly |
| Frontend lint | `npm run lint` | Passed cleanly |
| Frontend Vitest | `npx vitest run` | **`22 passed (22)`**, **`102 passed (102)`** (`21.04s`; includes `4` new Phase 6.6 tests verifying all `56` live schemas, `87`-tool picker breakdown, stale-schema guard, and all `7` specialized result families) |
| Frontend dependency audits | `npm audit --audit-level=moderate` & `npm audit --omit=dev` | **`found 0 vulnerabilities`** on both |
| Next.js production build | `npm run build` | Compiled & typechecked cleanly (`Next.js 16.5.1`) |
| Playwright E2E suite | `npm run test:e2e` | **`22 passed (56.1s)`**, `0` failed (incl. `E2E-ANA-01..03` and zero horizontal overflow at `1440px`, `768px`, and `375px`) |
| OpenAPI contract parity | `export_openapi.py --check` | `OPENAPI_CONTRACT_PARITY=ok paths=69` |
| Backend diff check | `git diff`/`ls-files` under `backend/` | `BACKEND_DIFF_COUNT=0` (all backend gates freshly re-executed and green above) |
| Protected scope & local DB | `git diff --name-only`, local DB stat | `PROTECTED_DIFF=` empty; persistent `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` untouched (`65536 bytes`, `2026-12-08T13:15:01.1195633Z`); `CP_DIR_EXISTS=False` |

---

## 6. Disclosures & Remaining Limitations

1. **Per-tool gate metadata API:** `AnalyticalToolRead` currently does not return `required_gates` or `deterministic_seed_required`. Rather than inferring exact per-tool gates in the frontend or altering backend OpenAPI schemas without authorization, Phase 6.6 displays verified backend fields only and surfaces exact `required_gates` verbatim from execution results where emitted.
2. **Full gate re-execution:** Both frontend (`102/102` Vitest, `22/22` E2E, `0` npm vulns) and backend (`321 passed, 1 skipped`, `221` regression, `88.47%` cov, `1.32s` SLA, Ruff/Pyright/pip-audit clean) gates were freshly executed locally during Phase 6.6 finalization.
3. **E2E coverage scope:** All `22` live Playwright E2E scenarios passed including dynamic `56`-tool banner, `5` Phase 6.5b tool options enabled, `31` non-plan tools disabled, and responsive checks; full browser execution of all `32` `Conditional V1` tools is covered by backend pytest rather than live E2E.
4. **Local SQLite / hosted limitations:** Unchanged from Phases 4–5 (mock AI only, unencrypted local SQLite, no OS worker cgroup isolation, `G3`/`G4` deferred to Phase 7, `FR-WFL-006` crash recovery deferred to Phase 8).
