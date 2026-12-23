# AnalystFlow AI — Phase 4.15 Implementation Evidence

> **Phase:** Phase 4.15 — Controlled Project Deletion & Final Phase 4 Closure
> **Date:** `2026-12-23`
> **Base Commit:** `22857652f796e2a157edd9b867bf8bc358bc0066` (`main`, clean, local/remote parity)
> **Hosted CI #11 (Owner-Reported):** Date `2026-12-23`, Commit `2285765`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `4m 16s` (raw Linux stdout logs not directly inspected locally)
> **Status:** **CLOSED (`CI #14` Verified on `19c3159`).** `CI #12` (`c78587c`) remediated in `e1207db`; `CI #13` (`e1207db`) remediated in `19c3159872514119bdded8a0ef77ce92944d571e`. **Product Owner-confirmed `AnalystFlow AI CI #14`:** Date `2026-12-23`, Commit `19c3159`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `4m 26s` (raw Linux stdout logs not directly inspected locally).

## 1. Authorized Scope & Architecture Decision

Product Owner explicitly authorized **Option B** on `2026-12-23`:
- Added minimal Alembic migration `20261223_0008_project_deletion_foundation.py` (`0007_analytical_execution_foundation → 0008_project_deletion_foundation`).
- Widened only `projects.ck_projects_valid_status` from `('draft', 'active')` to `('draft', 'active', 'deleted')` and `ProjectStatus` to `Literal["draft", "active", "deleted"]` (no extra columns, tables, or dependencies).
- Preserved persistent local database untouched at revision `0003_workspace_project_foundation` (`65,536` bytes).
- Preserved original private repository archive untouched.

### Why Migration `0008` Was Required
All `22` child tables referencing `projects.id` enforce `ON DELETE RESTRICT`, including `audit_events.project_id`. Hard-deleting a `projects` row under SQLite `PRAGMA foreign_keys = ON` cannot persist a durable `project_deleted` audit record referencing `project_id` (`IntegrityError`). Soft deletion (`status = 'deleted'`) matches Phase 4.13 `datasets.status = 'deleted'` semantics cleanly.

## 2. Requirements Implemented

- **`FR-PRJ-009` / `NFR-PRV-002` / `NFR-UX-008` / `UI-017` / `UAT-023`:**
  - `DELETE /api/v1/projects/{project_id}` (existing OpenAPI path; total remains `52` paths)
  - Authorization via `Permission.PROJECT_DELETE` and DB-backed workspace ownership (`404` across tenants)
  - Optimistic concurrency (`expected_row_version` → `409 STALE_VERSION_CONFLICT`)
  - `Idempotency-Key` replay and mismatch rejection (`409 IDEMPOTENCY_CONFLICT`)
  - `BEGIN IMMEDIATE` write-locked unit of work (`get_session_factory` dependency avoids extra idle pooled connection)
  - Fail-closed, non-cascading reference checks across all `21` operational/evidence tables referencing `projects.id` (live `datasets`, live `artifacts`, `artifact_references`, active `creation_intents`, live-dataset `dataset_versions`/`worksheet_selections`, `dataset_profiles`, `jobs`, `job_attempts`, `workflows`, `transformation_proposals`, `transformation_executions`, `approval_requests`, `approval_decisions`, `approval_invalidations`, `analytical_plans`, `plan_versions`, `plan_steps`, `tool_executions`, `analytical_results`, `validation_reports`)
  - Historical `audit_events` intentionally excluded from blocking checks so durable `project_deleted` and prior lifecycle audit records remain intact
  - **Deletion semantics reconciliation (`FR-PRJ-009`, `NFR-PRV-002`, `NFR-PRV-003`):** Previously soft-deleted `datasets` (`status='deleted'`), their `dataset_versions`/`worksheet_selections`, and unshared `artifacts` (`lifecycle_state='deleted'`) do **not** block project deletion (any unresolved prior OS unlink surfaces honestly via `cleanup_status="pending_reconciliation"`). Historical operational/evidence records (`jobs`, `job_attempts`, `dataset_profiles`, `workflows`, `transformation_proposals`, `transformation_executions`, `approval_*`, `analytical_plans`, `plan_*`, `tool_executions`, `analytical_results`, `validation_reports`) conservatively block deletion with `409 PROJECT_REFERENCED`; no force-delete or cascading purge exists. Defining authorized retention/purge schedules for projects containing historical evidence (`NFR-PRV-003`) remains required prior to hosted pilot/launch.
  - Honest `pending_reconciliation` reporting if prior `dataset_artifact_unlink_pending_reconciliation` audit events remain unresolved on the project (`released_quota_bytes=0` since eligible projects have zero live artifacts)
  - Post-deletion mutation & child-creation blocking across `ProjectRepository` (`list_for_workspace`, `get_by_id_and_workspace`, `update_with_expected_version`) and `StorageMetadataRepository.lock_project_row`

