# AnalystFlow AI — Phase 4.6 Implementation Evidence

> **Status:** **Phase 4.6 CI #2 Failure Remediation complete locally — awaiting Product Owner review gate (do not commit/push or begin Phase 4.7 yet)**
> **Preceding Public Release Checkpoint:** `1092a59a8cb62337f11afb7255469dd7c7e8ff20` (`AnalystFlow AI CI #1` Product Owner-reported overall `Success`, `4/4` jobs passed, `2m 55s` on `ubuntu-latest`).
> **Phase 4.6 Commit Under Remediation:** `670e5f2bb4d797b0868becc847663fb3c066ee0f` (`AnalystFlow AI CI #2` failed Playwright job on `ubuntu-latest`: `7 passed, 2 failed`).
> **Baseline Preservation Notice:** All `21` approved Phase 1/2 baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), root `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `backend/alembic/`, `backend/pyproject.toml`, `backend/uv.lock`, `frontend/package.json`, `frontend/package-lock.json`, `.github/workflows/ci.yml`, `docs/implementation/FRONTEND_EXPERIENCE_WORKSTREAM.md`, and the original private `analystflow-ai` archive remain untouched. During CI #2 remediation, `backend/src/analystflow/api/dependencies.py` was modified to resolve a confirmed nested SQLAlchemy `QueuePool` self-deadlock (no API contract or dependency changes).

---

## 1. Phase 4.5 Closure Review & Roadmap Alignment

- **Phase 4.5 Closure Verified:** Durable profiling jobs (`jobs`, `job_attempts`, `dataset_profiles`, migration `0005`), read-only DuckDB `:memory:` profiler, PII redaction, fencing-checked success/failure handlers, and `19` OpenAPI paths are live and verified in both private-archive CI #4 (`4/4` jobs, `2m 54s`) and initial public OSS release CI #1 (`1092a59`, `4/4` jobs, `2m 55s`).
- **Roadmap Alignment (`MVP_SCOPE.md` V0.2 / Work Package 03 & `REQUIREMENTS_REGISTER.md`):**
  - **In scope (`Core MVP`, zero conflict with deferred Phase A UX enhancements):** `UI-008` *(schema, data-quality, and version-history tabs; **row-level tabular preview `FR-DAT-006` intentionally omitted & honestly disclosed because no backend preview endpoint exists yet**)*, plus frontend integration for existing `FR-DAT-001`–`FR-DAT-003`, `FR-DAT-007`–`FR-DAT-009`, `FR-DAT-014`, `FR-PRE-001`, `FR-PRE-004`, `FR-WFL-005` (job status polling), `FR-WFL-008` (attempt ledger inspection), and `NFR-PRV-008` (PII redaction display & disclaimer).
  - **Explicitly excluded:** New npm/Python dependencies (`0` added), unapproved backend endpoints (including `FR-DAT-006` row preview), preprocessing mutations, enabled analytical tools, AI analyst agents, decorative Phase A motion/SpotlightCard enhancements, and persistent local database migration.
- **README Hygiene Fix:** Corrected clone instruction directory from `cd analystflow-ai` to `cd analystflow-ai-oss` and recorded public repository `AnalystFlow AI CI #1` (`1092a59`, `4/4` jobs, `2m 55s`).

---

## 2. Implemented BFF Routes, Contracts & UI Components

