# Phase 4.9 Implementation Evidence — Frontend Preprocessing & Human Governance Integration

> **Status:** Implemented, final-review verified, and validated locally (`2026-12-22`). Approved conditionally for checkpoint commit/push awaiting manual hosted GitHub Actions CI verification.

## 1. Authorization, Base Commit, and Hosted CI Closure

- **Active repository:** `analystflow-ai-oss` (`main`)
- **Base commit (`HEAD == origin/main`):** `66ae4602b471adebb178520004acd01c9f697f89` (Phase 4.8)
- **Prior hosted CI closure (Product Owner-reported):**
  - Workflow: `AnalystFlow AI CI #5` (`2026-12-22`)
  - Commit: `66ae4602b471adebb178520004acd01c9f697f89`
  - Branch: `main`
  - Overall result: **Success** (`4/4` jobs passed, duration `3m 24s`)
  - *Note:* Recorded strictly as Product Owner-reported overall status; raw per-test Linux stdout logs were not directly inspected from this local environment.

## 2. `trim_whitespace` Baseline Scope Clarification

Verified directly against protected baseline documents prior to implementation — **zero scope discrepancy exists**:

- `trim_whitespace` is **not** an unapproved standalone operation. It is the `operation="trim_whitespace"` parameter of the approved Core MVP tool `preprocessing:normalize_categories` (`FR-PRE-009`, `docs/architecture/ANALYTICAL_ENGINE.md` line 38).
- `docs/architecture/HUMAN_GOVERNANCE.md` line 22 explicitly names *"trimming leading/trailing whitespace on non-key text ... without altering parsed values or cardinalities"* as the canonical allowlisted non-material `R1` formatting operation.
- Whenever `is_key_or_analytical_column=True` or trimming merges distinct category values (cardinality collapse), the backend escalates the step to `R3` requiring explicit Gate G2 approval.

## 3. Requirement Traceability

| Requirement IDs | Frontend / BFF Scope Implemented | Verification Evidence |
| --- | --- | --- |
| `FR-PRE-001`–`FR-PRE-014` (UI/BFF subset) | Workflow selector/creator, source dataset/version selector, visual recipe builder for all 12 approved Core MVP tools (2 Conditional V1 scaling tools visibly disabled), schema-aware column selection, parameter validation, step reordering/removal, non-mutating preview distinguishing exact vs. sample-only rows | `preprocessing-ui.test.tsx`, `E2E-PRE-01`, `E2E-PRE-02` |
| `FR-HIT-001`–`FR-HIT-013`, `HITL-001`–`HITL-013` (G2 UI/BFF subset) | Explicit G2 review submission, `/reviews` live G2 queue + project workflow G2 panel, all 7 approved decision outcomes with rationale input, append-only decision history, invalidation records, stale-approval conflict recovery, backend-authoritative execution gating | `preprocessing-ui.test.tsx`, `E2E-PRE-01`, `E2E-PRE-02` |
| `FR-WFL-001`, `FR-WFL-002`, `FR-WFL-005`, `FR-WFL-010` | Draft workflow creation with caller-owned stable `Idempotency-Key`, workflow listing/selection, durable execution `202` submission & job/attempt polling with terminal/unmount cleanup | `preprocessing-bff-routes.test.ts`, `E2E-PRE-01`, `E2E-PRE-02` |
| `NFR-SEC-003`, `NFR-PRV-001`, `NFR-MNT-004`, `UI-008` | Same-origin BFF routes preserving raw JSON bytes (no duplicate-key collapse), `Authorization` rejection, CSRF Origin/`Sec-Fetch-Site` guards, `4 MiB` preview cap, `Cache-Control: no-store`, user/workspace-scoped TanStack Query keys, zero cell-value/comment logging, responsive layouts (`1440px`, `768px`, `375px`) | `preprocessing-bff-routes.test.ts`, `E2E-PRE-02` |

## 4. BFF Routes Added (`12` new route handlers; exact parity with `32` OpenAPI paths)

- `GET/POST /api/bff/v1/projects/[projectId]/workflows` (raw JSON + `Idempotency-Key` on `POST`)
- `GET /api/bff/v1/workflows/[workflowId]`
- `GET/POST /api/bff/v1/workflows/[workflowId]/transformations` (raw JSON on `POST`)
- `GET /api/bff/v1/transformations/[proposalId]`
- `GET /api/bff/v1/transformations/[proposalId]/preview` (`4 MiB` cap, `Cache-Control: no-store`)
- `POST /api/bff/v1/transformations/[proposalId]/review-requests` (raw JSON + `Idempotency-Key`)
- `POST /api/bff/v1/transformations/[proposalId]/executions` (raw JSON + `Idempotency-Key`)
- `GET /api/bff/v1/transformations/[proposalId]/result`
- `GET /api/bff/v1/approval-requests`
- `GET /api/bff/v1/approval-requests/[requestId]`
- `GET/POST /api/bff/v1/approval-requests/[requestId]/decisions` (raw JSON + `Idempotency-Key` on `POST`)
- `GET /api/bff/v1/approval-requests/[requestId]/invalidations`

