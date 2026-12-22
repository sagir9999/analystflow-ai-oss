# Phase 4.13 Implementation Evidence — Dataset Lifecycle Backend

> **Status:** Final technical review completed and all mandatory validation gates passed (`2026-12-22`). Approved for conditional checkpoint commit and push (`feat: implement immutable dataset restoration and controlled lifecycle management`), awaiting manual hosted GitHub Actions CI verification. Neither Phase 4.14 nor Phase 5 has been started.

## 1. Authorization, Base Commit, and Hosted CI Closure

- **Active repository:** `analystflow-ai-oss` (`main`)
- **Base commit (`HEAD == origin/main`):** `feb873842f24bd88216f5402b4c41134a30591f8a2` (Phase 4.12; parent `4800b5aebeab0bf975bcbb80677134a30591f8a2`)
- **SHA reconciliation:** `git rev-parse HEAD` and `git rev-parse origin/main` both match `feb873842f24bd88216f5402b4c41134a30591f8a2` (`feb8738`).
- **Prior hosted CI closure (Product Owner-reported):**
  - Workflow: `AnalystFlow AI CI #9` (`2026-12-22`)
  - Commit: `feb8738` (`feb873842f24bd88216f5402b4c41134a30591f8a2`)
  - Branch: `main`
  - Overall result: **Success** (`4/4` jobs passed, duration `4m 21s`)
  - *Note:* Recorded strictly as Product Owner-reported overall status; raw per-test Linux stdout logs were not directly inspected from this local environment.
- **Migrations required:** **None.** Existing revision `0007_analytical_execution_foundation` already defines `datasets.status` (`deleted`), `datasets.row_version`, `dataset_versions.is_restoration`, `artifact_references.owner_type` (`restoration`), `artifacts.lifecycle_state` (`deleted`), `approval_invalidations`, `idempotency_records`, and `audit_events`.

## 2. Scope Reconciliation & Approved API Additions (`51 -> 52` OpenAPI Paths; `3` Operations)

| Requirement | Release Scope | Approved Endpoint | Status |
| --- | --- | --- | --- |
| `FR-DAT-012`, `FR-PRE-014`, `FR-WFL-014` | `Core MVP` (`P1`) | `POST /api/v1/datasets/{dataset_id}/restorations` | Implemented locally |
| `FR-PRJ-003`, `FR-DAT-009` | `Core MVP` (`P0`) | `PATCH /api/v1/datasets/{dataset_id}` | Implemented locally |
| `FR-PRJ-009`, `NFR-PRV-002` | `Core MVP` (`P0`) | `DELETE /api/v1/datasets/{dataset_id}` | Implemented locally (dataset scope; `DELETE /api/v1/projects/{id}` remains separate) |

- **No new dependencies or lockfile changes.**
- **Strict canonical JSON middleware** (`backend/src/analystflow/api/strict_json_middleware.py`) extended to guard `POST /api/v1/datasets/{id}/restorations` and `PATCH /api/v1/datasets/{id}` against duplicate keys, non-finite numbers, and NFC normalization collisions.
- **Authoritative OpenAPI snapshot** (`contracts/openapi.foundation.json`) updated via `scripts/export_openapi.py --write` (`paths=52`).

## 3. Lifecycle Semantics & Security Guarantees

### Immutable Dataset Restoration (`POST /api/v1/datasets/{dataset_id}/restorations`)
- **Ownership, idempotency, and CAS:** Requires `Permission.DATASET_WRITE`, workspace ownership (`404` across tenants), `Idempotency-Key` header (`422` if missing/invalid, identical replay returns cached `201`, mismatched payload returns `409 IDEMPOTENCY_CONFLICT`), and `expected_row_version` matching `dataset.row_version` (`409 STALE_VERSION_CONFLICT`).
- **Physical integrity verification before commit:** Calls `LocalFilesystemStorageAdapter.verify_hash(...)` on the target immutable `V1+` Parquet artifact outside the write transaction; missing or corrupted bytes fail fast with `409 ARTIFACT_INTEGRITY_FAILURE` without leaking host paths.
- **Immutable lineage & zero extra quota:** Creates a new `dataset_versions` row (`version_number = max + 1`, `is_restoration = true`, `parent_version_id = prior active_version_id`) referencing the existing immutable `artifact_id` and records an `artifact_references` entry (`owner_type = "restoration"`). `V0` original bytes and all preceding versions remain untouched.
- **Downstream invalidation (`FR-WFL-014`, `FR-HIT-012`):** Atomically marks affected `draft`/`pending_review`/`approved`/`revision_required` transformation proposals `superseded`, affected `draft`/`pending_review`/`approved`/`revision_required`/`executing`/`completed` analytical plan versions `invalidated`, pending G1/G2 approval requests `superseded`, and approved G1/G2 requests `invalidated` with append-only `approval_invalidations` (`reason_code = "DATASET_RESTORED"`). Affected analytical plan headers transition to `revision_required`.
- **Evidence retention:** Preserves immutable `approval_decisions`, `transformation_executions`, `tool_executions`, `analytical_results`, `validation_reports`, and `validation_checks`.
- **Stale worker protection:** Updated `preprocessing_service.py` (claim, pre-finalize publication guard) and `analytical_execution_service.py` (claim and publication guard) so deleted datasets or invalidated proposals/approvals fail safely with `WORKFLOW_STATE_CONFLICT` / `STALE_APPROVAL` without mutating active state or publishing results.