### 2.1 Same-Origin BFF Routes (`12` New Routes Under `frontend/src/app/api/bff/v1/`)
All routes enforce SSRF loopback origin validation, UUID parameter validation (`422`), unexpected `Authorization` header rejection (`401`), `Sec-Fetch-Site` / `Origin` / `Referer` CSRF checks (`403`), header stripping, `redirect: "manual"`, and `Cache-Control: no-store`:
- `projects/[projectId]/datasets/route.ts` (`GET` paginated list, `POST` bounded `multipart/form-data` upload with `25 MiB + 1 MiB` framing cap, boundary preservation, `415`/`413` guards, `60s` timeout)
- `datasets/[datasetId]/route.ts` (`GET`)
- `datasets/[datasetId]/worksheets/route.ts` (`GET`)
- `datasets/[datasetId]/worksheet-selections/route.ts` (`POST` JSON, `60s` timeout)
- `datasets/[datasetId]/versions/route.ts` (`GET`)
- `dataset-versions/[versionId]/route.ts` (`GET`)
- `dataset-versions/[versionId]/schema/route.ts` (`GET`)
- `dataset-versions/[versionId]/profile-jobs/route.ts` (`POST` JSON, `202 Accepted`)
- `dataset-versions/[versionId]/profile/route.ts` (`GET`, scoped `4 MiB` response cap for wide 100-column profiles; default `1 MiB` cap preserved on all other routes)
- `dataset-versions/[versionId]/quality/route.ts` (`GET`)
- `jobs/[jobId]/route.ts` (`GET`)
- `jobs/[jobId]/attempts/route.ts` (`GET`)

### 2.2 Typed Contracts, Query Keys & API Client
- [dataset.ts](../../frontend/src/types/dataset.ts) — strict TypeScript interfaces and runtime validators matching `contracts/openapi.foundation.json` (zero extra packages).
- [keys.ts](../../frontend/src/lib/query/keys.ts) — `userId` + `workspaceId` scoped keys for `datasets`, `datasetVersions`, and `jobs`.
- [server-proxy.ts](../../frontend/src/lib/bff/server-proxy.ts) — added `forwardMultipartUploadToBackend` and optional `timeoutMs`/`maxResponseBytes` parameters on `forwardJsonToBackend`.
- [client.ts](../../frontend/src/lib/api/client.ts) — added built-in `XMLHttpRequest` `uploadDataset` for real byte-level upload progress (`loaded`/`total`/`percent`) without auto-retry, plus typed methods for all dataset, worksheet, version, schema, profiling, quality, and job endpoints.

### 2.3 Dataset Workspace UI (`frontend/src/components/datasets/`)
Mounted exclusively on `/projects/[id]/dataset` via [project-detail-shell.tsx](../../frontend/src/components/projects/project-detail-shell.tsx) (other 6 sections unchanged):
- [dataset-upload-panel.tsx](../../frontend/src/components/datasets/dataset-upload-panel.tsx) — `.csv`/`.xlsx` upload form, client size/extension hint (backend authoritative), real byte progress bar (`role="progressbar"`), explicit validation/server `ProblemDetails` errors (`code`, `detail`, `request_id`), and immutable `V0` confirmation.
- [worksheet-selector.tsx](../../frontend/src/components/datasets/worksheet-selector.tsx) — read-only XLSX worksheet table, sheet radio selection, `0`–`500` header row input, `V1` materialization confirmation preserving `V0`.
- [dataset-profile-panel.tsx](../../frontend/src/components/datasets/dataset-profile-panel.tsx) — durable `202` profiling trigger, `1,200 ms` job status polling (`queued`/`running` → `succeeded`/`failed`/`cancelled`), `fencing_token` & `attempt_count`/`max_attempts`, expandable attempt ledger, summary KPIs, per-column stats with `undefined_explanations`, zero-dependency CSS bars for `10`-bin histograms and `top_values`, **`Values redacted (potential PII)`** warning when `top_values_redacted === true`, and backend `sensitivity_disclaimer`.
- [dataset-quality-panel.tsx](../../frontend/src/components/datasets/dataset-quality-panel.tsx) — icon+label `quality_status` pill, categorized indicator lists (`empty`, `constant`, `high_missingness`, `any_missingness`, `outlier_iqr`, `outlier_zscore`, `type_ambiguity`, `potential_pii`), structured `flags` list, and `sensitivity_disclaimer`.
- [dataset-workspace.tsx](../../frontend/src/components/datasets/dataset-workspace.tsx) — paginated dataset table, dataset detail panel with `Versions & Lineage`, `Schema`, `Profile`, `Data Quality`, and `Worksheets` (XLSX) tabs, and honest `FR-DAT-006` row-preview notice.