## 3. SQLite Connection-Lifecycle Defect Resolution

Investigation of the previously reported SQLite `ResourceWarning`s (without suppressing warnings) traced **all `6` warnings** to a genuine production bug in `backend/src/analystflow/services/analytical_execution_service.py`:
- Inside the fenced publication `with immediate_write_session_scope(self._session_factory) as session:` block (line `1676`), `storage_repo.get_dataset_by_id_and_scope(...)` reused a **closed** `storage_repo` variable bound to an earlier `Session` instead of constructing `StorageMetadataRepository(session)`.
- That defect checked out a fresh pooled `sqlite3.Connection` on the closed session, bypassed the `BEGIN IMMEDIATE` publication transaction, and leaked the connection until garbage collection (capable of exhausting the `pool_size=2, max_overflow=2` pool after `4` analytical executions).
- **Fix:** Added `storage_repo = StorageMetadataRepository(session)` inside the publication transaction block.
- **Verification:** AST audit across `backend/src/analystflow/services/*.py` confirmed zero other stale `*_repo` reuses. Added regression test `test_analytical_execution_closes_publication_session_no_pool_leak` executing `5` consecutive analytical plans and asserting `pool.checkedout() == 0` and zero SQLite `ResourceWarning`s.
- **Observed Result:** Non-E2E pytest warnings dropped from `6` to `1` (solely the upstream Starlette `httpx2` deprecation notice).

## 4. Migration `0008` Safety Verification

`20261223_0008_project_deletion_foundation.py` rebuilds `projects` on SQLite inside `autocommit_block()` using `PRAGMA foreign_keys = OFF`, `PRAGMA legacy_alter_table = ON`, atomic `BEGIN IMMEDIATE ... COMMIT/ROLLBACK`, row-count verification, index recreation (`ix_projects_workspace_id`, `ix_projects_workspace_created_id`), `PRAGMA foreign_key_check`, and restoration of prior PRAGMAs in `finally:`.
- `downgrade()` checks `SELECT COUNT(*) FROM projects WHERE status = 'deleted'` and raises `RuntimeError` rather than erasing historical records when deleted projects exist.
- Verified on a populated disposable SQLite DB (`0007 → 0008 → 0007 → 0008`, all child FKs still targeting `projects`, `compare_metadata == []`, `PRAGMA foreign_key_check == []`, `ON DELETE RESTRICT` intact, downgrade fails safely when deleted row exists).
- Verified PRAGMA restoration (`foreign_keys: 1 → 1`, `legacy_alter_table: 0 → 0`) and SQLite transactional DDL rollback (`DROP TABLE projects` + temp table creation fully reverted on `ROLLBACK`).

## 5. Frontend Integration

- `frontend/src/app/api/bff/v1/projects/[projectId]/route.ts`: Added `DELETE` handler enforcing UUID validation, positive-integer `expected_row_version`, `optionalIdempotencyKey: true`, bodyless `DELETE` CSRF (`Sec-Fetch-Site` / `Origin`), and `Cache-Control: no-store, max-age=0`.
- `frontend/src/types/project.ts`, `frontend/src/types/api.ts`, `frontend/src/lib/api/client.ts`: Added `"deleted"` to `ProjectStatus`, `ProjectDeleteResponse` runtime parser, and `analystFlowApi.deleteProject()`.
- `frontend/src/components/projects/project-delete-panel.tsx`: Replaced deferred notice in `ProjectDetailShell` with an accessible Danger Zone panel enforcing explicit confirmation checkbox, stable `Idempotency-Key` per `(project.id, project.row_version)`, `retry: false`, clear `PROJECT_REFERENCED` / `STALE_VERSION_CONFLICT` recovery, honest `pending_reconciliation` disclosure (pausing navigation when unresolved physical cleanup exists), scoped TanStack Query cache cancellation/removal, and navigation to `/projects` only after authoritative backend success.

## 6. Validation Evidence

