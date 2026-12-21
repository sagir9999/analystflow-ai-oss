# AnalystFlow AI — Phase 4.3 Implementation Evidence

> **Status:** **Phase 4.3 durable storage metadata, reconciliation, and cross-process quota implementation closed for Phase 4.4 progression on `2026-12-16` (committed at *private-archive Phase 4.3 checkpoint*; Product Owner-reported overall `AnalystFlow AI CI #2` workflow success on `ubuntu-latest`, supplemented locally by OS multi-process quota testing)**
> **Baseline Preservation Notice:** All `21` committed Phase 1/2 baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), root `AGENTS.md`, and Phase 3 closure documents remain byte-identical. Deferred Phase A frontend work remains unstarted.
> **Preceding Checkpoint:** Phase 4.2 (*private-archive Phase 4.2 checkpoint*, `AnalystFlow AI CI #1` reported passing on `ubuntu-latest` with Node.js 20 workflow deprecation upgrades registered as deferred maintenance).

---

## 1. Phase 4.3 Schema & Alembic Revision (`0004_storage_metadata_foundation`)

Revision `0004_storage_metadata_foundation` upgrades sequentially from `0003_workspace_project_foundation`, preserves existing `users`, `user_identities`, `workspaces`, and `projects` records, passes `alembic.autogenerate.compare_metadata()` with zero diffs (`[]`), enforces SQLite `PRAGMA foreign_keys = ON` (`ondelete="RESTRICT"`), and cleanly supports `0004 -> 0003` downgrade:

| Table | Purpose | Key Constraints & Separation |
|---|---|---|
| `artifacts` | Durable catalog mapping verified physical `storage_key` objects to DB availability state | Check constraints: `size_bytes >= 0`, `length(sha256) = 64`, `category IN (...)`, `lifecycle_state IN ('finalized', 'available', 'orphaned', 'deleted')`, and `lifecycle_state != 'available' OR available_at IS NOT NULL`; workspace/project FKs (`RESTRICT`), unique `storage_key` |
| `datasets` | Project-owned logical dataset entity referencing immutable `V0` original artifact (`original_artifact_id`) | Check constraints: `source_format IN ('csv', 'xlsx')`, `status IN ('pending', 'active', 'error', 'deleted')`, `row_version >= 1`; unique `original_artifact_id` FK |
| `worksheet_selections` | Selected XLSX sheet index/name, header row rules, and parser summary separating `V0` workbook from parsed `V1` version | `sheet_index >= 0`, `header_row_index >= 0`, strict `dataset_id`, `workspace_id`, `project_id` FKs (`RESTRICT`) |
| `dataset_versions` | Immutable `V1+` tabular version lineage (`parent_version_id`, `worksheet_selection_id`, `artifact_id`, `is_restoration`) | `version_number >= 1`, `row_count >= 0`, `column_count >= 0`, unique `(dataset_id, version_number)`; restoration creates a new logical version pointing to existing immutable bytes |
| `creation_intents` | Write-ahead coordination & cross-process quota lease ledger (`reserved -> staging -> verified -> finalized -> committed/reconciled | aborted | orphaned`) | `reserved_bytes >= 0`, `pool IN ('staging', 'temp', 'permanent')`, unique `target_storage_key` & `staging_id`, indexed `(workspace_id, project_id, state)` and `(state, lease_expires_at)` |
| `artifact_references` | Workspace-scoped logical owner reference tracking preventing premature physical deletion (`dataset_original`, `dataset_version`, `result`, `chart`, `report`, `passport`, `restoration`) | Unique `(artifact_id, owner_type, owner_entity_id)`; workspace & project FKs (`RESTRICT`); zero cross-tenant deduplication |

---

## 2. Implemented Backend Architecture & Modules

| Module | Responsibility |
|---|---|
| [storage_models.py](../../backend/src/analystflow/repositories/storage_models.py) | SQLAlchemy 2.x ORM definitions registered into `Base.metadata` and imported by `backend/alembic/env.py` |
| [20261216_0004_storage_metadata_foundation.py](../../backend/alembic/versions/20261216_0004_storage_metadata_foundation.py) | Sequential Alembic schema migration and reverse-dependency downgrade (`0004` <-> `0003`) |
| [storage_metadata.py](../../backend/src/analystflow/domain/storage_metadata.py) | Strict Pydantic contracts (`extra="forbid"`, `frozen=True`), lifecycle/intent enums, and `ArtifactRead` `AVAILABLE` invariant validator requiring `available_at` |
| [storage_metadata_repository.py](../../backend/src/analystflow/repositories/storage_metadata_repository.py) | Tenant/project-scoped queries, `with_for_update()` project row locking, DB byte sums (`artifacts` + active `creation_intents`), and reference counting |
| [storage_lifecycle_service.py](../../backend/src/analystflow/services/storage_lifecycle_service.py) | End-to-end orchestration coordinating `AuthorizationPolicy`, `LocalFilesystemStorageAdapter`, `immediate_write_session_scope`, `AVAILABLE` DB commits, worksheet/version/restoration lineage, `reconcile_incomplete_intents()`, and `delete_artifact_if_unreferenced()` |
| [session.py](../../backend/src/analystflow/infrastructure/database/session.py) | Added `immediate_write_session_scope` issuing `BEGIN IMMEDIATE` on SQLite connections before quota read-then-write checks to prevent WAL read-snapshot upgrade races |
| [errors.py](../../backend/src/analystflow/core/errors.py), [identity.py](../../backend/src/analystflow/domain/identity.py), [local_adapter.py](../../backend/src/analystflow/storage/local_adapter.py) | Added `WorkflowStateConflictError` (`409`), allowlisted dataset/artifact `Permission` members, and controlled adapter helpers (`cleanup_staging_by_id`, `unlink_verified_unreferenced_finalized`) while preserving `StoragePort.controlled_delete` safety |