---

## 3. Validation Gate Results (`2026-12-21`, Windows / Python 3.13.5 / Node.js 24)

| Gate | Exit | Observed Result |
| --- | --- | --- |
| `scripts/check_secrets.py` | `0` | `SECRET_SCAN_STATUS=clean` |
| `scripts/export_openapi.py --check` | `0` | `OPENAPI_CONTRACT_PARITY=ok paths=19` |
| `git diff --check` | `0` | Clean |
| `uv lock --check` & `uv pip check` | `0` | `68` packages resolved & compatible |
| `ruff check . ../scripts` & `ruff format --check . ../scripts` | `0` | `All checks passed!`, `94 files already formatted` |
| `pyright` | `0` | `0 errors, 0 warnings, 0 informations` |
| `pip-audit --local --progress-spinner off` | `0` | `No known vulnerabilities found` *(editable `analystflow-ai 0.1.0` skipped)* |
| `pytest -q -m "not e2e" --cov=src/analystflow` | `0` | **`153 passed, 1 skipped, 1 warning`**; **total coverage `90.55%`** |
| `pytest -m regression` | `0` | **`71 passed, 83 deselected, 1 warning`** in `65.60s` |
| `npm run typecheck` | `0` | Clean |
| `npm run lint` | `0` | Clean |
| `npm run test` (Vitest) | `0` | **`9` test files, `44/44` passed** (includes streaming `26 MiB` `413` cap without `Content-Length`, `1 MiB` default vs. `4 MiB` `/profile` upstream response caps, polling unmount cleanup, `dataset-workspace`, OpenAPI parity, and existing suites) |
| `npm audit --audit-level=moderate` | `0` | `found 0 vulnerabilities` |
| `npm run build` | `0` | Production build compiled (`28` routes) |
| `npm run test:e2e` (Playwright, isolated temp SQLite `0005`) | `0` | **`9 passed` in `16.3s`** (includes live **`E2E-DAT-01`**: CSV upload → schema → DuckDB profiling → attempt ledger → quality flags → desktop/tablet/mobile zero overflow; and live **`E2E-DAT-02`**: multi-sheet XLSX upload → worksheet selection `Orders` header row `1` → `V1` `4 × 3` → schema → DuckDB profiling → `DUPLICATE_ROWS` + live BFF `401`/`403`/`415`/`422` guards) |

### Persistent State & Isolation Verified
- **Persistent local SQLite DB (`%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db`):** Inspected read-only — untouched at revision `0003_workspace_project_foundation`.
- **Original private repository (`analystflow-ai`):** Untouched at `c706dcfe2fb9e9ed2df399fa072b460c5de88710` (`## main...origin/main`, clean).

---

## 4. Hosted CI #2 Failure Remediation (`2026-12-21`)

### 4.1 Confirmed CI #2 Failure Evidence (`commit 670e5f2`, Ubuntu Linux, 1 worker)
Extracted and inspected both diagnostic archives outside the tracked repository:
- `logs_137204298224.zip` → `End-to-End Playwright & Accessibility Foundation Suite/9_Run isolated Playwright E2E workflow suite.txt`
- Playwright failure artifacts ZIP → `error-context.md` and `test-failed-1.png` for both failed tests

