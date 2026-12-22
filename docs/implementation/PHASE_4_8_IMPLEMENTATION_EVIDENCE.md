# Phase 4.8 Implementation Evidence — Governed Data Preprocessing Foundation

> **Status:** Implemented, final-review verified, and validated locally (`2026-12-22`). Approved conditionally for checkpoint commit/push awaiting manual hosted GitHub Actions CI verification.

## 1. Authorization, Base Commit, and Hosted CI Closure

- **Active repository:** `analystflow-ai-oss` (`main`)
- **Base commit (`HEAD == origin/main`):** `4ac684c46e4dc540427e818ac117b795726cc0ad` (Phase 4.7)
- **Prior hosted CI closure (Product Owner-reported):**
  - Workflow: `AnalystFlow AI CI #4` (`2026-12-22`)
  - Commit: `4ac684c46e4dc540427e818ac117b795726cc0ad`
  - Branch: `main`
  - Overall result: **Success** (`4/4` jobs passed, duration `2m 56s`)
  - *Note:* Recorded strictly as Product Owner-reported overall status; raw per-test Linux stdout logs were not directly inspected from this local environment.

## 2. Authorized Architecture Decisions

1. **Alembic migration `0006_preprocessing_governance_foundation`:**
   - Added 9 tables matching `DATABASE_DESIGN.md`: `workflows`, `approval_policy_versions`, `transformation_proposals`, `approval_requests`, `approval_decisions`, `approval_invalidations`, `transformation_executions`, `idempotency_records`, `audit_events`.
   - Widened `jobs.ck_jobs_valid_job_type` to `('profile_dataset_version', 'execute_transformation')` and updated `JobType` enum in `domain/profiling.py`.
   - Includes `_build_jobs_table_snapshot` with all 7 `jobs` indexes so both online SQLite batch rebuilds and `--sql` offline generation succeed with zero `compare_metadata` drift.
   - Tested on disposable databases only; persistent local DB remains untouched at `0003_workspace_project_foundation`.
2. **Option A workflow sequencing decision:**
   - Minimal Phase 5-compatible `workflows` draft persistence was brought forward from Phase 5 to Phase 4.8 so transformation routes use the exact approved `API_SPECIFICATION.md` paths with zero provisional URLs.
   - Recorded as a sequencing decision, **not** a modification to protected Phase 1/2 baselines.
   - Contains **no** LangGraph, **no** AI orchestration, and **no** autonomous execution.
3. **12 Core MVP `preprocessing:*` tools authorized (scaling disabled):**
   - Authorized: `impute_mean`, `impute_median`, `impute_mode`, `drop_missing`, `drop_duplicates`, `outlier_iqr` (flag-only `R0`), `outlier_zscore` (flag-only `R0`), `outlier_treatment`, `cast_type`, `normalize_dates`, `normalize_categories`, `encode_categorical`.
   - Disabled (`PLANNED`): `preprocessing:standard_scale` and `preprocessing:minmax_scale`.
   - Default `build_default_analytical_registry()` remains untouched and frozen with **`0` enabled tools**. Execution is restricted exclusively to the governed preprocessing engine via `PREPROCESSING_REGISTRY` and `is_tool_allowed_for_preprocessing()`.
4. **Pure-Python RFC 8785 (JCS) `canonical_proposal_v1` serializer & SHA-256 digester:**
   - Zero new dependencies (`backend/src/analystflow/analytical/canonical_jcs.py`).
   - Implements UTF-16BE property sorting (RFC 8785 Section 3.2.3), ES2015 `Number::toString(10)` formatting (Section 3.2.2.3), literal UTF-8 escaping (Section 3.2.2.2), `-0.0` → `0`, array order preservation, strict duplicate-key rejection, NFC normalization collision rejection, unpaired surrogate rejection, non-finite float rejection, naive datetime rejection, and `|int| > 2^53-1` rejection.
   - Verified against official RFC 8785 Appendix B vectors **and** cross-checked bit-for-bit against Node.js V8 `String()` across 17 vectors (`NODE_RFC8785_PARITY_OK count=17`).

