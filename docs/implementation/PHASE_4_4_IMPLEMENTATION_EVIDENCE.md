# AnalystFlow AI — Phase 4.4 Implementation Evidence

> **Status:** **Phase 4.4 dataset upload, format validation, worksheet selection, and tabular V1 ingestion committed (*private-archive Phase 4.4 checkpoint*) — Product Owner-reported `AnalystFlow AI CI #3` overall status `Success` on `ubuntu-latest`**
> **Baseline Preservation Notice:** All `21` committed Phase 1/2 baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), root `AGENTS.md`, and Phase 3 closure documents remain byte-identical. Deferred Phase A frontend enhancement work remains unstarted.

---

## 1. Phase 4.3 Closure Summary

- Recorded Product Owner-reported overall status of `AnalystFlow AI CI #2` (*private-archive Phase 4.3 checkpoint*, `Success`, `2m 22s`, `4/4` jobs passed) in [PHASE_4_3_IMPLEMENTATION_EVIDENCE.md](PHASE_4_3_IMPLEMENTATION_EVIDENCE.md) and [README.md](../../README.md), explicitly distinguishing overall workflow pass from uninspected raw per-test Linux logs (`test_posix_symlink_escape_rejected` remains awaiting direct log confirmation in manual Ubuntu CI).
- Fixed a real standalone-worker metadata import gap in [storage_models.py](../../backend/src/analystflow/repositories/storage_models.py) (`users`/`workspaces`/`projects` table registration) uncovered while implementing `test_true_os_multiprocess_quota_contention` (`subprocess.Popen` OS child PIDs racing against shared SQLite `BEGIN IMMEDIATE` quota limits cleanly with `1` success, `1` `StorageQuotaExceededError`, and `0` `SQLITE_BUSY` errors).

---

## 2. Phase 4.4 Implemented API Surface (`6` New Routes Across `13` Total Paths)

OpenAPI snapshot [openapi.foundation.json](../../contracts/openapi.foundation.json) and contract checks reflect all `13` active paths (`7` foundation paths + `6` Phase 4.4 Core MVP paths):

| Method & Path | Requirements | Behavior |
|---|---|---|
| `POST /api/v1/projects/{project_id}/datasets` | `FR-DAT-001`, `FR-DAT-002`, `FR-DAT-004`, `FR-DAT-005`, `FR-DAT-009`, `FR-PRJ-006`, `NFR-SEC-007`, `NFR-SCL-005` | Streaming multipart upload (`Origin`/`Sec-Fetch-Site` guarded), validates extension/MIME/magic bytes/archive security & configurable row/col/byte caps, commits immutable `V0` (`ORIGINAL_DATASET`); immediately materializes `V1` Parquet (`DATASET_VERSION`) for valid CSVs and sets XLSX datasets to `pending` pending worksheet selection |
| `GET /api/v1/projects/{project_id}/datasets` | `FR-PRJ-006`, `FR-DAT-006` | Deterministic keyset cursor pagination (`items`, `cursor`, `limit`, `has_more`) strictly within owned workspace project |
| `GET /api/v1/datasets/{dataset_id}` | `FR-PRJ-006`, `FR-DAT-009` | Owned dataset metadata retrieval (`404` across tenants) |
| `GET /api/v1/datasets/{dataset_id}/worksheets` | `FR-DAT-002`, `FR-DAT-003` | Inspects immutable `V0` XLSX bytes read-only via binary handle without formula/macro evaluation (`422` for CSV) |
| `POST /api/v1/datasets/{dataset_id}/worksheet-selections` | `FR-DAT-003`, `FR-DAT-007` | Records `worksheet_selections`, parses selected sheet + `header_row_index` within configured caps, materializes immutable `V1` Parquet via DuckDB, commits `dataset_versions` and `active` status while keeping `V0` bytes identical |
| `GET /api/v1/datasets/{dataset_id}/versions` & `GET /api/v1/dataset-versions/{version_id}` | `FR-DAT-009`, `FR-DAT-010` | Ordered immutable version lineage & typed schema (`columns`, `row_count`, `column_count`) within workspace ownership |