### Strict Raw JSON Preservation
Added `readRawBoundedJsonBody()` in `frontend/src/lib/bff/server-proxy.ts`: enforces streaming `64 KiB` byte cap and fatal UTF-8 validation **without** `JSON.parse`/`JSON.stringify` reserialization, so duplicate JSON keys, `NaN`/`Infinity`, unpaired surrogates, and NFC collisions reach FastAPI's `StrictCanonicalJsonMiddleware` unchanged and fail closed with `422 VALIDATION_ERROR`.

## 5. UI Components Added & Integrated

- `frontend/src/components/preprocessing/tool-catalog.ts`: Metadata for the 12 enabled Core MVP tools + 2 disabled Conditional V1 scaling tools (`standard_scale`, `minmax_scale`).
- `frontend/src/components/preprocessing/transformation-preview-panel.tsx`: Clearly separates **Exact Full-Dataset Impacts** from **Representative Sample Rows (sample only)**, schema comparison, per-step table, warnings, data-loss banner, materiality tier, canonical hash snippet, and `Source Modified: No`.
- `frontend/src/components/preprocessing/g2-approval-panel.tsx`: Displays exact bound proposal metadata, all 7 baseline-approved decision outcomes, comments/rationale textarea, immutable decision history, invalidation records, and stable caller-owned `Idempotency-Key`.
- `frontend/src/components/preprocessing/preprocessing-workspace.tsx`: Mounted inside `/projects/[id]/workflow` (`project-detail-shell.tsx`); integrates draft workflows, dataset/version selection, visual ordered recipe builder, stale-draft invalidation warning, preview, G2 request/decision flow, durable execution polling (`GET /jobs/{id}`, `/attempts`, `/result`), cache refresh of dataset/version lineage on success, direct link to inspect resulting `V2+` version in Dataset Explorer, and honest limitations disclosure.
- `frontend/src/components/preprocessing/live-review-center.tsx`: Mounted inside `/reviews` showing the live workspace Gate G2 approval queue while labeling Gates G1, G3, and G4 as `Backend Pending`.

## 6. Defects Caught & Fixed During Implementation

1. `frontend/src/types/dataset.ts`: `JobType` and `parseJobRecord()` previously accepted only `"profile_dataset_version"`, causing live `CONTRACT_VALIDATION_FAILED` when executing preprocessing jobs. Updated to accept `"profile_dataset_version" | "execute_transformation"`.
2. `frontend/src/types/preprocessing.ts`: Fixed import type alias `ColumnSchemaRead` → `ColumnSchema`.
3. `frontend/src/components/preprocessing/preprocessing-workspace.tsx`: Replaced `completedRefreshJobId` state with a `useRef` to satisfy React 19 `react-hooks/set-state-in-effect`.
4. `frontend/tests/e2e/preprocessing-workflow.e2e.spec.ts`: Fixed upload confirmation locator (`Uploaded <file>`) and ephemeral test-server origin (`new URL(page.url()).origin`) for the live raw duplicate-key BFF assertion.
5. `frontend/src/components/providers/app-providers.tsx` (final checkpoint review fix): Added `cancelQueries` and `removeQueries` for `workflows`, `transformations`, and `approvalRequests` caches on user/workspace scope change or loss (plus `refreshAll`), preventing cross-user or cross-workspace leakage of preview or approval data.

## 7. Validation Results (Exact Observed Outputs)

### Frontend & Live E2E
- `npm run typecheck`: **Passed** (`tsc --noEmit`)
- `npm run lint`: **Passed** (`eslint .`)
- `npm run test` (Vitest): **`12 passed (12)`, `58 passed (58)`** (`10.93s`)
- `npm audit --audit-level=moderate`: **`found 0 vulnerabilities`**
- `npm run build` (Next.js 16.5.1 Turbopack): **Passed** (compile `1609ms`, TS `4.6s`, all 32 BFF API routes compiled)
- `npm run test:e2e` (Playwright, live backend migrated to `0006`): **`12 passed (28.9s)`**
  - All `10` existing tests preserved and passing.
  - `E2E-PRE-01`: builds recipe → previews exact vs sample impacts → `APPROVAL_REQUIRED` block → G2 review request → approve → execute → `succeeded` → inspects `V2` in Dataset Explorer.
  - `E2E-PRE-02`: live BFF raw duplicate-key preservation (`422 VALIDATION_ERROR`, `"duplicate"`), `R0` non-material skip (`Skipped (R0)`), zero horizontal overflow at `1440px`/`768px`/`375px`, and G2 rejection blocking execution (`WORKFLOW_STATE_CONFLICT`).

