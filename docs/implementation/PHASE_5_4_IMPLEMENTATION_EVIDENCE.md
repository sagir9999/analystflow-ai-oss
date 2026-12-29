# AnalystFlow AI — Phase 5.4 Implementation Evidence

> **Phase:** Phase 5.4 — Governed AI Analytical Planning
> **Date:** `2026-12-28`
> **Active Workspace:** `analystflow-ai-oss` (`main`)
> **Base Commit (`HEAD == origin/main`):** `8a17a2c66eafd6a11b3288c2262cb2937857c9ee`
> **Hosted CI #17 Closure Evidence (Owner-Reported):** `AnalystFlow AI CI #17`, Date `2026-12-28`, Commit `8a17a2c`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `5m 21s` *(raw Linux stdout logs not directly inspected locally).*
> **Migration Head:** `0011_objective_versions_and_plan_provenance` *(persistent local DB untouched at `0003_workspace_project_foundation`).*
> **OpenAPI Paths:** `69` *(unchanged — reused existing `POST /projects/{id}/analytical-plans` and `POST /analytical-plans/{id}/revisions`).*
> **Status:** Final technical hardening complete — all 4 verification gaps closed with zero application defects discovered; ready for Product Owner review checkpoint (`25` files, **not staged, committed, or pushed**).

---

## 1. Authorized Scope & Key Decisions

Explicitly authorized by Product Owner (`2026-12-28`):
- **Option B Migration (`20261228_0011_objective_versions_and_plan_provenance.py`, `0010 → 0011`):**
  - New immutable table **`objective_versions`** (`DATABASE_DESIGN.md:14`) with `workspace_id`, `project_id`, `created_by_user_id`, `version_number` (`>= 1`), `objective_text`, `status` (`'confirmed' | 'needs_clarification'`), `missing_information_json`, `source_mode` (`'manual' | 'ai_assisted'`), nullable `ai_usage_record_id`, `canonical_hash`, `created_at`, `UNIQUE (project_id, version_number)`, `ON DELETE RESTRICT` FKs, and `ix_objective_versions_ws_proj_created`.
  - **3 additive columns on `plan_versions`:** `source_mode` (default `'manual'`, CHECK `'manual' | 'ai_assisted'`), nullable `objective_version_id` (FK `objective_versions.id`), nullable `ai_usage_record_id` (FK `ai_usage_records.id`), plus indexes.
  - Historical manual plans preserved honestly as `source_mode = 'manual'`, `objective_version_id = NULL`, `ai_usage_record_id = NULL`, with untouched historical `canonical_hash` values (zero fabricated AI provenance).
  - Atomic SQLite rebuild (`PRAGMA foreign_keys = OFF`, `PRAGMA legacy_alter_table = ON`, `BEGIN IMMEDIATE ... COMMIT/ROLLBACK`, row-count & FK verification, `PRAGMA` restoration in `finally:`, offline `--sql` safety guard matching `0010`).
  - Safe `downgrade()` refuses when `objective_versions` has rows or `plan_versions` carries `source_mode = 'ai_assisted'`, `objective_version_id IS NOT NULL`, or `ai_usage_record_id IS NOT NULL`.
  - Controlled project deletion (`project_service._count_blocking_project_references()`) now checks `objective_versions`.
- **Dedicated Authorized 24-Tool Planning Registry (`backend/src/analystflow/ai/planning_registry.py`):**
  - Enables strictly the `24` implemented, `BENCH-001`-verified Core MVP analytical tools (`descriptive:*` 12, `eda:*` 6, `correlation:*` 2, `business:*` 4) for **draft-only plan generation** (`authorization_ref="po-auth-phase-5.4-draft-planning-only"`, `validation_evidence_ref="phase-4.10-bench-001"`).
  - Binds every promoted tool to a fail-closed sentinel handler (`_planning_only_blocked_handler`) that ALWAYS raises `ToolExecutionBlockedError` — structurally incapable of executing tools.
  - Keeps `build_default_analytical_registry()` **frozen at `0` enabled tools**, all `32` `Conditional V1` tools disabled, and all `preprocessing:*` AI proposals disabled.
- **Provider & Dependency Posture:**
  - `DeterministicMockAIProvider` **only** (`mock` mode).
  - **Zero new dependencies, zero lockfile edits, zero provider SDKs, zero live external AI calls, zero paid API spend.**
- **Frontend Scope Protection:** Zero frontend UI changes (`AI Analyst` frontend remains Phase `5.5`; integration & closure Phase `5.6`).

---

## 2. Governed Three-Phase Planning Pipeline & API Contract

