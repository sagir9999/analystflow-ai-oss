# Phase 5.6 — Integrated Acceptance Testing: Implementation Evidence

- **Phase:** `5.6` (Integrated Acceptance Testing & Phase 5 Closure Audit)
- **Active Repository:** `analystflow-ai-oss` (`main`)
- **Base Commit (`HEAD == origin/main`):** `6618208ea2d390d16311396b0006e69c4f63482c`
- **Hosted Prior-Phase Closure (Owner-Reported):** `AnalystFlow AI CI #19` (`2026-12-29`, commit `6618208`, branch `main`, `Success`, `4/4` jobs, total duration `10m 44s`; hosted Playwright job duration `6m 32s`). Raw Linux hosted CI stdout logs were **not** inspected locally; no retries or transient failures are inferred from the longer duration.
- **Status:** **Implemented — ready for Product Owner review (uncommitted; docs + acceptance test only)**
- **Scope Preserved:** Zero application code changes, zero migrations (head `0011`), zero new dependencies, `69` OpenAPI paths unchanged, mock provider only (`\$0.00` live API spend).

---

## 1. Integrated Acceptance Coverage Added

- **New test file:** `backend/tests/test_phase56_integrated_acceptance.py` (`@pytest.mark.integration`, `@pytest.mark.regression`).
- **Complete real-endpoint user journey validated on a fresh disposable SQLite DB (`0011`) with synthetic CSV data:**
  1. Default public/AI execution registry verified frozen at `0` AI-enabled tools.
  2. Project creation (`POST /api/v1/projects` → `201`).
  3. Dataset ingestion (immutable `V0`/`V1`, `POST /api/v1/projects/{id}/datasets` → `201`) and DuckDB profiling (`POST /api/v1/dataset-versions/{v1}/profile-jobs` → `202` → `succeeded`).
  4. AI conversation creation with idempotent replay (`POST /api/v1/projects/{id}/conversations` → `201`), safe mock message (`is_mock=True`, `trust_level="untrusted"`), stale `expected_row_version` CAS rejection (`409`), and PII-flagged privacy denial (`403 AI_PRIVACY_POLICY_DENIED`).
  5. Planning workflow creation (`POST /api/v1/projects/{id}/workflows` → `201`) and ambiguous objective clarification (`"figure out something"` → `200`, `outcome="clarification_required"`, `objective_version.status="needs_clarification"`, non-empty `missing_information`).
  6. Clear objective → AI-assisted draft plan `v1` (`201`, `outcome="draft_created"`, `status="draft"`, `source_mode="ai_assisted"`, linked `objective_version_id` & `ai_usage_record_id`, zero auto-enqueued execution jobs).
  7. Human feedback revision → immutable `v2` (`201`, `version_number=2`, both `v1` and `v2` preserved).
  8. Explicit Gate `G1` review request (`201`) + human `approve` decision (`201` with exact `proposal_version`, `canonical_hash`, `expected_row_version`) → single atomically enqueued `execute_analytical_plan` job (`succeeded`).
  9. Persisted deterministic results strictly `pending_gate`/`blocked` with SHA-256 `result_sha256` and persisted validation report.
  10. Authoritative usage/budget ledger (`total_calls >= 4`, `denied_calls >= 1`, `unreleased_slots == 0`) and chronological workflow events.
  11. Original dataset lineage preserved and controlled project deletion fails closed (`409 PROJECT_REFERENCED`).
  12. Workflow lifecycle control (`start` → `202`, `cancel` → `200` `cancelled`/`cancelling`) on a separate draft workflow.
  13. Tool catalog verification (`24` Core MVP manual/draft tools, `32` disabled `Conditional V1` tools, `0` default AI execution-enabled tools).