All resource-intensive suites were executed sequentially:

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Backend lock & deps | `uv lock --check`, `uv pip check` | Passed (`68` packages resolved, all compatible) |
| Backend lint & format | `ruff check src tests alembic`, `ruff format --check src tests alembic` | Passed (`123` files formatted) |
| Backend typecheck | `pyright` | Passed (`0 errors, 0 warnings, 0 informations`) |
| Backend full pytest + cov (fresh final run) | `pytest -m "not e2e" --cov=src/analystflow --cov-report=term-missing` | **`211 passed, 1 skipped, 1 warning`** (Starlette `httpx2` only), **`89.83%`** coverage (`project_service.py`: `97%`, **`0` SQLite `ResourceWarning`s**, `3m 39s`) |
| Targeted re-runs | `test_project_deletion_phase415.py` + `test_contract_and_fixtures.py` | `14/14` passed (`0` SQLite `ResourceWarning`s) |
| Backend regression suite | `pytest -m "regression and not e2e" -q` | **`117 passed`**, `1 warning` (Starlette `httpx2` only), `0` SQLite `ResourceWarning`s (`3m 18s`) |
| OpenAPI contract parity | `scripts/export_openapi.py --write && --check` | `OPENAPI_CONTRACT_PARITY=ok paths=52` |
| Backend security audit | `uv run pip-audit` | `No known vulnerabilities found` |
| Frontend typecheck & lint | `npm run typecheck`, `npm run lint` | Passed |
| Frontend Vitest | `npm test` | **`17/17` files, `78/78` tests passed** |
| Frontend security audit | `npm audit` | `found 0 vulnerabilities` |
| Frontend production build | `npm run build` | Passed (Next.js `16.5.1` Turbopack) |
| Live Playwright E2E | `npm run test:e2e` (`1` worker, disposable DB at `0008`) | **`20/20` passed (`1.3m`)** — incl. `E2E-PRJ-DEL-01`, `E2E-PRJ-DEL-02`, and `1440px`/`768px`/`375px` zero-overflow checks |

## 7. Hosted CI #12 Failure Remediation (`2026-12-23`)

### Confirmed Hosted CI #12 Evidence (Commit `c78587c`)
- **Date:** `2026-12-23` · **Overall:** Failure · **Duration:** `4m 43s` · **Jobs:** `3/4` passed
- **Passing:** Backend `211 passed, 1 skipped, 1 warning` (`90%` rounded coverage), regression `117 passed`, Vitest `78/78`, secrets & OpenAPI parity, both project deletion E2E tests
- **Failed:** `frontend/tests/e2e/analytical-workflow.e2e.spec.ts` — **`E2E-ANA-03` line `187`** (`STALE_VERSION_CONFLICT: Analytical plan row_version mismatch; reload latest plan state.`) showing `Editing Revisable Plan (based on immutable v1, row_version v1)` on a plan already in `pending_review`.

