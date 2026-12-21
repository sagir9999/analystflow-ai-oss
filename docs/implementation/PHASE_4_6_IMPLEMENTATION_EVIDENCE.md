# AnalystFlow AI — Phase 4.6 Implementation Evidence

> **Status:** **Phase 4.6 Frontend Dataset, Ingestion, Profiling & Data Quality UI Integration finalized locally in `analystflow-ai-oss` (`2026-12-21`)**
> **Preceding Public Release Checkpoint:** `1092a59a8cb62337f11afb7255469dd7c7e8ff20` (`AnalystFlow AI CI #1` Product Owner-reported overall `Success`, `4/4` jobs passed, `2m 55s` on `ubuntu-latest`; raw per-test Linux stdout logs not directly inspected locally because `gh` CLI is unavailable).
> **Baseline Preservation Notice:** All `21` approved Phase 1/2 baseline documents (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), root `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `backend/src/`, `backend/alembic/`, `backend/pyproject.toml`, `backend/uv.lock`, `frontend/package.json`, `frontend/package-lock.json`, `.github/workflows/ci.yml`, `docs/implementation/FRONTEND_EXPERIENCE_WORKSTREAM.md`, and the original private `analystflow-ai` archive remain untouched.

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

## 4. Known Limitations & Deferred Items
- **Row-level dataset preview (`FR-DAT-006`)** is not yet implemented on the backend and is honestly noted as pending in the Dataset UI.
- **React `act(...)` stderr warning** appears in the Vitest fake-timer polling cleanup test (`dataset-workspace.test.tsx`); assertion passes cleanly (`44/44`).
- **Pre-existing non-blocking warnings/skips:** POSIX symlink test skipped locally on Windows (covered in hosted `ubuntu-latest` CI); Starlette `httpx` notice in `TestClient`; `eslint@9.39.5` deprecation notice.
- **Backend features remaining deferred:** preprocessing transformations, enabled statistical/business/ML tools, job cancellation (`FR-WFL-009`), automatic retry re-dispatch, `Idempotency-Key` replay (`FR-WFL-010`), hosted OIDC/PostgreSQL/encryption at rest, OS worker sandboxing (`SEC-OS-01`), AI orchestration (Phase 5), and reports/passports (Phase 7).