---

## 3. Modules & Security Boundaries Enforced

| File | Responsibility |
|---|---|
| [errors.py](../../backend/src/analystflow/core/errors.py) & [middleware.py](../../backend/src/analystflow/core/middleware.py) | `PayloadTooLargeError` (`413`), `UnsupportedDatasetMediaError` (`415`), `DatasetValidationError` (`422`); allows `multipart/form-data` strictly on `POST /api/v1/projects/{uuid}/datasets` with CSRF/origin checks, `Content-Length` cap, and `StreamingUploadSizeLimitMiddleware` enforcing chunked/streaming byte caps before multipart parsing (`413`) |
| [local_adapter.py](../../backend/src/analystflow/storage/local_adapter.py) | Added contained read-only helpers `inspect_staged_file` and `inspect_finalized_file` (never exposing raw host paths to callers) |
| [storage_metadata_repository.py](../../backend/src/analystflow/repositories/storage_metadata_repository.py) | Added tenant-scoped `list_datasets_for_project` keyset pagination and `list_versions_for_dataset` |
| [dataset_ingestion.py](../../backend/src/analystflow/domain/dataset_ingestion.py) | Strictly forbidden-extra (`extra="forbid"`) schemas for uploads, lists, worksheet inspection/selection, and version columns |
| [tabular_ingestion.py](../../backend/src/analystflow/services/tabular_ingestion.py) | Extension/MIME/magic-byte rejection (`xlsm`/`xls`/ELF/PE/PDF/OLE2), ZIP traversal/encryption/macro (`vbaProject`)/externalLinks/zip-bomb (`<= 2000` entries, `<= 100:1` ratio, `<= 150 MiB`) guards, `defusedxml` XXE/DTD blocking across XML/rels parts, `openpyxl(..., read_only=True, data_only=True, keep_links=False)` streaming via binary handle, configurable `max_dataset_rows`/`max_dataset_columns`, and DuckDB `:memory:` Parquet (`PAR1`) materialization |
| [dataset_ingestion_service.py](../../backend/src/analystflow/services/dataset_ingestion_service.py) | Full upload & worksheet selection orchestration integrating `AuthorizationPolicy`, `StorageLifecycleService`, and failed-staging reconciliation cleanup (zero leaked rows/files on invalid uploads) |
| [datasets.py](../../backend/src/analystflow/api/v1/datasets.py), [router.py](../../backend/src/analystflow/api/v1/router.py), [dependencies.py](../../backend/src/analystflow/api/dependencies.py), [main.py](../../backend/src/analystflow/main.py) | FastAPI `/api/v1` dataset router registration & lifespan initialization of `LocalFilesystemStorageAdapter`, `StorageLifecycleService`, and `DatasetIngestionService` |

---

## 4. Verification Summary & Persistent State

- **Persistent Local Database Preserved:** `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` remains untouched at revision `0003_workspace_project_foundation` (`65,536` bytes, `users=1`, `workspaces=1`, `projects=0`). All `0004` migrations and Phase 4.4 tests executed against isolated temporary SQLite databases.
- **Hosted CI #3 Evidence (`AnalystFlow AI CI #3` — Product Owner-Reported Overall Status Only):**
  - Workflow / Branch / Commit: `AnalystFlow AI CI #3` on `main` at *private-archive Phase 4.4 checkpoint*
  - Overall Outcome / Duration: `Success` (`2m 42s`), all `4` CI jobs passed; Frontend Vitest `35/35` tests passed.
  - **Verification Boundary:** Individual per-test stdout lines from Run #3 backend logs were not directly inspected locally (`gh` CLI unavailable; unauthenticated GitHub Actions API returned `404`), so overall CI workflow success is recorded distinctly from directly inspected individual Linux test logs.
- **Explicit Exclusions Preserved:** Dataset profiling (`/profile`, `/profile-jobs`, `/quality`), preprocessing transformations, analytical tool execution, frontend UI implementation (`frontend/src/`), deferred Phase A frontend work, and new package dependencies remain excluded (`backend/pyproject.toml` and `uv.lock` unchanged).
