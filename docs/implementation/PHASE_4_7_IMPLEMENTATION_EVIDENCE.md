# AnalystFlow AI — Phase 4.7 Implementation Evidence

> **Status:** **Phase 4.7 Dataset Explorer & Row-Level Data Preview finalized locally in `analystflow-ai-oss` (`2026-12-22`) — ready for checkpoint commit/push**
> **Preceding Checkpoint:** `a1da30d1ef03245ae3861e4a09730b1f299fecaa` — Product Owner-reported `AnalystFlow AI CI #3` on `main`: **Success**, **`4/4` jobs passed**, duration **`3m 3s`** *(raw individual Linux per-test stdout logs were not directly inspected locally).*
> **Baseline Preservation Notice:** All approved Phase 1/2 baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), root `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `backend/alembic/`, `backend/pyproject.toml`, `backend/uv.lock`, `frontend/package.json`, `frontend/package-lock.json`, `.github/workflows/ci.yml`, `docs/implementation/FRONTEND_EXPERIENCE_WORKSTREAM.md`, the persistent local database (`0003_workspace_project_foundation`), and the original private `analystflow-ai` archive remain untouched.

---

## 1. Requirement Traceability & Scope Compliance

- **Implemented Core MVP Requirements:**
  - **`FR-DAT-006`** *(Record preview)* — Paginated, bounded, read-only row preview from immutable Parquet versions with headers, datatypes, and exact values; never exposed to external LLMs.
  - **`UI-008`** *(Dataset Explorer views)* — Added dedicated `Data Preview` tab alongside `Versions & Lineage`, `Schema`, `Profile`, `Data Quality`, and `Worksheets`, and removed the prior `FR-DAT-006` pending-endpoint notice.
  - **`NFR-PRV-001` / `FR-DAT-014` / `NFR-PRV-008`** *(Privacy & heuristic sensitivity flagging)* — Optional enrichment of preview column metadata with `logical_type` and `potential_pii` when profiled, prominent `sensitivity_disclaimer`, `Cache-Control: no-store`, and zero logging of cell values.
- **Planned Verification IDs Mapped:** `UAT-002`, `UAT-028`, `SEC-TENANT`, `SEC-PRIV` (subset exercised locally via synthetic fixtures; full hosted CI & remaining UAT suites remain separate).
- **Explicitly Excluded:** Database migrations (`0` added), arbitrary SQL console, cell editing, preprocessing mutations, enabled analytical tools, AI orchestration, Phase A decorative UX enhancements, and new Python/npm dependencies (`0` added).

---

## 2. Backend & API Implementation (`20` OpenAPI Paths)

### 2.1 Endpoint Contract (`GET /api/v1/dataset-versions/{version_id}/preview`)
Aligned with `API_SPECIFICATION.md` (`Core MVP`, `Auth + Ownership + Bounded Rows`) and `FRONTEND_ARCHITECTURE.md`:
- **Query Parameters:** `cursor` (`str | None`, `max_length=128`, opaque base64url `p1:<non-neg-int>`, strict canonical check rejecting negative/leading-zero/malformed cursors with `422`), `limit` (`int`, **default `50`**, **min `1`**, **max `200`**).
- **Response (`DatasetVersionPreviewResponse`):** `dataset_version_id`, `dataset_id`, `version_number`, `columns[]` (`name`, `dtype`, `nullable`, optional `logical_type`, optional `potential_pii`), `items[]` (`row_index`, `values[]` ordered identically to `columns`), `offset`, `limit`, `returned_rows`, `total_rows`, `cursor`, `previous_cursor`, `has_more`, `truncated_cells_count`, `sensitivity_disclaimer`.
- **Headers:** `Cache-Control: no-store, max-age=0`, `Pragma: no-cache`, `X-Request-ID`.

### 2.2 Safe Read-Only Parquet Engine (`tabular_preview.py` & `profiling_service.py`)
- **Storage & Integrity Verification:** Short-lived DB session verifies active owned workspace (`Permission.DATASET_READ`), `dataset_version` ownership (`404` across tenants), and `artifact` availability (`409 ARTIFACT_INTEGRITY_FAILURE` if missing or non-`available`). Releases DB session **before** file I/O. Calls `self._adapter.verify_hash(...)` (size + SHA-256) and `self._adapter.inspect_finalized_file(...)` — corrupted, bit-flipped, or missing files return sanitized `409 ARTIFACT_INTEGRITY_FAILURE` with zero host path leakage.
- **DuckDB Isolation & Bounds:** In-memory read-only connection (`SET memory_limit = '256MB'`, `SET threads = 1`, `SET preserve_insertion_order = true`), parameterized `SELECT <quoted DESCRIBE cols> FROM src LIMIT ? OFFSET ?` (never loads full datasets into Python memory; zero user-controlled SQL). Connection closed unconditionally in `finally`.
- **Precision-Safe Cell Serialization:**
  - `None`/`pd.NA`/`pd.NaT` → JSON `null`
  - `bool`/`np.bool_` → JSON `true`/`false`
  - `int`/`np.integer` → JSON number when `|v| <= 9007199254740991`, else exact decimal string (prevents IEEE-754 JS precision loss)
  - `Decimal` → exact normalized decimal string (`normalize_decimal`)
  - `float`/`np.floating` → finite float (`-0.0` → `0.0`), non-finite → `"NaN"` / `"Infinity"` / `"-Infinity"` (never invalid JSON or conflated with `null`)
  - `datetime`/`date`/`time`/`timedelta` → canonical UTC ISO-8601 (`format_utc_timestamp`) or ISO string
  - `bytes` → UTF-8 replacement string; `str` → Unicode preserved, capped at `1,024` chars with `…` suffix (`truncated_cells_count` incremented)
- **Response Size Limit:** Enforces `3 MiB` serialized backend row-payload cap (`422 PREVIEW_RESPONSE_TOO_LARGE` when exceeded).
- **Privacy & Logging:** Emits `dataset_preview_served` with IDs and pagination counts only; **never logs cell values**.

---

## 3. Frontend & BFF Integration

- **BFF Proxy (`GET /api/bff/v1/dataset-versions/[versionId]/preview`):** Validates UUID (`422`), rejects unexpected `Authorization` headers (`401`), enforces `validatePaginationParams(..., maxLimit = 200)` (`422` for `limit > 200` or malformed `cursor`), keeps default `maxLimit = 100` on all existing routes, applies scoped `4 MiB` response cap (`1 MiB` default preserved elsewhere), `15s` timeout, `redirect: "manual"`, and `Cache-Control: no-store`.
- **Data Preview UI (`DatasetPreviewPanel`):** Mounted inside the `Data Preview` tab of `/projects/[id]/dataset` keyed by `effectiveVersionId` (cleanly resets cursor on version switch). Features:
  - Accessible `<table>` with `<caption>`, `scope="col"` headers, datatype & logical-type labels, sticky `#` row-number column, and `role="region"` horizontal scroll container (`overflow-x-auto`, zero page-level overflow at `1440px`, `768px`, and `375px`).
  - Distinct visual rendering for `NULL` (`Missing value` badge), `(empty)` string, `true`/`false`, monospace numbers, and Unicode text.
  - Heuristic `Potential PII` column badge and `sensitivity_disclaimer` when profiled; `profiling` completion invalidates `preview` query cache automatically.
  - Page-size selector (`25`, `50`, `100`, `200`; default `50`), `Previous` / `Next` pagination, `Refresh`, range summary, truncation indicator, loading, empty, error (with `code` & `request_id`), and `ARTIFACT_INTEGRITY_FAILURE` unavailable-version states.
  - Request cancellation via `AbortSignal` and `userId` + `workspaceId` scoped query keys; `app-providers.tsx` cancels and removes `projects`, `datasets`, `datasetVersions`, and `jobs` caches whenever identity or workspace scope changes or becomes unavailable.
  - Actionable oversized-response recovery (`PREVIEW_RESPONSE_TOO_LARGE` / `UPSTREAM_RESPONSE_TOO_LARGE`) renders an explicit message to reduce rows per page with inline page-size `<select>`, quick `Try 25 rows/page` button (when `limit > 25`), and `Retry`.