*Companion governance & resilience evidence across Phases 5.1–5.5:*
- `test_ai_gateway_phase51.py`: non-mock fail-closed, prompt framing, secret/path redaction, malformed/SQL/code rejection, timed-out slot retention.
- `test_ai_persistence_phase52.py`: migration `0009`, multi-process budget contention, truthful overrun accounting, stale lease slot lock until confirmed dead, simultaneous identical `Idempotency-Key` single-invocation guarantee.
- `test_workflow_orchestration_phase53.py`: migration `0010`, isolated SQLite checkpoint restart recovery, `pickle_fallback=False`, G1 observe-only / G2 explicit-exec semantics, concurrent start/resume, rollback checkpoint isolation, stale fencing rejection.
- `test_ai_planning_phase54.py`: migration `0011`, planning registry isolation, `INVALID_TOOL_PARAMETERS`, cycle rejection, sensitive column-name privacy denial, concurrent same-key replay, stale `Tx2b` accounting preservation.
- `frontend/tests/ai-bff-routes.test.ts`, `frontend/tests/ai-analyst-ui.test.tsx`, `frontend/tests/e2e/ai-analyst-workflow.e2e.spec.ts`: BFF security, raw duplicate JSON preservation, stale selector sync, workflow-terminal invalidation, real `QueryClient` scope eviction, live `E2E-AI-01` & `E2E-AI-02`.

---

## 2. Sequential Validation Results

| Gate | Command / Scope | Observed Result |
| :--- | :--- | :--- |
| Resource guards | Pre-run RAM / Disk checks | `4.85–5.42 GB` free RAM (`>= 3.0 GB`), `21.03–21.50 GB` free disk (`>= 10.0 GB`) |
| Backend lint & format | `ruff check .`, `ruff format --check .` | **Passed** (`All checks passed!`, `157 files already formatted`) |
| Backend typecheck | `pyright` | **Passed** (`0 errors, 0 warnings, 0 informations`) |
| Backend lock / pip / audit | `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` | **Passed** (`95` locked, `94` compatible, `No known vulnerabilities found`) |
| Backend full suite + coverage | `uv run pytest --cov=analystflow --cov-report=term-missing` | **Passed** (`269 passed, 1 skipped` in `3m 36s`, **`89.28%` coverage** `>= 80%`, `0` warnings / `0` SQLite `ResourceWarning`s) |
| Backend regression + SLA | `uv run pytest -m "regression and not e2e" -q` | **Passed** (`169/169` in `3m 09s`, `5.0s` profiling SLA intact, `0` warnings) |
| Frontend typecheck & lint | `npm run typecheck`, `npm run lint` | **Passed** (`0` errors, `0` warnings) |
| Frontend Vitest | `npx vitest run` | **Passed** (`21/21` files, `98/98` tests, `35.31s`) |
| Frontend full `npm audit` | `npm audit --json` (incl. devDependencies) | **Passed** (`0` vulnerabilities across `544` total: `25` prod, `470` dev, `118` optional) |
| Frontend production build | `npm run build` (`Next.js 16.5.1` Turbopack) | **Passed** (compiled `2.3s`, TS `6.2s`) |
| Live Playwright E2E | `npm run test:e2e` (`1` worker) | **Passed** (`22/22` in `1.4m`; all `20` existing + `E2E-AI-01`, `E2E-AI-02`) |
| OpenAPI parity & secret scan | `export_openapi.py --check`, `check_secrets.py` | **Passed** (`OPENAPI_CONTRACT_PARITY=ok paths=69`, `SECRET_SCAN_STATUS=clean`) |
| Protected scope & diff hygiene | `git diff --check`, protected-path diff | **Passed** (`DIFF_CHECK_EXIT=0`, empty `PROTECTED_DIFF`) |
| Persistent DB & checkpoint DB | Local runtime storage | **Untouched** (`analystflow.db` `65,536` bytes `12/08/2026 18:45:01`, rev `0003`; `checkpoints` dir does not exist) |

---

## 3. Files Created / Modified in Phase 5.6

- **Added (`3`):**
  - `backend/tests/test_phase56_integrated_acceptance.py`
  - `docs/implementation/PHASE_5_6_IMPLEMENTATION_EVIDENCE.md`
  - `docs/implementation/PHASE_5_CLOSURE_REPORT.md`
- **Modified (`2`):**
  - `docs/implementation/PHASE_5_5_IMPLEMENTATION_EVIDENCE.md` (recorded owner-reported `CI #19`)
  - `README.md` (recorded `CI #19` closure on Phase 5.5 and added Phase 5.6 review-ready row)

Zero changes to application source files, migrations, lockfiles, `contracts/openapi.foundation.json`, or protected baselines.