| Time (UTC) | Test | CI #2 Result | Duration | Diagnostic Observation |
| --- | --- | --- | --- | --- |
| `10:33:44.978`–`10:33:49.265` | `E2E-APP-01`, `E2E-APP-02`, `E2E-SEC-01`, `E2E-ACC-01`, `E2E-DAT-01` | Pass | `0.3s`–`2.3s` | Preceding tests completed normally. |
| `10:34:05.088` | **`E2E-DAT-02`** (`dataset-workflow.e2e.spec.ts:181`) | **Fail** | `15.8s` | `getByText('4 × 3')` timed out (`15_000ms`). `error-context.md` and `test-failed-1.png` show `synthetic_orders.xlsx` uploaded at `2026-12-21T10:33:49.857962Z`, **`Versions & Lineage` tab `[selected]`**, **`status: pending`**, **`active_version_id: Pending`**, and **`No materialized V1 versions yet`**. Line 180 (`getByText("V1", { exact: false }).first()`) passed falsely because `"V1"` matched `"No materialized V1 versions yet"` / `"Row v1"`. |
| `10:34:13.596` | **`E2E-INT-01`** (`foundation-integration.e2e.spec.ts:27`) | **Fail** | `8.1s` | `POST /api/bff/v1/projects` expected `201`, received **`504`** (matching Next.js BFF `UPSTREAM_TIMEOUT_MS = 8000` in `server-proxy.ts`). Screenshot is blank white because seeding runs before `page.goto("/projects")`. |
| `10:34:20.162` | `E2E-SEC-02` | Pass | **`6.3s`** | Normally `~52–74ms` locally; stalled until `~10:34:20` (~`30.0s` total elapsed stall from `~10:33:50`). |
| `10:34:20.952` | `E2E-ACC-02` | Pass | `738ms` | Recovered immediately after stall cleared. |

### 4.2 Root Cause Analysis
- **Primary Shared Root Cause (Proven Locally via Pool Diagnostic):** Nested SQLAlchemy `QueuePool` self-deadlock.
  - `backend/src/analystflow/api/dependencies.py` previously declared `session: Session = Depends(get_db_session)` on `get_current_user`. FastAPI holds yield-dependency sessions open until after the route response finishes, even though `get_current_user` only performs a short read to resolve `AuthenticatedUser`.
  - Every dataset and profiling route (`datasets.py`, `profiling.py`) then calls service methods (`DatasetIngestionService`, `DatasetProfilingService`) that open additional `session_scope` / `immediate_write_session_scope` connections via `self._session_factory`.
  - Confirmed locally via pool event tracing: `POST /projects/{pid}/datasets`, `GET /datasets/{id}/worksheets`, and `POST /datasets/{id}/worksheet-selections` each held **`max_in_flight = 2`** DB connections concurrently.
  - Against `engine.py`'s file-backed SQLite `QueuePool(pool_size=2, max_overflow=2)` (`4` total connections, default `pool_timeout = 30s`), an 8-way concurrent burst reproduced **exact deadlock**: 4 requests logged `current_user_resolved`, consumed 100% of the pool, and blocked indefinitely trying to acquire a 2nd connection until `httpx.ReadTimeout` fired.
- **How Failure A (`E2E-DAT-02`) Manifested:**
  - `POST /worksheet-selections` returned `201` (confirmed by `Versions & Lineage` becoming `[selected]` in `handleWorksheetSelected`), triggering overlapping refetches for `versions`, `list`, and a redundant `queryKeys.datasets.all` invalidation in `dataset-workspace.tsx`.
  - While refetches stalled behind the exhausted pool, `DatasetDetailPanel` kept showing cached `status: pending` and `No materialized V1 versions yet` (because `versionsQuery.isPending` was `false` after the initial empty fetch), so `4 × 3` never appeared within `15s` (and `client.ts` `DEFAULT_TIMEOUT_MS = 8000` with `retryable: method === "GET"` retried once, keeping `versionsQuery.isError === false` past `15s`).
  - Line 180's weak locator `getByText("V1", { exact: false }).first()` masked the missing row.
- **How Failure B (`E2E-INT-01`) Manifested:**
  - Immediately after `E2E-DAT-02` timed out at `10:34:05.088`, the pool remained deadlocked, causing `E2E-INT-01`'s `POST /api/bff/v1/projects` to wait `8.0s` and return BFF `504` at `10:34:13.596`.
  - `E2E-SEC-02` then stalled for `6.3s` until the `30.0s` SQLAlchemy `QueuePool` timeout fired (~`10:34:20`) and released the deadlocked threads.