### Root Cause
1. **Primary (`E2E-ANA-03` — CI #12 failure):** `create_g1_review_request` transitions `plan.row_version` `1 → 2` (`pending_review`). `submitG1Mutation.onSuccess` in `frontend/src/components/analytical/analytical-workspace.tsx` emitted `"Submitted Gate G1 review request"` synchronously **before** the authoritative plan refresh completed, and `Revise Active Plan` remained enabled to capture stale cached `row_version=1`.
2. **Secondary (caught during local 3-run verification, `E2E-ANA-01`):** When returning to `/projects/{id}/analysis` right as execution completes, an earlier `resultsQuery` GET returning `[]` never refetched once `executionsQuery` reported `succeeded` (`hasActiveRun` already `false`).

### Exact Remediation (Zero Backend / Migration / Governance Changes)
- **`frontend/src/components/analytical/analytical-workspace.tsx`:**
  - Added `syncAuthoritativePlanState()` using explicit `queryClient.fetchQuery(..., { staleTime: 0 })` for plan list, active plan detail, and immutable versions plus active invalidation of approvals/workflows (avoiding the observer-mount `refetchQueries` cancellation race seen during local verification).
  - Kept `isSyncingPlan` / `isPlanSyncBusy` active until authoritative refresh settles; disabled `Revise Active Plan` and `Submit for Gate G1 Review` (and guarded inside `startRevision()`) whenever a mutation/refresh is pending or failed (`planSyncError`).
  - Emits `"Submitted Gate G1 review request"` / `"Created immutable revision v{n}"` **only after** authoritative refresh succeeds; failed refresh surfaces a `role="alert"` **Sync Error** banner with explicit `Reload Latest Plan`.
  - Clearly distinguishes `Immutable v{n}` from `row_version {r}`; never silently rebases open revisions or auto-retries `409 STALE_VERSION_CONFLICT`.
  - Added `userId:workspaceId:projectId` scope reset & stale-scope mutation guards.
  - Added a one-shot terminal-execution invalidation effect (`succeeded`/`failed`) so `results`, `workflows`, and `analyticalPlans` refresh cleanly when an earlier `results` GET raced ahead of completion.
- **`frontend/tests/analytical-plan-sync.test.tsx` (new, `4` deterministic tests):**
  1. Holds post-G1 `GET /analytical-plans/{id}` behind a deferred promise; asserts `Revise Active Plan` is disabled (`Syncing Plan…`), confirmation is withheld, and once `row_version=2` arrives, `v2` is saved with `expected_row_version=2` and `v1` displays `superseded (non-executable)`.
  2. Fails post-G1 refresh (`500`); asserts **Sync Error** banner + disabled `Revise Active Plan` until **`Reload Latest Plan`** succeeds, with **`g1PostCalls === 1`** (zero accidental mutation resubmission).
  3. Reproduces the terminal execution/results race (initial empty `results` GET followed by `succeeded` execution); asserts `results` refetches once (`resultsCallsForWorkflow === 2`, no loop), displays `pending_gate`, and clears cleanly when switching project scope.
  4. Verifies genuine `409 STALE_VERSION_CONFLICT` is not auto-retried (`revisionCalls === 1`), retains **`Reload Latest Plan`**, and clears open revision/conflict state on identity/workspace/project scope change.

### Local Remediation Validation
- Backend: `uv lock --check`, `uv pip check`, `ruff check`, `ruff format --check`, `pyright` (`0` errors/warnings), `pip-audit` (`0` vulnerabilities), full `pytest -m "not e2e" --cov=src/analystflow` (**`211 passed, 1 skipped, 2 warnings`**, **`89.83%`** cov, **`0` SQLite `ResourceWarning`s**), explicit regression suite (**`117 passed`**, `0` SQLite `ResourceWarning`s).
  - **Pydantic Warning Investigation (not suppressed):** Full pytest logged one `UnsupportedFieldAttributeWarning` (`alias='project_id'`, `pydantic/_internal/_generate_schema.py:2422`) during `test_foundation_integration.py::test_cursor_pagination_stability_and_concurrent_update_conflict`. Code search confirmed zero `Field(alias="project_id")` declarations in `backend/src/`. The warning did not reproduce when running `test_foundation_integration.py` alone, `test_api_foundation.py` + `test_foundation_integration.py` together, or `create_app().openapi()` directly. Consistent with intermittent FastAPI/Pydantic internal schema-wrapping of path parameters; left unsuppressed for transparency.
- Frontend: `typecheck`, `lint`, `npm audit` (`0` vulnerabilities), `next build`, Vitest (**`18/18` files, `82/82` tests** — re-run cleanly after adding the terminal execution/results sync regression test; no application code changed after `next build` and E2E runs).
- Live Playwright E2E (`1` worker, disposable DB at `0008`, `3` consecutive full runs):
  - **Run 1:** `20/20` passed (`1.2m`)
  - **Run 2:** `20/20` passed (`1.3m`)
  - **Run 3:** `20/20` passed (`58.4s`)

## 8. Hosted CI #13 Targeted Remediation (`2026-12-23`)

### Confirmed Hosted CI #13 Evidence (Commit `e1207db`)
- **Date:** `2026-12-23` · **Commit:** `e1207db` · **Duration:** `5m 14s` · **Jobs:** `3/4` passed
- **Passing:** Backend `211 passed` (`90%` rounded coverage), regression `117 passed`, Vitest `82/82`
- **Failed:** `frontend/tests/e2e/analytical-workflow.e2e.spec.ts` — **`E2E-ANA-03` line `209`** (earlier immutable revision V2 failure resolved; V1 `superseded (non-executable)`, V2 `pending_review` `row_version 4`, workflow `awaiting_approval`, `0` tool executions, `0` analytical results)

### Confirmed Root Cause (E2E Selector & Synchronization Defect — No Backend Bug)
- In `E2E-ANA-03`, lines `201–205` used globally scoped `.first()` selectors on `/reviews` (`getByRole("checkbox").first()`, `getByRole("button", { name: /record g1 decision/i }).first()`, and `getByText("approved").first()`).
- Because `E2E-ANA-01` already created an `approved` G1 request in the shared disposable E2E database, `getByText("approved").first()` matched immediately **before** V2's decision `POST` completed, causing Playwright to navigate back to `/projects/{id}/analysis` prematurely and abort/race the approval submission.
- Audit across all G1/G2 E2E specs found the same pattern in `E2E-ANA-01`, `E2E-ANA-02`, `E2E-PRE-01/02`, and `E2E-LIF-02`.

### Exact Remediation (Zero Backend / Migration / Governance Changes)
- **`frontend/src/components/preprocessing/g2-approval-panel.tsx`:** Added stable, accessible card identity attributes (`aria-label`, `data-approval-request-id`, `data-project-id`, `data-target-id`, `data-gate`, `data-status`) on `<Card>`.
- **`frontend/tests/e2e/analytical-workflow.e2e.spec.ts` (`E2E-ANA-01/02/03`):** Captures exact `approval_request_id` and `target_id` (`plan_version_id`) from `POST /review-requests`, scopes all interactions strictly to that card, registers `waitForResponse` before clicking approval/rejection, asserts `201` + matching `approval_request_id`/`decision`, and verifies authoritative persisted approval (`GET /approval-requests/{id}`) plus execution enqueue (`v1Count: 0, v2Count: 1`) **before** navigating back to Analysis.
- **`frontend/tests/e2e/preprocessing-workflow.e2e.spec.ts` & `frontend/tests/e2e/dataset-lifecycle.e2e.spec.ts`:** Scoped `E2E-PRE-01/02` and `E2E-LIF-02` approval assertions to the project's exact `G2` card (`data-project-id`, `data-gate`, `data-status`) and awaited decision POST completion.
- **`frontend/tests/review-center-scoping.test.tsx` (new, `1` deterministic test):** Renders an unrelated already-approved G1 request, a superseded V1 request, and the intended pending V2 request (with a delayed decision POST); verifies only V2 accepts approval, V2 stays `pending` while in flight despite the unrelated `approved` card, V1 stays `superseded`, and the POST targets only V2's ID/hash/row_version.

### Local Remediation Validation
- Frontend: `typecheck`, `lint`, `npm audit` (`0` vulnerabilities), `next build`, Vitest (**`19/19` files, `83/83` tests**).
- Targeted Playwright: `E2E-ANA-03` (**`1/1`, `5.7s`**), `analytical-workflow.e2e.spec.ts` (**`3/3`, `12.1s`**).
- Full Playwright E2E (`1` worker, disposable DB at `0008`, `3` consecutive runs):
  - **Run 1:** `20/20` passed (`53.4s`)
  - **Run 2:** `20/20` passed (`50.1s`)
  - **Run 3:** `20/20` passed (`47.0s`)
- Backend: No backend code changed since `e1207db` (verified passing in CI #13 and local `211 passed, 1 skipped, 89.83% cov, 117 regression passed, 0 SQLite ResourceWarnings`); static checks, OpenAPI parity, and secret scan re-verified locally.
- Note: No separate Linux environment is installed locally (Docker/WSL not introduced per resource constraints).

## 9. Known Limitations & Later-Phase Assignments

Unchanged approved later-phase scope remains honestly deferred (not misclassified as complete):
- **Retention/purge policy for projects with historical operational records (`NFR-PRV-003`):** Projects that contain historical `jobs`, `dataset_profiles`, `workflows`, `transformation_*`, `approval_*`, `analytical_plans`, `tool_executions`, `analytical_results`, or `validation_reports` intentionally fail closed (`409 PROJECT_REFERENCED`); no force-delete or cascading purge is implemented. Scheduled retention/deletion schedules remain required prior to hosted pilot/launch.
- Automated background sweeper for deferred post-commit OS unlinks (Phase 8 operational reconciliation)
- OS-level worker isolation (`SEC-OS-01`: cgroups / Job Objects, Phase 8)
- Job cancellation (`FR-WFL-009`), automatic bounded retries (`FR-WFL-008`), checkpointed crash-restart rescheduling (`FR-WFL-006`), AI planning/LangGraph/privacy & budget gateways (Phase 5)
- `32` `Conditional V1` tools (disabled, Phase 6 if authorized)
- Gate G3 insights, interactive Plotly charts, reports, Analysis Passports, Gate G4 (Phase 7)
- Hosted PostgreSQL + RLS, OIDC/Auth0, object storage, encryption at rest, backup/restore drills (Phases 8–9)
- Deferred decorative Phase A UX workstream (`FRONTEND_EXPERIENCE_WORKSTREAM.md`)
- Note: `.github/workflows/ci.yml` remains untouched; Phase 4 closed in hosted `CI #14` (`2026-12-23`, `19c3159`, `4/4` jobs, `4m 26s`).
