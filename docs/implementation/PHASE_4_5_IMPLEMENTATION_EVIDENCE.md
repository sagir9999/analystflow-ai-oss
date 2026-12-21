# AnalystFlow AI — Phase 4.5 Implementation Evidence

> **Status:** **Phase 4.5 Dataset Profiling and Data Quality Assessment committed (*private-archive Phase 4.5 checkpoint*) — Product Owner-reported `AnalystFlow AI CI #4` overall status `Success` (`4/4` jobs passed, `2m 54s`)**
> **Preceding Checkpoint:** *private-archive Phase 4.4 checkpoint* (`AnalystFlow AI CI #3` Product Owner-reported overall `Success` on `ubuntu-latest`, `2m 42s`, `4/4` jobs passed, Vitest `35/35`; raw backend per-test stdout logs not directly inspected locally).
> **Baseline Preservation Notice:** All `21` committed Phase 1/2 baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), root `AGENTS.md`, Phase 3 closure documents, `.github/workflows/ci.yml`, `backend/pyproject.toml`, `backend/uv.lock`, and `frontend/src/` remain untouched.

---

## 1. Phase 4.5 Scope & Traceability (`Core MVP`)

Implemented strictly within authorized Phase 4.5 `Core MVP` scope (`FR-DAT-007`, `FR-DAT-008`, `FR-DAT-014`, `FR-PRE-001`, `FR-PRE-004`, `FR-WFL-005` durable job persistence subset, `FR-WFL-008` attempt ledger subset, `NFR-PRV-008` masking/redaction of flagged sensitive fields, `NFR-SEC-007`, `NFR-SEC-008`, `NFR-PER-001` `10,000 × 20 <= 5.0 s` subset, `BENCH-001` descriptive statistics subset, `BENCH-002`):

*(Out-of-scope IDs explicitly excluded from Phase 4.5: `FR-DAT-011` Compare versions [`Conditional V1`], `FR-DAT-012` Restore versions [`Core MVP`, deferred], `FR-DAT-013` Export processed data [`Conditional V1`], `FR-DAT-015` Join and merge [`Later`], `FR-DAT-016` External databases [`Later`], `FR-WFL-013` AI call/token/cost budgets [`Core MVP`, Phase 5], `FR-WFL-009` job cancellation, `FR-WFL-010` idempotency replay, and Pearson/Spearman correlation in `BENCH-001`.)*

- **Schema & Database Persistence (`0005_dataset_profiling_foundation`):**
  - Added [profiling_models.py](../../backend/src/analystflow/repositories/profiling_models.py) and Alembic revision [20261220_0005_dataset_profiling_foundation.py](../../backend/alembic/versions/20261220_0005_dataset_profiling_foundation.py):
    - `jobs` (project-owned pre-workflow and analytical job records with nullable `workflow_id`, status `queued`/`running`/`succeeded`/`failed`/`cancelled`, `fencing_token >= 1`, `attempt_count`, `max_attempts`, `row_version`, and safe error code/message fields).
    - `job_attempts` (per-attempt execution timestamps, `fencing_token`, and outcome metadata).
    - `dataset_profiles` (durable per-`dataset_version_id` profiling snapshot storing computed JSON summary, quality flags/indicators, sensitivity disclaimer, `row_count`, `column_count`, and execution timing).
  - Updated [identity.py](../../backend/src/analystflow/domain/identity.py) (`Permission.JOB_READ`, `Permission.JOB_WRITE`), [env.py](../../backend/alembic/env.py), and database/migration parity tests.
- **Read-Only Deterministic DuckDB Profiler ([tabular_profiler.py](../../backend/src/analystflow/services/tabular_profiler.py)):**
  - Executes inside an isolated in-memory DuckDB connection (`memory_limit='512MB'`, `threads=2`) reading finalized immutable `V1` Parquet strictly read-only (`V0` originals and `V1` bytes are never modified).
  - Computes dataset shape, missingness counts/rates, exact duplicate rows/rate, distinct cardinality + classification (`empty`, `constant`, `all_unique`, `high_cardinality`), descriptive statistics (`sum`, `mean`, `median`, `q25`, `q75`, `iqr`, `min`, `max`, `range`, population/sample variance & std dev, skewness) with strict finite-JSON sanitization (`None` preserved separately from `0`, `NaN`/`Infinity` rejected/omitted, explicit `undefined_explanations` for constant/`n=1`/`n<3` fields), `10`-bin histograms, categorical top-`10` frequencies, IQR/Z-score diagnostic outlier counts (flagging only; never mutating rows), temporal bounds, text type-ambiguity detection, and heuristic PII/sensitivity detection (`FR-DAT-014`) that forces `top_values_redacted=True` and omits raw sample values while attaching `SENSITIVITY_DISCLAIMER`.