- **Confirmed Findings vs. Hypothesis Boundary:**
  - **Confirmed locally:** nested `max_in_flight = 2` checkouts, deterministic `QueuePool(pool_size=2, max_overflow=2)` deadlock under concurrent requests, false-positive `"V1"` assertion in `E2E-DAT-02`, redundant `queryKeys.datasets.all` invalidation, and stale empty-versions flash during refetch.
  - **Not directly observable from CI #2 artifacts:** Because `frontend/scripts/run-e2e.mjs` previously deleted `backend.log` without printing its tail on failure, the exact 4 concurrent request IDs on the hosted Ubuntu Linux runner were not captured in CI #2 logs. Local Windows `npm run test:e2e` passed `9/9 (18.6s)` even before the fix due to timing differences; `diag_pool.py` deterministically reproduced the underlying deadlock.

### 4.3 Exact Files Changed & Fixes Applied
| File | Change |
| --- | --- |
| `backend/src/analystflow/api/dependencies.py` | Removed `Depends(get_db_session)` from `get_current_user`; now authenticates the request first (so `401` rejections never touch the DB pool), checks `app.state.session_factory` (`503` if uninitialized), and opens/closes a short-lived `Session` strictly around `resolve_authenticated_user(...)`. Max concurrent DB connections per request is now `1` across all routes. |
| `frontend/src/components/datasets/dataset-workspace.tsx` | Removed redundant `queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all })` from `invalidateProjectDatasets()` (keeping targeted `list` and `versions` invalidations). Show `<LoadingState label="Loading dataset versions" />` when `versionsQuery.isPending \|\| (versions.length === 0 && versionsQuery.isFetching)` to prevent flashing stale `"No materialized V1 versions yet"` during refetch. |
| `frontend/tests/e2e/dataset-workflow.e2e.spec.ts` | Strengthened `E2E-DAT-02` step 5 to assert a single `Versions & Lineage` table row containing both `^V1\b` and exact `"4 × 3"` cells (eliminating the false-positive substring match). |
| `frontend/scripts/run-e2e.mjs` | On non-zero Playwright exit, print bounded tails (last `4000` chars) of `backend.log` and `frontend.log` before temp-directory cleanup so hosted CI failures retain server diagnostics. |
| `backend/tests/test_dataset_pool_concurrency.py` | Added 3 `@pytest.mark.regression` tests: `max_in_flight == 1` across auth + project + XLSX upload + worksheets + selection + versions + list + profiling + `0` checkouts on `401`; `503` when `session_factory` is uninitialized; and 8-way concurrent `uvicorn` burst against file-backed SQLite `QueuePool(pool_size=2, max_overflow=2)` returning all `200`/`201`. |
| `frontend/tests/dataset-workspace.test.tsx` | Added regression test verifying loading state (never stale empty state) while post-selection `versions` refetch is pending, transition to `4 × 3` upon resolution, and absence of redundant `["datasets"]` broad invalidation. |
| `docs/implementation/PHASE_4_6_IMPLEMENTATION_EVIDENCE.md` | Recorded CI #2 evidence, root causes, fixes, regression tests, validation outputs, 3× E2E stability runs, and remaining limitations. |

No timeouts were increased, no blanket retries were added, no tests were skipped, no assertions were weakened, no dependencies or lockfiles were modified, and all auth/authz, CSRF, upload limits (`25 MiB + 1 MiB`), response-size caps (`1 MiB` / `4 MiB` `/profile`), tenant isolation, immutable `V0`/`V1` lineage, and API contracts remain unchanged.

### 4.4 Post-Remediation Validation Results (`2026-12-21`, Windows / Python 3.13.5 / Node.js 24)