## 3. Requirement Traceability

| Requirement IDs | Scope Implemented | Verification Evidence |
| --- | --- | --- |
| `FR-PRE-001`–`FR-PRE-014` (backend Core MVP) | Deterministic 12-tool preprocessing engine, exact full-dataset impact preview, representative rows clearly flagged sample-only, immutable `V2+` Parquet publication preserving `V0`/`V1` | `test_preprocessing_engine.py` (`6/6`), `test_preprocessing_governance_api.py` (`5/5`) |
| `FR-WFL-001`, `FR-WFL-002`, `FR-WFL-005` (minimal draft subset) | Draft workflow creation (idempotent), project listing (cursor paginated), retrieval with `row_version` | `test_preprocessing_governance_api.py`, `test_api_foundation.py` |
| `FR-HIT-001`–`FR-HIT-013`, `HITL-001`–`HITL-013` (G2 subset) | Conservative `R0`–`R4` materiality policy, canonical hash binding, append-only decisions (all 7 outcomes), stale approval invalidation, allowlisted `R0`/`R1` skip with durable `audit_events` | `test_canonical_jcs.py` (`6/6`), `test_preprocessing_governance_api.py` (`5/5`) |
| `FR-AUD-001`, `FR-AUD-003`, `FR-DAT-010`, `FR-WFL-010` | Append-only `audit_events`, atomic `Idempotency-Key` replay/conflict (`409 IDEMPOTENCY_CONFLICT`), parent-version lineage + SHA-256 output metadata | `test_preprocessing_governance_api.py` |
| `NFR-SEC-003`, `NFR-PRV-001`, `NFR-MNT-004` | Strict tenant/workspace ownership (`404` cross-tenant), `Cache-Control: no-store` on previews, zero cell-value logging (`capsys`), OpenAPI parity (`32` paths) | `test_preprocessing_governance_api.py`, `export_openapi.py --check`, `api-client-and-contracts.test.ts` |

## 4. API Contracts Added (`15` operations on `12` new paths; `32` total OpenAPI paths)

All paths match `docs/architecture/API_SPECIFICATION.md` lines 52–68:

- `POST /api/v1/projects/{project_id}/workflows` (`201`, `Idempotency-Key`)
- `GET /api/v1/projects/{project_id}/workflows` (cursor paginated)
- `GET /api/v1/workflows/{workflow_id}`
- `POST /api/v1/workflows/{workflow_id}/transformations` (`201`)
- `GET /api/v1/workflows/{workflow_id}/transformations`
- `GET /api/v1/transformations/{proposal_id}`
- `GET /api/v1/transformations/{proposal_id}/preview` (`Cache-Control: no-store, max-age=0`)
- `POST /api/v1/transformations/{proposal_id}/review-requests` (`201`, `Idempotency-Key`)
- `POST /api/v1/transformations/{proposal_id}/executions` (`202`, `Idempotency-Key`)
- `GET /api/v1/transformations/{proposal_id}/result`
- `GET /api/v1/approval-requests`
- `GET /api/v1/approval-requests/{request_id}`
- `GET /api/v1/approval-requests/{request_id}/decisions`
- `POST /api/v1/approval-requests/{request_id}/decisions` (`201`, `Idempotency-Key`)
- `GET /api/v1/approval-requests/{request_id}/invalidations`

## 5. Governance, Execution, and Security Controls

- **Conservative `R0`–`R4` G2 rules:**
  - Only flag-only outlier indicators (`outlier_iqr`, `outlier_zscore` → `R0`) and lossless whitespace trimming on explicitly non-key columns with zero cardinality collapse (`normalize_categories(trim_whitespace)` → `R1`) may execute without G2, and always record a durable `transformation_execution_queued_g2_skipped` row in `audit_events`.
  - Any row removal, imputation, outlier treatment, cast, date normalization, case/synonym normalization, key-column trim, cardinality collapse, or encoding requires explicit G2 approval (`409 APPROVAL_REQUIRED` otherwise).