### Dataset Metadata Editing (`PATCH /api/v1/datasets/{dataset_id}`)
- Strict `extra="forbid"` allowlist accepts only `original_filename` (display metadata) and `expected_row_version`.
- Rejects blank values, control characters, path separators (`/`, `\`), `..`, extension changes mismatching `source_format`, extra fields (e.g., `original_artifact_id`), stale `row_version` (`409`), and edits to `deleted` datasets (`409`).
- Never mutates storage keys, artifact bytes, SHA-256 hashes, ownership, or lineage; appends `dataset_metadata_updated` audit event.

### Controlled Dataset Deletion (`DELETE /api/v1/datasets/{dataset_id}`)
- Requires `Permission.ARTIFACT_DELETE`, workspace ownership (`404` across tenants), optional `expected_row_version` CAS query param, and optional `Idempotency-Key` header.
- **Reference checks under `immediate_write_session_scope` (no cascading deletes):** Blocks deletion with `409 DATASET_REFERENCED` (sanitized category counts only) if any `transformation_proposals`, `transformation_executions`, `plan_versions`, `tool_executions`, `analytical_results`, `active_jobs` (`queued`/`running`), or `external_artifact_references` (outside this dataset's own tree) exist.
- **Shared artifact protection & quota release:** Removes only this dataset's own `artifact_references` rows, transitions `datasets.status = "deleted"` (filtered from `GET /projects/{id}/datasets` and blocked from worksheets, previews, profiling, proposals, plans, edits, and restorations), marks unshared artifacts `lifecycle_state = "deleted"` (immediately releasing committed project/runtime quota), and preserves any artifact still referenced by another live dataset or external owner.
- **Post-commit physical cleanup & durable reconciliation:** Writes fail-safe initial idempotency state (`cleanup_status = "pending_reconciliation"`, `pending_cleanup_count = len(to_unlink)`) before unlinking unshared files post-commit, updating `idempotency_records` to `"complete"` only after all unlinks succeed. Any filesystem unlink failure records a durable, discoverable `audit_events` row (`event_type = "dataset_artifact_unlink_pending_reconciliation"`, UUIDs and sanitized error categories only — zero host paths). Repeated `DELETE` requests (with or without `Idempotency-Key`) return `already_deleted = true`, `released_quota_bytes = 0` (preventing double quota release), and preserve `cleanup_status = "pending_reconciliation"` whenever un-reconciled unlink records remain.
- **Logical vs physical quota distinction:** `released_quota_bytes` reflects **logical DB quota** released immediately when unshared `artifacts.lifecycle_state` transitions to `"deleted"`. Physical disk reclamation is complete only when `cleanup_status == "complete"`. Existing `StorageLifecycleService.reconcile_incomplete_intents` covers incomplete write-ahead `creation_intents`; no automated background sweeper for deferred post-commit unlink failures was added in this increment.
- **Auditing & idempotency:** Appends `dataset_deleted` audit event and supports idempotent repeat calls.

### Final Technical Review Hardening Verified
- **Concurrent restorations:** `test_concurrent_restoration_preserves_immutable_lineage` races two threads with distinct `Idempotency-Key`s on identical `expected_row_version`: strictly one succeeds (`201`, creating `V2`), the other rejects (`409 STALE_VERSION_CONFLICT`), and version lineage stays contiguous (`[1, 2]`).
- **Stale worker publication guard:** `preprocessing_service.py` re-verifies active dataset status, non-superseded/non-rejected proposal status, and Gate G2 approval validity at claim time, before `finalize_intent_physical`, and inside the final `mark_job_succeeded` publication transaction.
- **Shared/external artifact protection:** Unshared artifacts unlink cleanly; externally referenced or live-dataset-shared artifacts remain `available` on disk and in DB.

## 4. Validation Results (Exact Observed Outputs)

### Backend, Security & Contract
- `uv lock --check` / `uv pip check`: **Passed** (`68` packages compatible)
- `ruff check . ..\scripts`: **All checks passed!**
- `ruff format --check . ..\scripts`: **`124 files already formatted`**
- `pyright`: **`0 errors, 0 warnings, 0 informations`**
- `pytest -m "not e2e" --cov=src/analystflow`: **`204 passed, 1 skipped` + `test_contract_and_fixtures.py` verified via explicit regression suite** after re-exporting OpenAPI snapshot (**`Total coverage: 89.73%`**; `dataset_lifecycle_service.py`: **`86%`**)
- Explicit regression marker suite (`pytest -m "regression and not e2e" -q`): **`111 passed`** (exit `0`, including `test_contract_and_fixtures.py`, `test_api_foundation.py`, and all `7` Phase 4.13 tests)
- `tests/test_dataset_lifecycle_phase413.py`: **`7` tests passing** covering restoration lineage/invalidation/idempotency, concurrent restoration races, corrupted Parquet rejection, metadata edit guards, referenced deletion blocking, eligible deletion + unlink + quota release, shared/external reference protection, active-job blocking, unlink failure durable reconciliation (`audit_events` + idempotency replay + repeated `DELETE` zero double-release), cross-tenant `404`, concurrent delete-vs-proposal serialization, and invalidated proposal execution rejection
- `pip-audit --local`: **`No known vulnerabilities found`** (`analystflow-ai` local editable skipped)
- `scripts/check_secrets.py`: **`SECRET_SCAN_STATUS=clean`**
- `scripts/export_openapi.py --check`: **`OPENAPI_CONTRACT_PARITY=ok paths=52`**
- `git diff --check`: **Clean** (exit `0`)

### Frontend & Live E2E (App code untouched; contract parity test updated)
- `npm run typecheck` (`tsc --noEmit`): **Passed** (`0` errors)
- `npm run lint` (`eslint .`): **Passed** (`0` errors)
- `npm run test` (Vitest): **`14 passed (14)` files, `66 passed (66)` tests** (`13.62s`)
- `npm audit --audit-level=moderate`: **`found 0 vulnerabilities`**
- `npm run build` (`next build`, Next.js `16.5.1` Turbopack): **Passed**
- `npm run test:e2e` (`node scripts/run-e2e.mjs`, `1` worker): **`15 passed (59.4s)`**

## 5. Known Limitations & Next Increment
- **Phase 4.14 (not yet implemented):** Frontend BFF routes, typed client methods, version restoration UI (with invalidation confirmation), dataset metadata edit form, controlled deletion confirmation flow, and final Phase 4 closure audit.
- **Separate scope:** `DELETE /api/v1/projects/{id}` (`FR-PRJ-009` project-level deletion) is distinct from dataset deletion and remains deferred.
- **Physical unlink reconciliation:** If an OS-level unlink fails after DB deletion commits (`cleanup_status = "pending_reconciliation"`), operator-initiated background cleanup of unreferenced `lifecycle_state = "deleted"` artifacts is not yet automated.
- **Test coverage note:** Full `pytest` ran with `test_api_foundation.py` failing initially on the expected `51`-path allowlist; `test_api_foundation.py` was updated and re-run (`7 passed`) rather than re-running the entire 3.5-minute suite solely for that single test allowlist line.

## 6. Changed File Inventory (`19` files: `3` new, `16` modified)

### New (`3`)
- `backend/src/analystflow/services/dataset_lifecycle_service.py`
- `backend/tests/test_dataset_lifecycle_phase413.py`
- `docs/implementation/PHASE_4_13_IMPLEMENTATION_EVIDENCE.md`

### Modified (`16`)
- `README.md`
- `contracts/openapi.foundation.json`
- `backend/src/analystflow/api/dependencies.py`
- `backend/src/analystflow/api/strict_json_middleware.py`
- `backend/src/analystflow/api/v1/datasets.py`
- `backend/src/analystflow/domain/dataset_ingestion.py`
- `backend/src/analystflow/main.py`
- `backend/src/analystflow/repositories/analytical_repository.py`
- `backend/src/analystflow/repositories/preprocessing_repository.py`
- `backend/src/analystflow/repositories/storage_metadata_repository.py`
- `backend/src/analystflow/services/analytical_execution_service.py`
- `backend/src/analystflow/services/dataset_ingestion_service.py`
- `backend/src/analystflow/services/preprocessing_service.py`
- `backend/src/analystflow/services/profiling_service.py`
- `backend/tests/test_api_foundation.py`
- `frontend/tests/api-client-and-contracts.test.ts`
