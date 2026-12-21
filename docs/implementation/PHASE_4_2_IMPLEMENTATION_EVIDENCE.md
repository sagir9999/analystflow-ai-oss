# AnalystFlow AI — Phase 4.2 Implementation Evidence

> **Status:** **Non-baseline Phase 4.2 implementation evidence (local checkpoint committed at *private-archive Phase 4.2 checkpoint*; hosted `AnalystFlow AI CI #1` passed on `ubuntu-latest`, with Linux POSIX symlink test & Node.js 20 action upgrades tracked below)**
> **Baseline Preservation Notice:** This document records Phase 4.2 local immutable storage and artifact management implementation evidence only. All `21` committed Phase 1/2 baseline documents under `docs/product/`, `docs/architecture/`, `docs/development/`, and `docs/decisions/` and Phase 3 closure documents remain byte-identical.
> **Reviewed Predecessor Checkpoints:** Phase 3 local approval (*private-archive Phase 3 approval checkpoint*) and Phase 4.1 analytical engine foundation (*private-archive Phase 4.1 checkpoint*).

---

## 1. Storage Package Structure (`backend/src/analystflow/storage/`)

| Module | Responsibility |
|---|---|
| `__init__.py` | Explicit exports only; zero import-time filesystem, database, or network side effects |
| `contracts.py` | `ArtifactCategory` (6 approved categories), `StorageState` (`RESERVED`, `STAGED`, `VERIFIED`, `FINALIZED`, `AVAILABLE` reserved for Phase 4.3), `EmptyObjectPolicy`, `StorageScope`, `StorageKey`, `StagingReference`, `IntegrityVerificationResult`, `FinalizedStorageReference`, `TemporaryFileHandle`, `StorageQuotaConfig.from_settings`, `StorageUsageSnapshot`, `StoragePort` |
| `keys.py` | Strict canonical UUID validation, server-only key generation (`generate_storage_key`), adversarial key parsing (`parse_and_validate_storage_key`), cross-scope containment (`assert_key_within_scope`), display-filename leaf sanitization, reparse/symlink containment (`resolve_contained_path`), `open_regular_file_readonly` (`O_NOFOLLOW`), and Windows `fs_path` extended-length `\\?\` support above 240 chars (`MAX_PATH` protection) |
| `local_adapter.py` | `LocalFilesystemStorageAdapter`: explicit `initialize()`, thread-serialized (`threading.Lock`) quota reservations & accounting, bounded `64 KiB` chunked `stage_stream` (`O_CREAT \| O_EXCL` + incremental SHA-256 + `flush` + `os.fsync`), `verify_staged`, atomic no-clobber `os.link` publication (`finalize_staged` / `put_if_absent`), controlled `open_read_stream`, `verify_hash`, and scoped `cleanup_staging` / `cleanup_temporary` |
| `errors.py` | Typed sanitized exceptions (`StorageError`, `InvalidStorageKeyError`, `StorageScopeError`, `StorageRootSecurityError`, `StorageObjectNotFoundError`, `ImmutableStorageConflictError`, `StorageQuotaExceededError`, `InsufficientDiskSpaceError`, `ArtifactIntegrityError` (`ARTIFACT_INTEGRITY_FAILURE`), `StagingStreamError`, `StoragePermissionError`, `StorageFinalizationError`, `StorageCleanupError`) avoiding raw host path/content exposure |

---

## 2. Enforced Security, Integrity & Quota Boundaries

- **Server-Generated Keys & Display Separation:** Physical paths follow `workspaces/{workspace_id}/projects/{project_id}/{datasets/{dataset_id}/{originals|versions}|artifacts/{results|charts|reports|passports}}/{artifact_id}`; user filenames are sanitized strictly as display metadata and never influence paths.
- **Path & Reparse-Point Containment:** Rejects traversal (`..`), slashes/backslashes, drive letters, UNC paths, `%` escapes, Windows ADS (`:stream`), reserved DOS names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`9`, `LPT1`–`9`), NUL bytes, non-canonical UUIDs, and repository-internal roots. Validated real Windows NTFS directory junction blocking on host via `test_ntfs_junction_escape_rejected_if_supported`.
- **No-Overwrite Publication:** Same-volume `os.link(staging_path, dest_path)` fails atomically with `FileExistsError` -> `ImmutableStorageConflictError` on both Windows NTFS and Linux if destination already exists; post-link verification re-checks byte count and SHA-256 before unlinking staging under the adapter lock.
- **Quotas & Headroom Guards:** Enforces `max_upload_bytes` (`25 MiB` default, capped on `ORIGINAL_DATASET`), `temporary_storage_budget_bytes` (`500 MiB`), `project_storage_quota_bytes` (`500 MiB`), `runtime_soft_quota_bytes` (`4 GiB` warning without path/content leakage), `runtime_hard_quota_bytes` (`5 GiB`), and `min_free_disk_bytes` (`10 GiB` reserve). Active reservation paths are excluded by canonical key during `_scan_dir_bytes` to avoid double-counting or concurrent chunk-write races within the process lock.
- **Controlled Cleanup:** `cleanup_staging` and `cleanup_temporary` operate idempotently inside `staging/{ws}/{proj}/` and `temporary/{ws}/{proj}/`; `controlled_delete` explicitly rejects finalized object keys (`originals/`, `versions/`, `artifacts/`) until Phase 4.3 durable `artifact_references` and retention rules exist.

---

## 3. Requirement Traceability & Explicit Non-Claims

| Approved ID(s) | Phase 4.2 Foundation Evidence | Remaining Open Obligations |
|---|---|---|
| `FR-DAT-009` | Physical separation of `originals/` from `versions/` and strict no-clobber `os.link` publication | Persistent `datasets`, `dataset_versions`, and `FR-DAT-001`–`005` ingestion workflows (Phase 4.3+) |
| `NFR-SCL-003` | Abstract `StoragePort` contract + implemented `LocalFilesystemStorageAdapter` | Hosted private object storage adapter (`object_storage`) & signed-download mediation (Phase 8+) |
| `NFR-SCL-005`, `FR-DAT-005` | Binary quota enforcement derived from `Settings` (`25 MiB`, `500 MiB`, `4/5 GiB`, `10 GiB` reserve) and streaming byte caps | Cross-process durable `creation_intents` reservations, `100k × 100` row/column validation (`FR-DAT-005`), and OS worker limits (`SEC-OS-01`) |
| `NFR-SEC-003` | Server-verified `StorageScope` key containment and cross-scope denial tests | Database-backed tenant authorization on `datasets` / `artifacts` rows and hosted object storage isolation |
| `NFR-SEC-007` | Streaming byte-limit enforcement ignoring spoofed `declared_size_bytes` and `EmptyObjectPolicy` | CSV/XLSX magic-byte, MIME, encoding, and zip-bomb decompression validation (`FR-DAT-004`) |
| `NFR-PRV-002`, `NFR-PRV-003` | Scoped temporary/staging cleanup only; finalized deletion blocked safely | Durable `artifact_references`-aware deletion (`FR-PRJ-009`), retention policy scheduling, and backup governance |

**Explicit Limitations:** Local Windows application immutability does not isolate against privileged processes under the same OS user account (`STORAGE_ARCHITECTURE.md`), local storage is unencrypted at rest (`NFR-SEC-005` hosted pending), cross-process quota durability/crash recovery depends on Phase 4.3 `creation_intents`, and `AVAILABLE` dataset states remain deferred to Phase 4.3.

---

## 4. Phase 4.3 Prerequisites Assessment

Phase 4.3 database persistence and ingestion preparation will require the following minimal approved schema entities (`DATABASE_DESIGN.md` / `STORAGE_ARCHITECTURE.md`) via sequential Alembic migration (`0004+`):
1. **`datasets`**: Project-owned logical dataset identity bound to `workspace_id`, `project_id`, display filename, MIME/type, and `V0` `original_artifact_id`.
2. **`worksheet_selections`**: Explicit XLSX selected sheet index/name, header row rules, and parser summary separating workbook storage (`V0`) from tabular version parsing (`V1`).
3. **`dataset_versions`**: Immutable `V1+` dataset lineage (`parent_dataset_version_id`, `artifact_id`, schema metadata, exact row/column counts, restoration creates new version pointer).
4. **`artifacts`**: Authoritative checksummed physical storage catalog (`storage_key`, `category`, `size_bytes`, `sha256`, `content_type`) bridging `FINALIZED` storage bytes to DB state.
5. **`creation_intents`**: Durable write-ahead reconciliation log (`staging` -> `verified` -> `committed` -> `reconciled` / orphaned cleanup) supporting crash recovery across storage and SQLite/PostgreSQL commits and cross-process quota reservations.
6. **`artifact_references`**: Workspace-scoped reference counting preventing premature deletion of immutable bytes and enabling safe authorized project/artifact cleanup (`FR-PRJ-009`).

---

## 5. Hosted GitHub Actions Evidence & Deferred CI Maintenance

- **Verified CI Run (`AnalystFlow AI CI #1`, Product Owner reported):**
  - Branch / Commit: `main` at *private-archive Phase 4.2 checkpoint*
  - Overall Status & Duration: `Success` (`2m 22s`), all `4` CI jobs passed; Frontend Vitest `35/35` passed; `4` non-blocking Node.js 20 GitHub Actions deprecation warnings reported.