- **Canonical binding & invalidation:**
  - `canonical_hash` binds `canonical_schema_version`, `gate`, `workspace_id`, `project_id`, `workflow_id`, `proposal_version`, `dataset_version_id`, `input_artifact_sha256`, `policy_version_id`, `ordered_recipe`, `materiality_tier`, and `requires_g2`.
  - Superseding a proposal transitions prior pending/approved requests to `superseded`/`invalidated` and inserts an append-only `approval_invalidations` record without mutating `approval_decisions`.
- **Durable execution & lineage:**
  - Reuses `jobs` (`execute_transformation`), `job_attempts`, fencing tokens, and `StorageLifecycleService` (`reserve_creation_intent` → `stage_intent_stream` → `verify_intent_staging` → `finalize_intent_physical` → `commit_dataset_version_metadata`).
  - `V0` and `V1` remain immutable; `dataset.active_version_id` advances atomically only after physical verification and metadata commit.
  - Failed execution (including source SHA-256 tamper) leaves `V1` active and records `status="failed"` safely.
- **Database safety:**
  - Explicit `flush()` in every `PreprocessingRepository.add_*` method guarantees parent-before-child insert ordering under SQLite `PRAGMA foreign_keys = ON`.
  - Short-lived DB sessions are released before DuckDB/storage I/O; concurrent reads verified against bounded SQLite `QueuePool`.
- **Zero cell-value logging:** Verified via `capsys` sentinel check across proposal, preview, approval, execution, and `V2` preview flows.

## 6. Key Defects Discovered and Fixed During Implementation

1. `PreprocessingRepository.add_*` initially omitted `session.flush()`, causing SQLite `FOREIGN KEY constraint failed` (`audit_events` inserted before `workflows`). Fixed by flushing on every `add_*` call.
2. `JobType` enum omitted `EXECUTE_TRANSFORMATION = "execute_transformation"`, causing `ValueError` when serializing `JobRead` during `202` enqueue. Fixed and OpenAPI snapshot regenerated.
3. `preprocessing_service.py` referenced non-existent `prof_repo.add_attempt(...)` and `set_active=True` on `commit_dataset_version_metadata(...)`; caught by Pyright and updated to `add_job_attempt(...)` and `display_filename`/`content_type`.
4. Three legacy table-allowlist tests (`test_database.py`, `test_identity_models.py`, `test_storage_metadata_migrations.py`) and two OpenAPI path-set tests (`test_api_foundation.py`, `api-client-and-contracts.test.ts`) were updated to reflect the PO-authorized `0006` tables and 32 OpenAPI paths.

5. **Phase 4.8 final review hardening fixes (added after initial report):**
   - `backend/src/analystflow/api/strict_json_middleware.py`: pure-ASGI pre-parser rejecting duplicate JSON object keys, `NaN`/`Infinity`, unpaired UTF-16 surrogates, safe-int overflows, and Unicode NFC normalization-induced key collisions **before** FastAPI/Pydantic parses raw POST bodies (preserving `32` identical OpenAPI schemas).
   - `backend/src/analystflow/services/preprocessing_engine.py`: pre-read Parquet byte cap (`max_input_bytes`, `DATASET_TOO_LARGE`), pre-allocation column-expansion guards for `outlier_iqr`, `outlier_zscore`, and `encode_categorical` (`DATASET_DIMENSION_LIMIT_EXCEEDED`), refusal to overwrite existing columns on flag-only/encoded outputs, cooperative monotonic `timeout_seconds` (`120.0 s` default, `EXECUTION_TIMEOUT`), and Pandas 3.1.2 `cast_type -> string` fix (`original.astype("string")`).
   - `backend/src/analystflow/services/preprocessing_service.py`: passes `project_storage_quota_bytes` as `max_input_bytes` and `120.0` seconds cooperative timeout into both preview and execution paths.
   - `backend/tests/test_phase48_final_review.py`: 5 targeted integration/security/migration/numerical edge-case tests (all-null, zero-variance, fractional casts, flag-column collision, input byte & column-expansion & timeout bounds, HTTP-boundary duplicate-key/NaN/NFC rejection, concurrent duplicate execution `[202, 409]` + remaining G2 decision outcomes + stale fencing token, and seeded `0005 -> 0006 -> 0005` upgrade/downgrade preserving `profile_dataset_version` jobs).

