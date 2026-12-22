# AnalystFlow AI — Phase 4.15 Implementation Evidence

> **Phase:** Phase 4.15 — Controlled Project Deletion & Final Phase 4 Closure
> **Date:** `2026-12-23`
> **Base Commit:** `22857652f796e2a157edd9b867bf8bc358bc0066` (`main`, clean, local/remote parity)
> **Hosted CI #11 (Owner-Reported):** Date `2026-12-23`, Commit `2285765`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `4m 16s` (raw Linux stdout logs not directly inspected locally)
> **Status:** Locally complete and verified — ready for commit/push, awaiting manual hosted `AnalystFlow AI CI #12` verification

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

## 7. Known Limitations & Later-Phase Assignments

Unchanged approved later-phase scope remains honestly deferred (not misclassified as complete):
- **Retention/purge policy for projects with historical operational records (`NFR-PRV-003`):** Projects that contain historical `jobs`, `dataset_profiles`, `workflows`, `transformation_*`, `approval_*`, `analytical_plans`, `tool_executions`, `analytical_results`, or `validation_reports` intentionally fail closed (`409 PROJECT_REFERENCED`); no force-delete or cascading purge is implemented. Scheduled retention/deletion schedules remain required prior to hosted pilot/launch.
- Automated background sweeper for deferred post-commit OS unlinks (Phase 8 operational reconciliation)
- OS-level worker isolation (`SEC-OS-01`: cgroups / Job Objects, Phase 8)
- Job cancellation (`FR-WFL-009`), automatic bounded retries (`FR-WFL-008`), checkpointed crash-restart rescheduling (`FR-WFL-006`), AI planning/LangGraph/privacy & budget gateways (Phase 5)
- `32` `Conditional V1` tools (disabled, Phase 6 if authorized)
- Gate G3 insights, interactive Plotly charts, reports, Analysis Passports, Gate G4 (Phase 7)
- Hosted PostgreSQL + RLS, OIDC/Auth0, object storage, encryption at rest, backup/restore drills (Phases 8–9)
- Deferred decorative Phase A UX workstream (`FRONTEND_EXPERIENCE_WORKSTREAM.md`)
- Note: `.github/workflows/ci.yml` remains untouched; `CI #12` has not yet been run.