- **Linux Storage Validation Audit (`.github/workflows/ci.yml`):**
  - The `backend` job on `ubuntu-latest` executes `uv run --no-sync pytest -v -m "not e2e" --cov=src/analystflow --cov-report=term-missing --cov-report=xml:coverage.xml`, which includes `backend/tests/test_storage_contracts_and_keys.py` and `backend/tests/test_storage_local_adapter.py` (exercising `os.link` no-clobber publication, `O_NOFOLLOW`, directory `os.fsync`, streaming SHA-256, and quotas on Linux).
  - **Honest Verification Caveat:** Raw Run #1 job logs were not directly fetched from this host (`gh` CLI unavailable locally), `test_ntfs_junction_escape_rejected_if_supported` skips when `os.name != "nt"`, and commit *private-archive milestone* did not yet include an explicit POSIX `os.symlink` escape regression test. Accordingly, full Linux symlink-containment validation remains pending the next `ubuntu-latest` CI pass after adding `test_posix_symlink_escape_rejected` in Phase 4.3.
- **Deferred CI Maintenance Registered:**
  - Upgrade / maintenance review of the pinned GitHub Actions SHAs in `.github/workflows/ci.yml` (`actions/checkout`, `actions/setup-python`, `astral-sh/setup-uv`, `actions/upload-artifact`, `actions/setup-node`) triggering the `4` non-blocking Node.js 20 runtime deprecation warnings is deferred for explicit authorization outside Phase 4.3 storage work.