- **Backward-compatible `69` OpenAPI paths** (no new routes):
  - `POST /api/v1/projects/{project_id}/analytical-plans` (existing manual payload behavior unchanged; opt-in `mode: "ai_assisted"` requires non-empty `objective`, rejects pre-supplied `steps`, requires `Idempotency-Key`, returns `201` `AnalyticalPlanDetailRead` on draft or `200` `AnalyticalPlanClarificationResponse` on ambiguity).
  - `POST /api/v1/analytical-plans/{plan_id}/revisions` (existing manual behavior unchanged; opt-in `mode: "ai_assisted"` requires `feedback` or `objective`, rejects pre-supplied `steps`, requires `Idempotency-Key`, supersedes prior versions & invalidates pending/approved Gate G1 requests).
- **Non-locking 3-phase execution (`backend/src/analystflow/services/ai_planning_service.py`):**
  1. `Tx1` (`BEGIN IMMEDIATE`): auth, ownership, idempotency check, safe context build, strict `evaluate_privacy_policy()`, durable budget reservation, durable `202` `in_progress` idempotency claim.
  2. Outside DB tx: `GovernedAIGateway.invoke_with_external_reservation()` in `mock` mode against `build_ai_planning_registry()`.
  3. `Tx2a`: idempotent truthful usage/overrun reconciliation (`ai_usage_records`, `budgets`).
  4. Deterministic validation outside lock (`validate_ai_plan_draft`): rejects forbidden SQL/Python/shell keys & patterns, unauthorized/Conditional V1 tools, invalid/extra parameters (`TOOL_PARAM_MODELS`), fabricated columns (`FABRICATED_COLUMN`), wrong column dtypes (`INVALID_COLUMN_TYPE`), cyclic/dangling dependencies (`PLAN_DEPENDENCY_CYCLE` / `INVALID_PLAN_STEPS`), and `> 25` steps.
  5. `Tx2b`: persists immutable `objective_versions` + either `clarification_required` (ZERO fabricated plan rows; respects `LEGAL_WORKFLOW_TRANSITIONS` so `draft` workflows stay `draft` until started) OR immutable `plan_versions` (`status='draft'`, RFC 8785 `canonical_hash`) + `plan_steps` + metadata-only `audit_events` + idempotency completion.
  6. After commit: advances LangGraph checkpoint cursor (primitive refs only) if workflow has a `thread_id`.
- **Safe context format:** Schema and aggregate profile metadata are serialized as compact column-keyed JSON maps (no `top_values`, no sample values, no raw rows, no storage paths, no secrets) while preserving the strict `privacy.py` raw-row-dump heuristic unweakened.

---

## 3. Exact File Inventory (`25` files: `6` new, `19` modified)

- **New (`6`):**
  - `backend/alembic/versions/20261228_0011_objective_versions_and_plan_provenance.py`
  - `backend/src/analystflow/ai/planning.py`
  - `backend/src/analystflow/ai/planning_registry.py`
  - `backend/src/analystflow/services/ai_planning_service.py`
  - `backend/tests/test_ai_planning_phase54.py`
  - `docs/implementation/PHASE_5_4_IMPLEMENTATION_EVIDENCE.md`
- **Modified (`19`):**
  - `README.md`
  - `docs/implementation/PHASE_5_3_IMPLEMENTATION_EVIDENCE.md`
  - `contracts/openapi.foundation.json` (`69` paths preserved)
  - `backend/src/analystflow/api/dependencies.py`
  - `backend/src/analystflow/api/v1/analytical.py`
  - `backend/src/analystflow/domain/analytical_plans.py`
  - `backend/src/analystflow/main.py`
  - `backend/src/analystflow/repositories/analytical_models.py`
  - `backend/src/analystflow/services/analytical_execution_service.py`
  - `backend/src/analystflow/services/project_service.py`
  - `backend/tests/test_ai_persistence_phase52.py`
  - `backend/tests/test_analytical_execution_phase411.py`
  - `backend/tests/test_database.py`
  - `backend/tests/test_dataset_profiling_api.py`
  - `backend/tests/test_identity_models.py`
  - `backend/tests/test_migrations.py`
  - `backend/tests/test_project_deletion_phase415.py`
  - `backend/tests/test_storage_metadata_migrations.py`
  - `backend/tests/test_workflow_orchestration_phase53.py`

---

## 4. Validation Results