---

## 3. Lifecycle Transitions, Cross-Process Quotas & Crash Recovery Behavior

1. **Physical vs. Logical Separation (`FINALIZED` != `AVAILABLE`):**
   - `LocalFilesystemStorageAdapter.finalize_staged` publishes immutable bytes only in `StorageState.FINALIZED`; database application queries (`list_available_artifacts`) do not see un-committed files until `StorageLifecycleService.commit_intent_available` / `persist_original_dataset_metadata` / `commit_dataset_version_metadata` atomically writes `artifacts (lifecycle_state='available', available_at=UTC)` + `artifact_references` and closes the `creation_intent` to `reconciled`.
2. **Cross-Process Quota Serialization Architecture & Test Scope (`BEGIN IMMEDIATE`):**
   - `reserve_creation_intent` acquires SQLite `BEGIN IMMEDIATE` (and `SELECT ... FOR UPDATE` on `projects` for PostgreSQL readiness), sums committed `artifacts` bytes + active `creation_intents` bytes across `project_storage_quota_bytes`, `temporary_storage_budget_bytes`, `runtime_soft_quota_bytes`, and `runtime_hard_quota_bytes`, plus adapter disk headroom (`min_free_disk_bytes`) before committing the reservation lease.
   - **Verified Scope & OS Multi-Process Closure:** `test_cross_process_concurrent_quota_reservation_via_independent_engines` exercises two independent SQLAlchemy `Engine` / `sessionmaker` connection pools (backed by two separate `LocalFilesystemStorageAdapter` instances with no shared adapter `threading.Lock`) racing across concurrent threads via `threading.Barrier(2)` against one SQLite database file (`0` `SQLITE_BUSY` errors, `1` succeeds, `1` fails with `StorageQuotaExceededError`). During Phase 4.3 closure, `test_true_os_multiprocess_quota_contention` additionally verified two separate OS child Python processes (`subprocess.Popen` with distinct `os.getpid()` values) racing against the same SQLite database and runtime directory (`0` `SQLITE_BUSY` errors, `1` reserves `300` bytes cleanly, `1` raises `StorageQuotaExceededError`).
3. **Crash Recovery & Reconciliation (`reconcile_incomplete_intents`):**
   - **Pre-finalization crashes (`reserved`, `staging`, `verified`):** unlinks any leftover `.stage` file inside `staging/{ws}/{proj}/` and marks intent `aborted` (`reserved_bytes = 0`).
   - **Post-finalization pre-DB-commit crash (`finalized` without `artifacts` row):** unlinks ONLY the unreferenced orphaned physical file and marks intent `orphaned` (`reserved_bytes = 0`), leaving sibling committed `AVAILABLE` datasets and originals untouched.
   - **Post-DB-commit partial crash (`finalized` with committed `artifacts` row):** preserves physical bytes and `artifact_references` untouched and closes the intent to `reconciled`.
4. **Reference-Aware Deletion & Tenant Isolation:**
   - `delete_artifact_if_unreferenced` rejects deletion (`StorageCleanupError`) whenever `artifact_references`, `datasets.original_artifact_id`, or `dataset_versions.artifact_id` reference the artifact, succeeding only when reference counts equal `0`. Cross-tenant access to projects, datasets, intents, and artifacts fails closed via concealed `ResourceNotFoundError` (`404`) and active user/workspace checks (`403`).

---

## 4. Verification Summary & Remaining Open Obligations

- **Backend Checks Executed Locally:** `ruff format --check .`, `ruff check . ../scripts`, `pyright` (`0 errors`), `uv lock --check`, `uv pip check`, `pip-audit --skip-editable` (`No known vulnerabilities found`), `export_openapi.py --check` (`7` paths unchanged), `check_secrets.py` (`clean`), `pytest -q -m regression` (passed), and `pytest -v -m "not e2e" --cov=src/analystflow` (**`140 passed, 1 skipped`**, **`91.64%`** coverage against `80%` threshold; single skip is `test_posix_symlink_escape_rejected` on Windows without Developer Mode symlink privilege, added explicitly to run on `ubuntu-latest` CI).
- **Persistent Development Database Preserved:** `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` was kept untouched at `0003_workspace_project_foundation` (`users=1`, `workspaces=1`, `projects=0`) during this pre-checkpoint review increment; automated `0004` migration and storage lifecycle tests executed exclusively against isolated temporary SQLite databases.
- **Hosted CI #2 Evidence (`AnalystFlow AI CI #2` — Product Owner-Reported Overall Status Only):**
  - Workflow / Branch / Commit: `AnalystFlow AI CI #2` on `main` at *private-archive Phase 4.3 checkpoint*
  - Overall Outcome / Duration: `Success` (`2m 22s`), all `4` CI jobs passed; the committed workflow on `ubuntu-latest` included `test_posix_symlink_escape_rejected`.
  - **Verification Boundary:** Individual per-test stdout lines from Run #2 (`test_posix_symlink_escape_rejected PASSED`) were **not directly inspected locally** (`gh` CLI unavailable; unauthenticated GitHub Actions API returned `404`). Overall CI workflow success is recorded distinctly from individually inspected per-test Linux log verification, which remains unverified from raw CI logs on this host.
- **Explicit Out-of-Scope Boundaries Preserved:** Hosted PostgreSQL compatibility tests and `SEC-OS-01` OS sandbox containers/Job Objects remain open downstream obligations (while `PHASE_4_4` dataset upload & tabular ingestion proceeds separately).