### Repository, Security, and Integrity
- `scripts/check_secrets.py`: **`SECRET_SCAN_STATUS=clean`** (re-verified after doc updates)
- `scripts/export_openapi.py --check`: **`OPENAPI_CONTRACT_PARITY=ok paths=32`**
- `git diff --check`: **Clean**
- Protected scope diff (`backend/`, `docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`, `AGENTS.md`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `package.json`, `package-lock.json`, `.github/workflows/ci.yml`, `FRONTEND_EXPERIENCE_WORKSTREAM.md`): **Empty (`PROTECTED_SCOPE=clean`)**
- Private archive (`analystflow-ai`): **`c706dcfe2fb9e9ed2df399fa072b460c5de88710`**, clean working tree
- Persistent local DB: **`65536` bytes**, revision **`0003_workspace_project_foundation`** (untouched)
- Resources: **`29.22 GB` free disk**, **`5.79 GB` free RAM / `15.89 GB` total**

## 8. Changed File Inventory

### New Files (22 incl. this report)
- `docs/implementation/PHASE_4_9_IMPLEMENTATION_EVIDENCE.md`
- `frontend/src/app/api/bff/v1/approval-requests/route.ts`
- `frontend/src/app/api/bff/v1/approval-requests/[requestId]/route.ts`
- `frontend/src/app/api/bff/v1/approval-requests/[requestId]/decisions/route.ts`
- `frontend/src/app/api/bff/v1/approval-requests/[requestId]/invalidations/route.ts`
- `frontend/src/app/api/bff/v1/projects/[projectId]/workflows/route.ts`
- `frontend/src/app/api/bff/v1/transformations/[proposalId]/route.ts`
- `frontend/src/app/api/bff/v1/transformations/[proposalId]/executions/route.ts`
- `frontend/src/app/api/bff/v1/transformations/[proposalId]/preview/route.ts`
- `frontend/src/app/api/bff/v1/transformations/[proposalId]/result/route.ts`
- `frontend/src/app/api/bff/v1/transformations/[proposalId]/review-requests/route.ts`
- `frontend/src/app/api/bff/v1/workflows/[workflowId]/route.ts`
- `frontend/src/app/api/bff/v1/workflows/[workflowId]/transformations/route.ts`
- `frontend/src/components/preprocessing/g2-approval-panel.tsx`
- `frontend/src/components/preprocessing/live-review-center.tsx`
- `frontend/src/components/preprocessing/preprocessing-workspace.tsx`
- `frontend/src/components/preprocessing/tool-catalog.ts`
- `frontend/src/components/preprocessing/transformation-preview-panel.tsx`
- `frontend/src/types/preprocessing.ts`
- `frontend/tests/e2e/preprocessing-workflow.e2e.spec.ts`
- `frontend/tests/preprocessing-bff-routes.test.ts`
- `frontend/tests/preprocessing-ui.test.tsx`

### Modified Files (8)
- `README.md`
- `frontend/src/app/reviews/page.tsx`
- `frontend/src/components/projects/project-detail-shell.tsx`
- `frontend/src/components/providers/app-providers.tsx`
- `frontend/src/lib/api/client.ts`
- `frontend/src/lib/bff/server-proxy.ts`
- `frontend/src/lib/query/keys.ts`
- `frontend/src/types/dataset.ts`

## 9. Known Limitations & Exclusions

- **No backend changes, migrations, or new dependencies** in Phase 4.9.
- **No automatic OS crash-restart background-task recovery, job cancellation, or retry controls** (disclosed explicitly in the execution status UI).
- **No arbitrary SQL, Python execution, or Conditional V1 scaling tools** (`standard_scale`, `minmax_scale` visibly disabled).
- **No analytical tool execution or Phase 5 LangGraph/AI orchestration.**
- **Gates G1, G3, and G4 remain planned/pending** inside `/reviews`; only Gate G2 is active.
- **Development loopback auth only**; hosted OIDC and `session_revocations` remain deferred.
- **Hosted Linux CI has not yet run** on these unstaged Phase 4.9 changes.