## 7. Validation Results (Exact Observed Outputs)

### Final Review `100,000 × 100` Preprocessing Benchmark (Disposable Temp Storage)
- **Column-expansion rejection (`100 -> 101`, `outlier_iqr`):** Failed closed with `DATASET_DIMENSION_LIMIT_EXCEEDED` in **`0.672 s`** before allocation.
- **4-step in-place recipe (`trim_whitespace` → `impute_mean` → `outlier_treatment(clip_iqr)` → `drop_duplicates`):**
  - Input Parquet: **`78,438,118` bytes (`74.80 MiB`)**, `100,000 × 100`
  - Output Parquet: **`75,340,507` bytes (`71.85 MiB`)**, `96,012 × 100`
  - Evaluation time: **`2.073 s`**; Parquet write time: **`0.953 s`**; **Total: `3.025 s`** (vs `120 s` standard operation timeout; Phase 4.7 `2 s` preview target does **not** apply to multi-step preprocessing)
  - Peak Python `tracemalloc`: **`384.85 MiB`** (vs `1,024 MiB` worker budget; Windows `GetProcessMemoryInfo` via `psapi` returned `0.00` without `K32GetProcessMemoryInfo` binding, so native RSS is not claimed)
  - Materiality: `tier=R3`, `requires_g2=True`

### Backend (Final Run After Review Fixes)
- `uv lock --check`: **Passed** (`Resolved 68 packages`)
- `uv pip check`: **Passed** (`Checked 68 packages`, all compatible)
- `ruff check . ..\scripts`: **All checks passed!**
- `ruff format --check . ..\scripts`: **`110 files already formatted`**
- `pyright`: **`0 errors, 0 warnings, 0 informations`**
- `pytest -m "not e2e" --cov=src/analystflow`: **`183 passed, 1 skipped, 1 warning`** (`154.79s`), **Total coverage: `90.22%`** (minimum `80.0%`)
  - `canonical_jcs.py`: `91%`
  - `strict_json_middleware.py`: `88%`
  - `preprocessing_engine.py`: `90%`
  - `preprocessing_service.py`: `80%`
  - `api/v1/preprocessing.py`: `97%`
  - `domain/preprocessing.py`: `98%`
  - `repositories/preprocessing_models.py`: `99%`
  - `repositories/preprocessing_repository.py`: `93%`
- `pytest -m regression`: **`89 passed, 95 deselected, 1 warning`** (`124.36s`)
- `pip-audit --local`: **`No known vulnerabilities found`** (`analystflow-ai` local editable skipped)
- Node.js V8 RFC 8785 parity script: **`NODE_RFC8785_PARITY_OK count=17`**

### Frontend & Live E2E
- `npm run typecheck`: **Passed** (`tsc --noEmit`)
- `npm run lint`: **Passed** (`eslint .`)
- `npm run test` (Vitest): **`10 passed (10)`, `50 passed (50)`** (`13.76s`)
- `npm audit --audit-level=moderate`: **`found 0 vulnerabilities`**
- `npm run build` (Next.js 16.5.1 Turbopack): **Passed** (compile `2.9s`, TS `4.6s`)
- `npm run test:e2e` (Playwright, live backend migrated to `0006`): **`10 passed (40.0s)`**

