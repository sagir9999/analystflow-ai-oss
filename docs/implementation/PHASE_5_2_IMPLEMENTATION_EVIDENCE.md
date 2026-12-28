# AnalystFlow AI — Phase 5.2 Implementation Evidence

> **Phase:** Phase 5.2 — Durable AI Usage, Budget & Conversation Persistence
> **Date:** `2026-12-23`
> **Active Workspace:** `analystflow-ai-oss` (`main`)
> **Base Commit (`HEAD == origin/main`):** `e9aab6ef0f2de59b968e7665a7b3a41eb2dde89a`
> **Hosted CI #15 Closure Evidence (Owner-Reported):** `AnalystFlow AI CI #15`, Date `2026-12-23`, Commit `e9aab6e`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `4m 22s` *(raw Linux stdout logs not directly inspected locally).*
> **Migration Head:** `0009_ai_usage_budget_conversation_foundation` *(persistent local DB untouched at `0003_workspace_project_foundation`).*
> **OpenAPI Paths:** `59` *(was `52`; `+7` new paths covering `9` approved operations).*
> **Status:** Closed (`367e044794373eedc94b424fec5d1ab22e2bab5f`, `2026-12-23`; **Hosted CI #16 owner-reported overall pass**: `4/4` jobs, `5m 12s`; raw Linux stdout logs not directly inspected locally).

---

## 1. Authorized Scope Summary

Explicitly authorized by Product Owner on `2026-12-23`:
- **Alembic migration `20261223_0009_ai_usage_budget_conversation_foundation.py` (`0008 → 0009`)** creating strictly the **4** authorized tables:
  - `budgets`
  - `ai_usage_records`
  - `conversations`
  - `messages`
  - Explicitly excluded: `workflow_steps` and `objective_versions`.
- **Zero new dependencies, zero lockfile edits, zero LangGraph, zero live external AI provider calls.**
- **Mock provider (`DeterministicMockAIProvider`) remains the sole executable provider.**
- **`0` AI-enabled analytical tools**; all `32` `Conditional V1` tools remain disabled.

---

## 2. Schema, Accounting & Concurrency Invariants

### Exact Integer Monetary Accounting (`BIGINT` micro-USD)
- All monetary columns use `BigInteger` integer micro-USD (`1 USD = 1_000_000 µUSD`; e.g., `$0.25 = 250_000`, `$10.00 = 10_000_000`) via `usd_to_micro_ceil()` and `micro_to_usd_str()` (exact 6-decimal USD strings in API responses).
- `budgets` enforces unique partial indexes for both `project_id IS NULL` (`uq_budgets_ws_monthly_period`) and `project_id IS NOT NULL` (`uq_budgets_project_lifetime`) across SQLite and PostgreSQL.
- **Mandatory Overrun Accounting Correction:** `budgets` intentionally omits `CHECK (spent_usd_micro + reserved_usd_micro <= limit_usd_micro)`. Pre-call checks enforce limits inside `BEGIN IMMEDIATE`, while post-call reconciliation **never truncates actual usage to the reserved amount**:
  - Records exact `actual_input_tokens`, `actual_output_tokens`, `actual_cost_usd_micro`, and `overrun_usd_micro`.
  - Adds full actual spend to `budgets.spent_usd_micro`.
  - Flips `budgets.status` to `'suspended'` (`spent > limit`) or `'exhausted'` (`spent + reserved >= limit`), blocking all subsequent reservations.
  - Emits metadata-only `ai_budget_overrun_recorded` audit event whenever `overrun_usd_micro > 0`.
- Workflow-level call/token caps are enforced for both non-null `workflow_id` and nullable `workflow_id` (grouped by `(workspace_id, project_id, workflow_id IS NULL)`).

### Mandatory Concurrency Slot Safety Correction
- Active slot counting queries `WHERE workspace_id = :ws AND slot_released = FALSE` across **ALL** rows — never filtered by `outcome = 'reserved'`.
- **Lease expiration does NOT prove a worker stopped:** `reconcile_stale_reservations()` transitions expired `'reserved'` rows to `'stale_reconciled_unknown'`, retains full reserved spend conservatively (`usage_estimated = True`), and **keeps `slot_released = False` unless `owner_instance_id` is explicitly in `confirmed_dead_instance_ids`**.
- `release_slot()` is idempotent and never alters financial accounting or `outcome` (safe for late worker callbacks after stale reconciliation).

### Non-Locking 3-Phase Transaction Lifecycle & Idempotency
- Required `Idempotency-Key` on `POST /projects/{id}/conversations` and `POST /conversations/{id}/messages` bound to `(actor_user_id, operation, target_id, idempotency_key)` + canonical SHA-256 `request_fingerprint` (`409 IDEMPOTENCY_CONFLICT` on changed payload; exact replay returns stored response with zero duplicate provider call or message).
- Strict RFC 8785 JSON pre-parsing middleware covers both `POST` routes.
- `POST /conversations/{id}/messages` never holds a DB write transaction open across provider invocation:
  1. **Tx 1 (`BEGIN IMMEDIATE`):** Authorize + verify tenant/project/workflow/conversation coherence + idempotency + CAS (`expected_row_version`) + privacy screening + persist user message + reserve budget **+ persist durable `202` `in_progress` claim in `idempotency_records`**. (If privacy or budget denies, rolls back cleanly and records a metadata-only denied row in a separate transaction.) Simultaneous or interrupted retries with the same `Idempotency-Key` receive `409 WORKFLOW_STATE_CONFLICT` with zero duplicate provider calls or user messages.
  2. **Outside DB tx:** Invoke `GovernedAIGateway.invoke_with_external_reservation()` in strict `mock` mode (never reserves budget a second time).
  3. **Tx 2a (`BEGIN IMMEDIATE`):** Idempotently reconcile `ai_usage_records` and `budgets` (preserving truthful actuals/overruns — including incremental measured overruns arriving after `stale_reconciled_unknown` — and registering `future.add_done_callback(...)` for deferred timeout slot release).
  4. **Tx 2b (`BEGIN IMMEDIATE`):** Persist untrusted mock assistant reply (`role='assistant'`, `trust_level='untrusted'`, `ai_usage_record_id`), **update the durable `idempotency_records` claim from `202` to `201`** with exact stored response, and emit metadata-only `audit_events`. Any failure in Tx 2b **cannot erase** the committed accounting from Tx 2a and leaves the `202` claim intact to prevent duplicate provider invocation on retry.

---

## 3. Approved API Inventory (`9` operations / `7` new paths → `59` OpenAPI paths)

| Method & Route | Auth / Ownership | Key Semantics |
| --- | --- | --- |
| `POST /api/v1/projects/{project_id}/conversations` | `project:write` + owner (`404` cross-tenant) | Required `Idempotency-Key`, title privacy check, workflow tenant coherence, `no-store` |
| `GET /api/v1/projects/{project_id}/conversations` | `project:read` + owner (`404` cross-tenant) | Read-only keyset pagination (`default 20, max 100`) |
| `GET /api/v1/conversations/{conversation_id}` | `project:read` + owner (`404` cross-tenant) | Read-only metadata retrieval |
| `GET /api/v1/conversations/{conversation_id}/messages` | `project:read` + owner (`404` cross-tenant) | Read-only sequence-ordered pagination (`default 50, max 100`), joins mock provenance |
| `POST /api/v1/conversations/{conversation_id}/messages` | `project:write` + owner (`404` cross-tenant) | Required `Idempotency-Key`, `expected_row_version` CAS, privacy check, Option A mock reply (`is_mock=true`, `trust_level='untrusted'`), server-derived role/actor |
| `GET /api/v1/workspaces/{workspace_id}/usage` | `workspace:read` + owner (`404` cross-tenant) | Strictly read-only, optional `?period_key=YYYY-MM`, zero lazy inserts |
| `GET /api/v1/projects/{project_id}/usage` | `project:read` + owner (`404` cross-tenant) | Strictly read-only, zero lazy inserts |
| `GET /api/v1/workspaces/{workspace_id}/budgets` | `workspace:read` + owner (`404` cross-tenant) | Strictly read-only, exact 6-decimal USD strings, zero lazy inserts |
| `GET /api/v1/workflows/{workflow_id}/usage` | `project:read` + owner (`404` cross-tenant) | Strictly read-only, zero lazy inserts |

### Privacy & Phase 4.15 Deletion Reconciliation
- `ai_usage_records` and `audit_events` contain **strictly zero** conversation titles, message content, prompts, responses, dataset rows, or credentials.
- `project_service._count_blocking_project_references()` now checks `budgets` (project-scoped `project_id`), `ai_usage_records`, `conversations`, and `messages` (returning `409 PROJECT_REFERENCED`, non-cascading).
- Read-only `GET` endpoints never create `budgets` rows or other references that would unexpectedly block project deletion.

---

## 4. Exact File Inventory (`28` files: `8` new, `20` modified)

- **New (`8`):**
  - `backend/src/analystflow/repositories/ai_models.py`
  - `backend/alembic/versions/20261223_0009_ai_usage_budget_conversation_foundation.py`
  - `backend/src/analystflow/ai/durable_budgets.py`
  - `backend/src/analystflow/domain/ai_persistence.py`
  - `backend/src/analystflow/services/ai_conversation_service.py`
  - `backend/src/analystflow/api/v1/ai.py`
  - `backend/tests/test_ai_persistence_phase52.py`
  - `docs/implementation/PHASE_5_2_IMPLEMENTATION_EVIDENCE.md`
- **Modified (`20`):**
  - `backend/alembic/env.py`
  - `backend/src/analystflow/ai/budgets.py`
  - `backend/src/analystflow/ai/gateway.py`
  - `backend/src/analystflow/api/dependencies.py`
  - `backend/src/analystflow/api/strict_json_middleware.py`
  - `backend/src/analystflow/api/v1/router.py`
  - `backend/src/analystflow/main.py`
  - `backend/src/analystflow/services/project_service.py`
  - `contracts/openapi.foundation.json` (`52 → 59` paths)
  - `backend/tests/test_migrations.py`
  - `backend/tests/test_dataset_profiling_api.py`
  - `backend/tests/test_project_deletion_phase415.py`
  - `backend/tests/test_analytical_execution_phase411.py`
  - `backend/tests/test_api_foundation.py`
  - `backend/tests/test_database.py`
  - `backend/tests/test_identity_models.py`
  - `backend/tests/test_storage_metadata_migrations.py`
  - `frontend/tests/api-client-and-contracts.test.ts` (`52 → 59` paths)
  - `docs/implementation/PHASE_5_1_IMPLEMENTATION_EVIDENCE.md`
  - `README.md`

---

## 5. Validation Evidence

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Backend lock & deps | `uv lock --check`, `uv pip check` | Passed (`68` packages resolved, all compatible) |
| Secret scan & OpenAPI | `python scripts/check_secrets.py`, `export_openapi.py --check` | `SECRET_SCAN_STATUS=clean`, `OPENAPI_CONTRACT_PARITY=ok paths=59` |
| Backend lint & format | `ruff check src tests alembic`, `ruff format --check src tests alembic` | Passed (`142` files formatted) |
| Backend typecheck | `pyright` | Passed (`0 errors, 0 warnings, 0 informations`) |
| Backend security audit | `uv run pip-audit` | `No known vulnerabilities found` |
| Backend full pytest + cov (fresh final run) | `pytest -m "not e2e" --cov=src/analystflow --cov-report=term-missing` | **`257 passed, 1 skipped, 1 warning`** (**`89.97%`** coverage, **`0` SQLite `ResourceWarning`s**, `1` upstream Starlette `httpx2` warning, `2m 52s`) |
| Backend regression suite (fresh final run) | `pytest -m "regression and not e2e" -q` | **`157 passed`**, **`0` SQLite `ResourceWarning`s**, `1` upstream Starlette `httpx2` warning |
| Frontend & E2E | `typecheck`, `lint`, `vitest`, `npm audit`, `next build`, `test:e2e` | Passed — `typecheck`/`lint`/`next build` green, Vitest **`19/19` (`83/83`, `17.93s`)**, `npm audit` **`0` vulnerabilities**, Playwright **`20/20` (`1.1m`, `1` worker, disposable DB at `0009`)** |

---

## 6. Remaining Limitations (Honest Disclosure)

- **Accounting vs. worker lifetime:** Durable DB rows (`budgets` / `ai_usage_records`) provide restart-safe accounting and pessimistic concurrency gating; they do **not** provide OS-level worker isolation (`SEC-OS-01`) or forcibly terminate hung Python threads/processes.
- **Confirmed-dead recovery is explicit:** No automated heartbeat/process-manager daemon exists in Phase 5.2; `reconcile_stale_reservations()` keeps expired slots locked unless `confirmed_dead_instance_ids` is supplied by trusted recovery.
- **No LangGraph orchestration or frontend AI Analyst chat UI yet:** Deferred to Phases `5.3` and `5.6`.
- **SQLite vs. PostgreSQL:** Verified locally on disposable SQLite databases (including multi-process `spawn` contention); PostgreSQL `SELECT ... FOR UPDATE` and RLS remain deferred to Phases 8–9.
- **Hosted CI #15 & #16 raw Linux stdout logs:** Overall passes (`CI #15`: `4/4` jobs, `4m 22s`; `CI #16` on `367e044`: `4/4` jobs, `5m 12s`, `2026-12-23`) recorded as owner-reported; individual Linux logs were not inspected locally.
- **Persistent local DB:** Remains untouched at revision `0003_workspace_project_foundation`.
