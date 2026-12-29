# AnalystFlow AI — Phase 5.3 Implementation Evidence

> **Phase:** Phase 5.3 — LangGraph Orchestration Foundation
> **Date:** `2026-12-23`
> **Active Workspace:** `analystflow-ai-oss` (`main`)
> **Base Commit (`HEAD == origin/main`):** `367e044794373eedc94b424fec5d1ab22e2bab5f`
> **Hosted CI #16 Closure Evidence (Owner-Reported):** `AnalystFlow AI CI #16`, Date `2026-12-23`, Commit `367e044`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `5m 12s` *(raw Linux stdout logs not directly inspected locally).*
> **Migration Head:** `0010_langgraph_workflow_foundation` *(persistent local DB untouched at `0003_workspace_project_foundation`).*
> **OpenAPI Paths:** `69` *(was `59`; `+10` approved workflow/job control operations).*
> **Status:** Closed (`8a17a2c66eafd6a11b3288c2262cb2937857c9ee`, `2026-12-28`; **Hosted CI #17 owner-reported overall pass**: `4/4` jobs, `5m 21s`; raw Linux stdout logs not directly inspected locally).

---

## 1. Authorized Scope & Dependency Inventory

### Narrowly Authorized Dependencies (`backend/pyproject.toml`, `backend/uv.lock`, `THIRD_PARTY_NOTICES.md`)
- Direct additions:
  - `langgraph>=1.2.0,<2` → locked **`1.3.6`** (`MIT`)
  - `langgraph-checkpoint-sqlite>=3.0.1,<4` → locked **`3.2.0`** (`MIT`)
- Key transitive additions (`68 → 95` locked packages, `+27` additive; zero unrelated upgrades):
  - `langgraph-checkpoint==4.4.2` (`MIT`)
  - `meteorjson==3.13.0` (`MPL-2.0 AND (Apache-2.0 OR MIT)` — documented in `THIRD_PARTY_NOTICES.md`)
  - `sqlite-vec==0.1.9` (`MIT OR Apache-2.0`) — **unavoidable transitive dependency of `langgraph-checkpoint-sqlite==3.2.0` ONLY**. Vector storage, similarity search, embeddings, and SQLite vector extensions are **never initialized, imported, or used**.
  - `aiosqlite==0.22.1` (`MIT`)
  - `httpx2==2.18.1` (`BSD-3-Clause`)
- **CVEs mitigated:**
  - `CVE-2025-67644` (SQLi in `_metadata_predicate` on `langgraph-checkpoint-sqlite <= 3.0.0`): resolved by `3.2.0` + never passing untrusted metadata filter keys.
  - `CVE-2026-27794` (`pickle_fallback=True` RCE on `langgraph-checkpoint < 4.0.0`): resolved by `4.4.2` + explicit `JsonPlusSerializer(pickle_fallback=False, allowed_json_modules=None, allowed_msgpack_modules=None)`.
- **Explicit exclusions preserved:** zero provider SDKs, zero LangGraph Cloud, zero Redis, zero PostgreSQL server, zero Docker, zero local LLMs, zero AI-enabled analytical tools (`0`), all `32` `Conditional V1` tools disabled.

---

## 2. Migration `0010_langgraph_workflow_foundation`

Authorized schema delta (`0009 → 0010`):
- **New table:** `workflow_steps` (with `workspace_id`, `project_id`, `workflow_id`, `step_key`, `node_name`, `sequence_number`, `status`, nullable `job_id` & `approval_request_id`, `attempt_count`, `idempotency_key`, `error_code`, `error_detail`, timestamps, `UNIQUE (workflow_id, step_key)`, `UNIQUE (workflow_id, sequence_number)`, `ON DELETE RESTRICT` FKs, and CHECK constraints).
- **8 additive columns on `workflows`:** `thread_id`, `lineage_id`, `graph_schema_version`, `retry_count` (default `0`), `max_retries` (default `2`), `pause_reason`, `last_error_code`, `cancel_requested_at`, plus partial unique index `uq_workflows_thread_id (WHERE thread_id IS NOT NULL)` and non-negative retry CHECK constraints.
- **`jobs` schema and job types remain UNCHANGED** (no `orchestrate_workflow` job type).
- SQLite rebuild uses `PRAGMA foreign_keys = OFF`, `PRAGMA legacy_alter_table = ON`, atomic `BEGIN IMMEDIATE ... COMMIT/ROLLBACK`, row-count verification, `PRAGMA foreign_key_check`, and `PRAGMA` restoration in `finally:`.
- `downgrade()` refuses safely if `workflow_steps` has rows or `workflows` carries orchestration metadata.
- Controlled project deletion (`project_service._count_blocking_project_references()`) now checks `workflow_steps`.

---

## 3. LangGraph Orchestration & Governance Semantics

- **Authoritative DB first, isolated checkpoint second:** Primary application DB commits inside short `BEGIN IMMEDIATE` transactions; isolated SQLite checkpoint DB (`IsolatedSqliteCheckpointer`) updates after commit. Resume always reloads authoritative DB state to reconcile stale/missing checkpoints without duplicating side effects.
- **Checkpoint hardening:** Separate SQLite file (`WAL`, `SYNCHRONOUS = FULL`, `busy_timeout = 5000`, `FOREIGN KEYS = ON`, threading `RLock`, deterministic `close()` on shutdown, lazy initialization so startup/tests never touch persistent checkpoint DB). State contains strictly JSON-safe primitives from `ALLOWED_STATE_KEYS` — zero prompts, raw dataset rows, credentials, or conversation contents.
- **Approved 14-state lifecycle:** `LEGAL_WORKFLOW_TRANSITIONS` matches `docs/architecture/HUMAN_GOVERNANCE.md:59-83`. `completed -> cancelling` and terminal transitions (`cancelled`, `published`) fail closed (`409 WORKFLOW_STATE_CONFLICT`).
- **Gate G1 & G2 preservation:**
  - Resuming after Gate G1 approval **observes** the existing atomically enqueued `execute_analytical_plan` job and **never** creates a duplicate.
  - Resuming after Gate G2 approval **never** auto-executes a transformation; explicit `POST /transformations/{id}/executions` remains mandatory.
  - Resuming without an authoritative decision from `awaiting_approval`, with a rejected decision, or with an invalidated approval fails closed (`409 STALE_APPROVAL` / `WORKFLOW_STATE_CONFLICT`).
- **Cancellation & fencing:** Queued jobs are cancelled immediately and fenced (`fencing_token += 1`). Running jobs have `fencing_token` incremented to block stale worker publication, keep `status = 'running'`, report `termination_confirmed = false`, and keep workflows honestly in `'cancelling'`.
- **Bounded retries & budget pauses:** `retry_workflow` enforces `max_retries = 2` and rejects non-retryable error codes (`STALE_APPROVAL`, `AI_BUDGET_EXCEEDED`, `POLICY_VIOLATION`, etc.). Blocked AI budgets pause starts safely (`paused`, `AI_BUDGET_EXCEEDED`) and reject resumes cleanly (`429 AI_BUDGET_EXCEEDED`) without mutating workflow state inside a rolled-back transaction.
- **10 approved API operations (`59 → 69` OpenAPI paths):**
  - `POST /api/v1/workflows/{workflow_id}/{start,pause,resume,cancel,retry}`
  - `GET /api/v1/workflows/{workflow_id}/{steps,events,progress,jobs}`
  - `POST /api/v1/jobs/{job_id}/cancel`
  - All 6 `POST` mutations enforce strict RFC 8785 JSON middleware, required `Idempotency-Key`, optimistic concurrency (`expected_row_version`), `Cache-Control: no-store`, and tenant ownership (`404` cross-tenant).

---

## 4. Exact File Inventory (`33` files: `10` new, `23` modified)

- **New (`10`):**
  - `backend/alembic/versions/20261223_0010_langgraph_workflow_foundation.py`
  - `backend/src/analystflow/ai/graph/__init__.py`
  - `backend/src/analystflow/ai/graph/state.py`
  - `backend/src/analystflow/ai/graph/checkpointer.py`
  - `backend/src/analystflow/ai/graph/workflow_graph.py`
  - `backend/src/analystflow/domain/workflow_control.py`
  - `backend/src/analystflow/services/workflow_orchestration_service.py`
  - `backend/src/analystflow/api/v1/workflows.py`
  - `backend/tests/test_workflow_orchestration_phase53.py`
  - `docs/implementation/PHASE_5_3_IMPLEMENTATION_EVIDENCE.md`
- **Modified (`23`):**
  - `THIRD_PARTY_NOTICES.md`
  - `README.md`
  - `docs/implementation/PHASE_5_2_IMPLEMENTATION_EVIDENCE.md`
  - `backend/pyproject.toml`
  - `backend/uv.lock`
  - `contracts/openapi.foundation.json` (`59 → 69` paths)
  - `backend/src/analystflow/api/dependencies.py`
  - `backend/src/analystflow/api/strict_json_middleware.py`
  - `backend/src/analystflow/api/v1/router.py`
  - `backend/src/analystflow/core/logging.py` *(added `httpx2`, `httpcore2` to WARNING-level noisy HTTP logger filter to prevent query-string leaks)*
  - `backend/src/analystflow/main.py`
  - `backend/src/analystflow/repositories/preprocessing_models.py`
  - `backend/src/analystflow/services/project_service.py`
  - `backend/tests/test_ai_persistence_phase52.py`
  - `backend/tests/test_analytical_execution_phase411.py`
  - `backend/tests/test_api_foundation.py`
  - `backend/tests/test_database.py`
  - `backend/tests/test_dataset_profiling_api.py`
  - `backend/tests/test_identity_models.py`
  - `backend/tests/test_migrations.py`
  - `backend/tests/test_project_deletion_phase415.py`
  - `backend/tests/test_storage_metadata_migrations.py`
  - `frontend/tests/api-client-and-contracts.test.ts`

---

## 5. Validation Results

| Gate | Status / Observed Output |
| --- | --- |
| Resource guards | Passed (`4.13–4.34 GB` free RAM `>= 3.0 GB`; `22.11 GB` free disk `>= 10.0 GB`) |
| `uv lock --check`, `uv pip check`, `uv run pip-audit` | Passed (`95` locked, `94` compatible, `No known vulnerabilities found`; local `analystflow-ai 0.1.0` skipped as not on PyPI) |
| `ruff check src tests alembic` | Passed (`All checks passed!`) |
| `ruff format --check src tests alembic` | Passed (`151 files already formatted`) |
| `pyright` | Passed (`0 errors, 0 warnings, 0 informations`) |
| `export_openapi.py --check` / `check_secrets.py` | Passed (`OPENAPI_CONTRACT_PARITY=ok paths=69`, `SECRET_SCAN_STATUS=clean`) |
| Full `pytest -m "not e2e" --cov=src/analystflow` | **Passed: `263 passed, 1 skipped` (`192.38s` / `3m 12s`), `89.54%` coverage (`90%` rounded), `0` warnings / `0` SQLite `ResourceWarning`s** *(after fixing 3 initial failures: `httpx2` INFO URL leak in `core/logging.py`, offline `--sql` mode handling in migration `0010`, and `ApprovalInvalidationModel` column names in `test_workflow_orchestration_phase53.py`)* |
| `pytest -m "regression and not e2e" -q` | **Passed cleanly (`164/164` in `2m 48s`, `0` warnings, `5.0s` `10k × 20` SLA intact with zero concurrent processes)** *(includes added concurrent `resume`, rollback checkpoint-isolation, pickle rejection, and `workflow_steps` downgrade refusal tests; earlier run under contention hit `5.61s` vs `5.0s` once and passed on rerun)* |
| Frontend `typecheck` & `lint` | Passed (`tsc --noEmit`, `eslint .`) |
| Frontend `vitest` | Passed (`19/19` files, `83/83` tests, `18.30s`) |
| Frontend `npm audit --json` | Passed (`0` vulnerabilities across `544` dependencies; initial chained `npm audit` exited `1` with empty output — likely transient registry hiccup) |
| Frontend `next build` | Passed (`15s`, Next.js `16.5.1` Turbopack) |
| Playwright E2E (`npm run test:e2e`, `1` worker) | Passed (`20/20` in `48.1s`) |
| `sqlite-vec` source scan & protected baselines | Passed (`0` matches in `backend/src/analystflow`; empty `git diff --name-only` across protected baselines; `git diff --check` clean) |
| Persistent local DB & checkpoint DB | Untouched (`analystflow.db` `65,536` bytes `12/08/2026 18:45:01`, rev `0003`; `checkpoints` dir does not exist) |

---

## 6. Remaining Limitations (Honest Disclosure)

- **No OS-level worker isolation or automated process-death detection (`SEC-OS-01`):** Running job cancellation increments `fencing_token` to block stale result publication, but cannot forcibly terminate an in-flight worker thread/process or automatically reschedule crashed workflows.
- **Unavoidable `sqlite-vec` transitive dependency:** Installed solely via `langgraph-checkpoint-sqlite==3.2.0`; never imported, initialized, or queried.
- **SQLite vs. PostgreSQL:** Tested/designed against isolated local SQLite databases; PostgreSQL deployment/RLS remain deferred to Phases 8–9.
- **Offline `--sql` migration downgrade limitation:** `alembic downgrade --sql` operates on a `MockConnection` and emits static `DROP TABLE workflow_steps` DDL without executing the live `SELECT COUNT(*)` refusal guards. Operators must use online `alembic downgrade` or manually confirm `workflow_steps` and `workflows` orchestration metadata are empty before running offline downgrade SQL.
- **Persistent databases untouched:** Local app DB remains at `0003_workspace_project_foundation`, and persistent checkpoint DB is untouched.
- **Hosted CI #16 & #17 raw Linux stdout logs:** Recorded as owner-reported (`CI #16`: `4/4` jobs, `5m 12s`, commit `367e044`; `CI #17`: `4/4` jobs, `5m 21s`, commit `8a17a2c`, `2026-12-28`); raw logs not inspected locally.