### Repository, Integrity, and Resources
- `scripts/check_secrets.py`: **`SECRET_SCAN_STATUS=clean`**
- `scripts/export_openapi.py --check`: **`OPENAPI_CONTRACT_PARITY=ok paths=32`**
- `git diff --check`: **Clean (no output)**
- Protected files diff (`docs/product`, `docs/architecture`, `docs/development`, `docs/decisions`, `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `pyproject.toml`, `uv.lock`, `package.json`, `package-lock.json`, `.github/workflows/ci.yml`, `FRONTEND_EXPERIENCE_WORKSTREAM.md`): **Empty (untouched)**
- Private archive (`analystflow-ai`, separate local directory): **`c706dcfe2fb9e9ed2df399fa072b460c5de88710`**, clean working tree
- Persistent local DB (`%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db`): **`65536` bytes**, revision **`0003_workspace_project_foundation`** (untouched)
- Resources: **`29.33 GB` free disk**, **`6.43 GB` free RAM / `15.89 GB` total** (above `10 GB` / `3 GB` guards)

## 8. Changed File Inventory

### New Files (14 incl. this report)
- `backend/alembic/versions/20261222_0006_preprocessing_governance_foundation.py`
- `backend/src/analystflow/analytical/canonical_jcs.py`
- `backend/src/analystflow/api/strict_json_middleware.py`
- `backend/src/analystflow/api/v1/preprocessing.py`
- `backend/src/analystflow/domain/preprocessing.py`
- `backend/src/analystflow/repositories/preprocessing_models.py`
- `backend/src/analystflow/repositories/preprocessing_repository.py`
- `backend/src/analystflow/services/preprocessing_engine.py`
- `backend/src/analystflow/services/preprocessing_service.py`
- `backend/tests/test_canonical_jcs.py`
- `backend/tests/test_phase48_final_review.py`
- `backend/tests/test_preprocessing_engine.py`
- `backend/tests/test_preprocessing_governance_api.py`
- `docs/implementation/PHASE_4_8_IMPLEMENTATION_EVIDENCE.md`

### Modified Files (16 incl. `README.md`)
- `README.md`
- `backend/alembic/env.py`
- `backend/src/analystflow/api/dependencies.py`
- `backend/src/analystflow/api/v1/router.py`
- `backend/src/analystflow/core/errors.py`
- `backend/src/analystflow/domain/profiling.py`
- `backend/src/analystflow/main.py`
- `backend/src/analystflow/repositories/profiling_models.py`
- `backend/tests/test_api_foundation.py`
- `backend/tests/test_database.py`
- `backend/tests/test_dataset_profiling_api.py`
- `backend/tests/test_identity_models.py`
- `backend/tests/test_migrations.py`
- `backend/tests/test_storage_metadata_migrations.py`
- `contracts/openapi.foundation.json`
- `frontend/tests/api-client-and-contracts.test.ts`

## 9. Known Limitations & Explicit Exclusions

- **No frontend preprocessing UI/BFF routes** (excluded from Phase 4.8; deferred to subsequent increment).
- **No LangGraph, AI orchestration, or AI-generated transformations** (deferred to Phase 5+).
- **Scaling tools disabled:** `preprocessing:standard_scale` and `preprocessing:minmax_scale` remain `PLANNED` and fail closed (`422` at schema level, `TOOL_NOT_AVAILABLE` at engine level).
- **Durable state vs. automatic background-task recovery:** Job state, attempts, fencing tokens, executions, and storage creation intents are **durably persisted**, and incomplete storage intents reconcile cleanly without corrupting `V0`/`V1`. However, execution runs via in-process FastAPI `BackgroundTasks`; **automatic background-task restart/rescheduling after an OS process crash is NOT implemented** in Phase 4.8.
- **Cooperative timeout (not preemptive OS kill):** `timeout_seconds=120.0` checks monotonic deadlines between recipe steps inside DuckDB/Pandas; full OS-level worker cgroups / Job Objects (`SEC-OS-01`) remain later scope.
- **Native RSS measurement note:** The `100,000 × 100` benchmark measured exact Python peak `tracemalloc` (`384.85 MiB`), whereas the ad-hoc `ctypes.windll.psapi` RSS call returned `0.00` without `K32GetProcessMemoryInfo` binding.
- **Hosted Linux CI not yet run** for Phase 4.8 checkpoint commit.
- **Development loopback auth only:** Hosted OIDC and `session_revocations` remain unimplemented.