| Gate | Exit | Observed Result |
| --- | --- | --- |
| `uv lock --check` & `uv pip check` | `0` | `68` packages resolved & compatible |
| `ruff check . ../scripts` & `ruff format --check . ../scripts` | `0` | `All checks passed!`, `95 files already formatted` |
| `pyright` | `0` | `0 errors, 0 warnings, 0 informations` |
| `pytest -v -m "not e2e" --cov=src/analystflow` | `0` | **`156 passed, 1 skipped, 1 warning`**; **total coverage `90.57%`** |
| `pytest -m regression` | `0` | **`74 passed, 83 deselected, 1 warning`** in `53.82s` |
| `pip-audit --local --progress-spinner off` | `0` | `No known vulnerabilities found` *(editable `analystflow-ai 0.1.0` skipped)* |
| `npm run typecheck` & `npm run lint` | `0` | Clean |
| `npm run test` (Vitest) | `0` | **`9` test files, `45/45` passed** in `10.59s` |
| `npm audit --audit-level=moderate` | `0` | `found 0 vulnerabilities` |
| `npm run build` | `0` | Production build compiled (`28` routes) |
| `scripts/check_secrets.py` | `0` | `SECRET_SCAN_STATUS=clean` |
| `scripts/export_openapi.py --check` | `0` | `OPENAPI_CONTRACT_PARITY=ok paths=19` |
| `git diff --check` | `0` | Clean |
| Protected files diff | `0` | Empty (baselines, `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, lockfiles, `FRONTEND_EXPERIENCE_WORKSTREAM.md` untouched) |

#### Three Sequential Full Playwright E2E Stability Runs (Isolated SQLite `0005`, 1 worker)
| Run | Result | Total | `E2E-DAT-01` | `E2E-DAT-02` | `E2E-INT-01` | `E2E-SEC-02` |
| --- | --- | --- | --- | --- | --- | --- |
| Run 1 | `9 passed` | `17.0s` | `3.2s` | `3.9s` | `1.5s` | `74ms` |
| Run 2 | `9 passed` | `17.4s` | `3.4s` | `3.9s` | `1.4s` | `54ms` |
| Run 3 | `9 passed` | `15.8s` | `3.0s` | `3.7s` | `1.4s` | `52ms` |

### 4.5 Resource & Repository State
- **Resources at completion:** `30.52 GB` free disk on `C:`, `4.02 GB` free RAM / `15.89 GB` total.
- **Persistent local SQLite DB (`%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db`):** Read-only verified — `65,536` bytes, revision `0003_workspace_project_foundation`, `users=1, user_identities=1, workspaces=1, projects=0`.
- **Original private repository (`analystflow-ai`):** Clean at `c706dcfe2fb9e9ed2df399fa072b460c5de88710` (`## main...origin/main`).
- **Active repository (`analystflow-ai-oss`):** `main` at `670e5f2bb4d797b0868becc847663fb3c066ee0f` with only the uncommitted remediation files listed above (nothing staged, committed, or pushed).

---

## 5. Known Limitations & Deferred Items
- **Hosted Ubuntu Linux verification pending:** All remediation validation above ran locally on Windows (`win32`). **This does not claim hosted Linux verification**; Phase 4.7 remains blocked until the approved commit passes all four hosted GitHub Actions jobs on `ubuntu-latest`.
- **Row-level dataset preview (`FR-DAT-006`)** is not yet implemented on the backend and is honestly noted as pending in the Dataset UI.
- **React `act(...)` stderr warning** appears in the Vitest fake-timer polling cleanup test (`dataset-workspace.test.tsx`); assertion passes cleanly (`45/45`).
- **Pre-existing non-blocking warnings/skips:** POSIX symlink test skipped locally on Windows (covered in hosted `ubuntu-latest` CI); Starlette `httpx` notice in `TestClient`; `eslint@9.39.5` deprecation notice.
- **Backend features remaining deferred:** preprocessing transformations, enabled statistical/business/ML tools, job cancellation (`FR-WFL-009`), automatic retry re-dispatch, `Idempotency-Key` replay (`FR-WFL-010`), hosted OIDC/PostgreSQL/encryption at rest, OS worker sandboxing (`SEC-OS-01`), AI orchestration (Phase 5), and reports/passports (Phase 7).