- **Removed Old Disclosure:** Removed the `"FR-DAT-006 is pending backend endpoint support"` banner now that live row-level preview is implemented and verified.

---

## 4. Exact Changed-File Inventory

### New Files (`6`)
- `backend/src/analystflow/services/tabular_preview.py`
- `backend/tests/test_dataset_preview_api.py`
- `frontend/src/app/api/bff/v1/dataset-versions/[versionId]/preview/route.ts`
- `frontend/src/components/datasets/dataset-preview-panel.tsx`
- `frontend/tests/dataset-preview.test.tsx`
- `docs/implementation/PHASE_4_7_IMPLEMENTATION_EVIDENCE.md`

### Modified Files (`17`)
- `backend/src/analystflow/core/errors.py` (`ArtifactIntegrityError`)
- `backend/src/analystflow/domain/profiling.py` (`DatasetVersionPreviewResponse` & preview constants)
- `backend/src/analystflow/services/profiling_service.py` (`encode_preview_cursor`, `decode_preview_cursor`, `preview_dataset_version`)
- `backend/src/analystflow/api/v1/profiling.py` (`GET /dataset-versions/{version_id}/preview`)
- `backend/tests/test_api_foundation.py` (added preview route to exact OpenAPI path set)
- `contracts/openapi.foundation.json` (regenerated: `20` paths)
- `frontend/src/components/providers/app-providers.tsx` (purge `datasets`, `datasetVersions`, and `jobs` caches on identity/workspace scope switch)
- `frontend/src/lib/bff/server-proxy.ts` (optional `maxLimit = 100` parameter on `validatePaginationParams`)
- `frontend/src/types/dataset.ts` (preview interfaces & strict runtime validator)
- `frontend/src/lib/query/keys.ts` (`datasetVersions.preview` key)
- `frontend/src/lib/api/client.ts` (`getDatasetVersionPreview`)
- `frontend/src/components/datasets/dataset-workspace.tsx` (`Data Preview` tab; removed old pending notice)
- `frontend/src/components/datasets/dataset-profile-panel.tsx` (invalidate `preview` on profiling success)
- `frontend/tests/api-client-and-contracts.test.ts` (added preview route to parity assertion)
- `frontend/tests/dataset-workspace.test.tsx` (verified `Data Preview` tab & removed pending notice)
- `frontend/tests/e2e/dataset-workflow.e2e.spec.ts` (updated `E2E-DAT-01`/`E2E-DAT-02`; added `E2E-DAT-03`)
- `README.md` (recorded Phase 4.6 CI #3 closure & Phase 4.7 implementation status)

---

## 5. Validation Results (`2026-12-21`, Windows / Python 3.13.5 / Node.js 24)

| Gate | Exit | Observed Result |
| --- | --- | --- |
| `uv lock --check` & `uv pip check` | `0` | `68` packages resolved & compatible |
| `ruff check . ../scripts` & `ruff format --check . ../scripts` | `0` | `All checks passed!`, `97 files already formatted` |
| `pyright` | `0` | `0 errors, 0 warnings, 0 informations` |
| `pytest -v -m "not e2e" --cov=src/analystflow` | `0` | **`161 passed, 1 skipped, 1 warning`**; **total coverage `90.56%`** (`tabular_preview.py`: `86%`, `profiling_service.py`: `88%`) |
| `pytest -m regression` | `0` | **`79 passed, 83 deselected, 1 warning`** in `55.79s` |
| `pip-audit --local --progress-spinner off` | `0` | `No known vulnerabilities found` *(editable `analystflow-ai 0.1.0` skipped)* |
| `npm run typecheck` & `npm run lint` | `0` | Clean |
| `npm run test` (Vitest) | `0` | **`10` test files, `50/50` passed** in `11.37s` |
| `npm audit --audit-level=moderate` | `0` | `found 0 vulnerabilities` |
| `npm run build` | `0` | Production build compiled (`29` routes) |
| `npm run test:e2e` (Playwright, isolated SQLite `0005`, 1 worker) | `0` | **`10 passed` in `19.9s`** (all `9` existing tests preserved + **`E2E-DAT-03`**: 60-row CSV preview, Unicode `Zürich`, `NULL` badge, page size `25`, `Next`/`Previous`, zero horizontal overflow at `1440`/`768`/`375px`, and version switching to second dataset) |
| `scripts/check_secrets.py` | `0` | `SECRET_SCAN_STATUS=clean` |
| `scripts/export_openapi.py --check` | `0` | `OPENAPI_CONTRACT_PARITY=ok paths=20` |
| `git diff --check` | `0` | Clean |
| Protected files diff | `0` | Empty |

### `100,000 × 100` Synthetic Preview Benchmark (`FR-DAT-006` / `BENCH-009`)
Measured end-to-end via FastAPI `TestClient` against a disposable SQLite DB and temporary storage **with full SHA-256 + byte-size verification (`verify_hash`), read-only DuckDB Parquet query, precision-safe serialization, and JSON encoding enabled** (no security controls weakened).
- **Environment:** `Windows-11-10.0.26300-SP0`, Python `3.13.5`, DuckDB `2.0.1`, `8` logical CPUs.
- **Fixture:** Synthetic mixed-type (`BIGINT`, `DOUBLE` w/ nulls, `BOOLEAN`, `DATE`, `VARCHAR` w/ nulls) **`100,000 × 100`** Parquet (`18,446,754` bytes / **`17.59 MiB`**, generated in `1,466.96 ms`).
- **Target (`ACCEPTANCE_CRITERIA.md`):** `≤ 2,000 ms` (`2 s`) per dataset preview.

| Case | `limit` | `offset` | Payload | Elapsed (ms) | Target (`≤ 2,000 ms`) |
| --- | --- | --- | --- | --- | --- |
| Cold first page | `50` | `0` | `54.72 KiB` | **`372.22`** | Pass |
| Warm first page | `50` | `0` | `54.72 KiB` | **`257.33`** | Pass |
| Warm middle page | `50` | `50,000` | `61.08 KiB` | **`236.40`** | Pass |
| Warm final page | `50` | `99,950` | `63.17 KiB` | **`527.90`** | Pass |
| Warm max page | `200` | `0` | `197.32 KiB` | **`347.84`** | Pass |
| Warm max middle page | `200` | `50,000` | `216.39 KiB` | **`283.57`** | Pass |
| Warm max final page | `200` | `99,800` | `222.08 KiB` | **`294.90`** | Pass |

- **5× repeat (`limit=50`, `offset=0`):** `[199.14, 214.3, 215.22, 268.86, 404.64]` ms → min **`199.14 ms`**, median **`215.22 ms`**, max **`404.64 ms`** (`all_under_2s: true`).

### Repository & Resource State
- **Resources at finalization:** `>= 29 GB` free disk on `C:`, `>= 5 GB` free RAM / `15.89 GB` total.
- **Persistent local DB (`%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db`):** Read-only verified — untouched at revision `0003_workspace_project_foundation`.
- **Private archive (`analystflow-ai`):** Clean at `c706dcfe2fb9e9ed2df399fa072b460c5de88710` (`## main...origin/main`).
- **Active repository (`analystflow-ai-oss`):** Base `a1da30d1ef03245ae3861e4a09730b1f299fecaa` (`6` new, `17` modified Phase 4.7 files).

### Key Coverage in New Tests
- **Backend (`test_dataset_preview_api.py`, `5` regression tests):** cursor round-trip & malformed rejection; cell serialization (`null`, `bool`, `int` > `2^53-1`, `Decimal`, `NaN`/`±Infinity`, `date`/`time`/`datetime`, Unicode, `bytes`, truncation); empty Parquet; CSV/XLSX previews & exact ordering; pagination boundaries & `422` guards; zero cell-value logging (`capsys`); profiling enrichment (`potential_pii`, `logical_type`); cross-tenant `404`; corrupted/missing file `409 ARTIFACT_INTEGRITY_FAILURE` with zero host path leakage; `Cache-Control: no-store`; and 8-way concurrent `uvicorn` preview burst against `QueuePool(pool_size=2, max_overflow=2)`.
- **Frontend (`dataset-preview.test.tsx`, `5` tests):** BFF UUID/`Authorization`/`limit=200`/`limit=201`/cursor/`4 MiB` cap guards; `DatasetPreviewPanel` rows/`NULL`/`(empty)`/PII badges/`Next`/page-size reset; empty state, `ARTIFACT_INTEGRITY_FAILURE` unavailable state, version-switch reset, and `PREVIEW_RESPONSE_TOO_LARGE` actionable page-size reduction (`Try 25 rows/page`).
- **Playwright (`E2E-DAT-03`):** Live full-stack upload → preview → pagination → responsive overflow → version switch.

---

## 6. Known Limitations & Deferred Items
- **Hosted Ubuntu Linux verification pending:** All Phase 4.7 tests above executed locally on Windows (`win32`). Hosted GitHub Actions verification will run after checkpoint approval.
- **Latency benchmark note:** Local Windows `100,000 × 100` (`17.59 MiB` Parquet) benchmark measured `199.14–527.90 ms` end-to-end (cold `372.22 ms`, 5× repeat median `215.22 ms`), well under the `2,000 ms` target. Hosted Linux latency and `25 MB` worst-case wide-string JSON payloads remain to be observed separately.
- **Owner-scoped raw cells:** `FR-DAT-006` displays actual cell values strictly to the authorized dataset owner read-only (never sent to external LLMs, never logged, `Cache-Control: no-store`); columns flagged by heuristic PII scanning carry explicit warning badges and `sensitivity_disclaimer`.
- **Pre-existing non-blocking notices:** React `act(...)` stderr warning in Vitest fake-timer polling cleanup test (`dataset-workspace.test.tsx`), POSIX symlink test skipped on Windows (covered in hosted Linux CI), Starlette `httpx` notice in `TestClient`, and `eslint@9.39.5` deprecation notice.
- **Deferred items unchanged:** Preprocessing transformations (Phase 4.8+), enabled statistical/business/ML tools, job cancellation (`FR-WFL-009`), `Idempotency-Key` replay (`FR-WFL-010`), hosted OIDC/PostgreSQL/encryption at rest, OS worker sandboxing (`SEC-OS-01`), AI orchestration (Phase 5), and reports/passports (Phase 7).