- **Durable Job Orchestration & API Surface (`6` New Routes Across `19` OpenAPI Paths):**
  - [profiling.py (domain)](../../backend/src/analystflow/domain/profiling.py), [profiling_repository.py](../../backend/src/analystflow/repositories/profiling_repository.py), [profiling_service.py](../../backend/src/analystflow/services/profiling_service.py), [profiling.py (API)](../../backend/src/analystflow/api/v1/profiling.py), registered via [router.py](../../backend/src/analystflow/api/v1/router.py), [dependencies.py](../../backend/src/analystflow/api/dependencies.py), and [main.py](../../backend/src/analystflow/main.py).
  - Enforces single-worker analytical concurrency via `threading.Semaphore(settings.max_concurrent_analytical_jobs)`, atomic job claiming (`claim_queued_job`), fencing-token checked completion (`mark_job_succeeded`/`mark_job_failed`), and workspace-scoped ownership checks (`404` across tenants).
  - Snapshot updated in [openapi.foundation.json](../../contracts/openapi.foundation.json) and verified in [api-client-and-contracts.test.ts](../../frontend/tests/api-client-and-contracts.test.ts):
    - `GET /api/v1/dataset-versions/{version_id}/schema`
    - `POST /api/v1/dataset-versions/{version_id}/profile-jobs` (`202 Accepted`)
    - `GET /api/v1/dataset-versions/{version_id}/profile`
    - `GET /api/v1/dataset-versions/{version_id}/quality`
    - `GET /api/v1/jobs/{job_id}`
    - `GET /api/v1/jobs/{job_id}/attempts`

---

## 2. Verification & Persistent State

- **Persistent Local Database Preserved:** `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` remains untouched at revision `0003_workspace_project_foundation` (`65,536` bytes, `users=1`, `user_identities=1`, `workspaces=1`, `projects=0`). All `0005` migrations and Phase 4.5 tests ran strictly against isolated disposable `tmp_path` SQLite databases.
- **Automated Verification Coverage ([test_dataset_profiling_api.py](../../backend/tests/test_dataset_profiling_api.py)):**
  - `BENCH-001` numerical reference verification against [bench_001_clean_numerical.csv](../../benchmarks/fixtures/bench_001_clean_numerical.csv) & [bench_001_reference.json](../../benchmarks/reference_results/bench_001_reference.json).
  - `BENCH-002` quality edge cases (`exact_duplicate_rows`, constant-column null `skewness` with `undefined_explanations`, missingness, IQR outliers on `revenue_usd` and `units_sold`, strict finite JSON).
  - Heuristic PII/sensitivity redaction (`top_values_redacted=True`, zero raw email/SSN leakage in profile/quality/error payloads, `SENSITIVITY_DISCLAIMER` verified).
  - `n=1` sample-statistic safeguards and synthetic `10,000 x 20` profiling throughput (`<= 5.0s` `NFR-PER-001` bound).
  - Sequential `0004 <-> 0005` migration upgrade/downgrade parity, safe missing-`V1`-file failure without host path leakage, fencing-token state enforcement (including stale success and stale failure overwrite prevention via `mark_job_failed` return check), `upsert_profile` re-profiling update behavior, `V0`/`V1` byte immutability across profiling runs, and cross-tenant isolation (`404`).
- **Checkpoint B Validation Summary (`2026-12-21`, Windows / Python 3.13.5 / Node.js 24, all exit `0`):**
  - `scripts/check_secrets.py`: `SECRET_SCAN_STATUS=clean`; `scripts/export_openapi.py --check`: `OPENAPI_CONTRACT_PARITY=ok paths=19`; `git diff --check`: clean.
  - `uv lock --check` & `uv pip check`: `68` packages resolved/compatible; `ruff check . ../scripts` & `ruff format --check . ../scripts` (`94` files): clean; `pyright`: `0` errors; `pip-audit`: `0` known vulnerabilities (editable `analystflow-ai 0.1.0` skipped).
  - `pytest -v -m "not e2e" --cov=src/analystflow`: **`153 passed, 1 skipped, 1 warning`** in `78.59s`; **total coverage `90.55%`** (`>= 80.0%` gate; `api/v1/profiling.py` `100%`, `domain/profiling.py` `100%`, `repositories/profiling_models.py` `100%`, `repositories/profiling_repository.py` `97%`, `services/tabular_profiler.py` `92%`, `services/profiling_service.py` `87%`).
  - `pytest -m regression`: **`71 passed, 83 deselected, 1 warning`** in `47.00s`.
  - Frontend: `typecheck`, `lint`, `vitest` (`7` files, **`35/35` passed**), `npm audit --audit-level=moderate` (`0` vulnerabilities), `next build` (`16` routes), `npm run test:e2e` (**`7 passed`** in `10.5s`).
  - **Hosted CI #4 Evidence (`AnalystFlow AI CI #4` — Product Owner-Reported Overall Status Only):**
    - Workflow / Branch / Commit: `AnalystFlow AI CI #4` on `main` at *private-archive Phase 4.5 checkpoint*
    - Overall Outcome / Duration: `Success` (`2m 54s`), all `4/4` CI jobs passed.
    - **Verification Boundary:** Individual per-test stdout lines from Run #4 Linux logs were not directly inspected locally (`gh` CLI unavailable in this workspace), so overall CI workflow success is recorded distinctly from directly inspected per-test logs.
  - Known non-blocking notes: POSIX symlink test skipped locally on Windows; Starlette `httpx` deprecation warning in `TestClient`; DuckDB `enable_external_access` hardening noted as future defense-in-depth alongside `SEC-OS-01`; `100,000 × 20 <= 30s` profiling benchmark not yet run; `POST /api/v1/jobs/{id}/cancel` (`FR-WFL-009`), automatic retry re-dispatch, and `Idempotency-Key` deduplication (`FR-WFL-010`) remain deferred.
- **Explicit Exclusions Preserved:** Preprocessing transformations, statistical/ML tool execution, AI analytical workflows, frontend UI implementation (`frontend/src/`), deferred Phase A frontend enhancements, and unauthorized dependency additions (`backend/pyproject.toml` and `backend/uv.lock` unchanged).