| Gate | Status / Observed Output |
| --- | --- |
| Resource guards | Passed (`3.01–4.40 GB` free RAM `>= 3.0 GB`; `19.95 GB` free disk `>= 10.0 GB` during final hardening; `3.41–5.23 GB` RAM / `23.58–24.23 GB` disk during initial run) |
| `test_ai_planning_phase54.py` | **Passed (`4/4` in `41s`, `0` warnings)** — includes genuine `Tx2b` rollback failure injection proving LangGraph checkpoint stays untouched, explicit `INVALID_TOOL_PARAMETERS` matrix (unknown/missing/bad-type/out-of-range), concurrent identical `Idempotency-Key` (`1` provider call, `1` budget reservation, `1` objective/plan/version, `409 IDEMPOTENCY_CONFLICT` on changed payload), stale `Tx2b` revision preserving `Tx2a` accounting, sensitive column-name privacy denial (`403`), and G1-blocked draft execution |
| Full `pytest -m "not e2e" --cov=src/analystflow` | **Passed in a single clean run: `268 passed, 1 skipped` (`422.68s` / `7m 02s`), `89.15%` coverage (`89%` rounded; threshold `80.0%`), `0` warnings / `0` SQLite `ResourceWarning`s** |
| Complete regression suite (`pytest -m "regression and not e2e" -q`) | **Passed cleanly alone (`168/168` in `4m 54s`, `0` warnings, `5.0s` `10k × 20` profiling benchmark SLA intact)** |
| Frontend `typecheck` & `lint` | Passed (`tsc --noEmit`, `eslint .`) |
| Frontend `vitest` | Passed (`19/19` files, `83/83` tests, `19.08s`) |
| Frontend `npm audit --json` | Passed (`0` vulnerabilities across `544` dependencies) |
| Frontend `next build` | Passed (`16s`, Next.js `16.5.1` Turbopack) |
| Playwright E2E (`npm run test:e2e`, `1` worker) | **Passed cleanly on rerun (`20/20` in `53.0s`)** *(initial run hit an OS pause/sleep gap during `E2E-ANA-01` waitForURL while the other `19/20` passed)* |
| `ruff check`, `ruff format --check`, `pyright` | Passed (`All checks passed!`, `156 files already formatted`, `0 errors, 0 warnings, 0 informations`) |
| `uv lock --check`, `uv pip check`, `pip-audit` | Passed (`95` locked, `94` compatible, `No known vulnerabilities found`; local `analystflow-ai 0.1.0` skipped as not on PyPI) |
| `export_openapi.py --check` / `check_secrets.py` | Passed (`OPENAPI_CONTRACT_PARITY=ok paths=69`, `SECRET_SCAN_STATUS=clean`) |
| Protected baselines, lockfiles & `sqlite-vec` | Passed (empty `PROTECTED_DIFF` incl. `pyproject.toml`, `uv.lock`, `package.json`, `package-lock.json`; `0` `sqlite-vec` source matches; `git diff --check` clean) |
| Persistent local DB & checkpoint DB | Untouched (`analystflow.db` `65,536` bytes `12/08/2026 18:45:01`, rev `0003`; `checkpoints` dir does not exist) |

---

## 5. Remaining Limitations (Honest Disclosure)

- **Mock planner only:** `DeterministicMockAIProvider` produces rule-based structured draft plans/clarifications; live LLM integration requires separate Product Owner authorization, DPA/retention review, and API key provisioning.
- **No frontend AI Analyst UI yet:** Deferred to Phase `5.5`; integration & closure Phase `5.6`.
- **`draft` workflow transition honesty:** Per `HUMAN_GOVERNANCE.md:59-83`, `draft -> awaiting_clarification` is not a direct edge; clarification requests on unstarted `draft` workflows return `200 outcome="clarification_required"` with an immutable `objective_versions` row (`needs_clarification`) and zero fabricated plan rows, while leaving workflow status honestly as `draft` until started (`running -> awaiting_clarification` transitions normally).
- **Offline `--sql` migration downgrade limitation:** Same as `0010` — `alembic downgrade --sql` cannot execute live `SELECT COUNT(*)` refusal checks against `MockConnection`.
- **Final verification status:** All 4 hardening gaps closed (genuine `Tx2b` rollback checkpoint test, explicit `INVALID_TOOL_PARAMETERS` coverage, concurrent identical `Idempotency-Key` test, and single clean `268 passed, 1 skipped` full coverage run). Zero application code changes were required during hardening.
- **Hosted CI #17 raw Linux stdout logs:** Recorded as owner-reported (`4/4`, `5m 21s`, commit `8a17a2c`); raw logs not inspected locally.
- **Hosted CI #18 closure (Owner-Reported):** `AnalystFlow AI CI #18`, Date: `2026-12-29`, Commit: `7f9adf44d4a8726806b0edade8dd7b7e4f580f3e` (`7f9adf4`), Branch: `main`, Status: `Success`, Jobs: `4/4` passed, Duration: `6m 00s`. Raw Linux hosted CI stdout logs were **not** inspected locally.
