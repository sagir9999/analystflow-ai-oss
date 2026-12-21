# Human governance and workflow state machine

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Gates and policy
| Gate | Exact review target | Policy |
|---|---|---|
| G1 | Objective, dataset/profile, `plan_version`, tool/params/dependencies, assumptions, rationale, alternatives, limitations | Mandatory before execution |
| G2 | Exact transformation/bundle, input `dataset_version`, preview, affected rows/cells/KPIs, parameters | Mandatory if material; record justified skip otherwise |
| G3 | Result bundle, dataset version, methodology, validation reports, warnings, limitations, evidence IDs | Mandatory before approved downstream insights/deliverables |
| G4 | Exact `report_version` + SHA-256 hash, evidence links, upstream approvals, validation status, limitations | Mandatory before publication and passport activation |

Human reviewers retain sole authority (`HITL-008`: no AI self-approval; `HITL-010`: no timeout auto-approval). Non-blocking warnings may require acknowledgment; critical validation failures cannot be waived by human approval (`FR-VAL-009`, `HITL-011`). Single owner may act as analyst and reviewer in Core MVP; independent reviewer escalation and organizational approval chains remain deferred (`Later`).

### Conservative initial G2 materiality rules
Previous `5%` cell/row change thresholds are illustrative only and are **not** approved universal standards. Until empirical rules are validated, apply conservative backend materiality policies (`R0` read-only, `R1` low-risk, `R2` approved methodological scope, `R3` explicit G2 review, `R4` prohibited):
1. **Any removal of observations** (row filtering, missing-row drops, duplicate row deletion) **requires G2**.
2. **Imputation affecting analytical variables** (mean/median/mode or any value fill on analytical columns) **requires G2**.
3. **Outlier removal or value replacement** (clipping, winsorizing, dropping flagged IQR/Z-score rows) **requires G2**.
4. **Changes to financial values or critical analytical variables** (revenue, cost, margin, quantities, weights, target/grouping keys) **require G2**.
5. **Ambiguous type conversions and lossy transformations** (e.g., coercion dropping unparseable dates/numbers, rounding, category merging) **require explicit review**.
6. **Allowlisted non-material only:** Only explicitly allowlisted, demonstrably lossless/non-material formatting operations (e.g., trimming leading/trailing whitespace on non-key text or normalizing display metadata without altering parsed values or cardinalities) may proceed without separate G2 approval, with the justified skip recorded in audit and passport records. Unknown materiality defaults to G2 review.

### G1 invalidation on transformation or scope change
If a proposed or executed transformation alters an approved **methodological assumption, analytical objective, required variable, population definition, or other material G1 dependency**, the backend must automatically **invalidate the affected G1 approval** (in addition to G2–G4) and require renewed G1 authorization before analytical execution proceeds.

## Decision outcomes and approval lifecycle
Seven distinct reviewer outcomes are supported (no merging of rejection with revision):
- **Approve:** Authorizes the exact reviewed `proposal_version` + `canonical_hash`; transitions `approval_request` `pending -> approved` and atomically enqueues continuation work. *(For Gate G4, G4 approval via `POST /api/v1/approval-requests/{id}/decisions` and publication via `POST /api/v1/report-versions/{id}/publish` are separate backend-authorized operations—or when post-G4 continuation is triggered, it re-verifies the exact G4 approval, `report_version_id`, and `canonical_hash` under the staged publication contract—and never alters or reruns the exact approved report content.)*
- **Reject:** Permanently blocks the exact rejected proposal (`approval_request` `pending -> rejected`; workflow transitions to `rejected`). **Rejection never automatically authorizes revision or execution**; advancing requires an explicit new user/plan action or cancellation.
- **Request revision:** Transitions `approval_request` `pending -> revision_required` and workflow to `revision_required`, instructing creation of a newly numbered proposal version requiring fresh validation and review.
- **Modify proposal:** Reviewer edits parameters or plan steps, creating a new immutable `proposal_version` + recomputed `canonical_hash` (`pending -> superseded` on prior version, new `pending` request after validation).
- **Request explanation:** Generates/displays clarification in project context while keeping `approval_request` `pending` and workflow `awaiting_approval`.
- **Defer:** Keeps `approval_request` `pending` and workflow `awaiting_approval` without timeout auto-approval.
- **Cancel:** Transitions active/paused/pending workflow via `cancelling -> cancelled`, marks pending approval requests `cancelled`, blocks new scheduling, and preserves completed artifacts.

Approval states: `created -> pending -> {approved | rejected | revision_required | cancelled | superseded}`; `approved -> invalidated` when upstream dependencies change. Preserve immutable `approval_decisions` rows; track effective validity separately.

## Canonical proposal serialization contract (`canonical_proposal_v1`)
All G1–G4 approvals bind to an exact SHA-256 hex digest computed via a **two-stage pre-serialization normalization and canonicalization contract**:
1. **Stage 1 — Explicit Pre-Serialization Normalization Contract (mandatory prior to canonical JSON encoding):**
   - Reject unsupported runtime types, `NaN`, `Infinity`, and `-Infinity` (`422` fail-fast).
   - Normalize all strings to UTF-8 Unicode NFC form.
   - Normalize negative zero (`-0.0`) to `0` and represent exact financial/monetary thresholds as canonical decimal strings (`"123.45"`).
   - Format all timestamps strictly as UTC ISO-8601 `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
   - Validate inclusion of `"canonical_schema_version": "1.0"` and all material dependencies (`workspace_id`, `project_id`, `workflow_id`, `gate`, `proposal_version`, `dataset_version_id`, `plan_version_id`, `policy_version_id`, ordered step/tool IDs, typed parameters, and referenced impact/validation/report artifact SHA-256 digests).
2. **Stage 2 — RFC 8785 Canonical JSON Serialization + SHA-256 Digest:**
   - Serialize the normalized object under **RFC 8785 (JSON Canonicalization Scheme)**: lexicographically sorted object keys, order-preserving arrays, RFC 8785 IEEE-754 finite numbers, UTF-8 encoding, and zero insignificant whitespace, then compute lowercase SHA-256 hex digest.
   - **Verification & compatibility:** Backend recomputes and verifies `canonical_hash` at request creation, decision submission, job queueing, worker claim, and commit (`STALE_APPROVAL` / `409` on mismatch). Cross-language serialization parity between Python and TypeScript implementations is a mandatory verification requirement (`GOV-CANON-01`).

## Persistent idempotency and atomic decision recording
- **Idempotency key enforcement:** Consequential endpoints (`POST /approval-requests/{id}/decisions`, workflow `start`/`resume`/`cancel`, dataset `restorations`, `transformations`, `publish`) require `Idempotency-Key` scoped by `(actor_id, operation, target_id, idempotency_key)` in `idempotency_records` with a SHA-256 `request_fingerprint` of the normalized request body.
- **Replay vs conflict:** Identical repeated requests return the originally committed status/body without creating duplicate decisions, audit rows, or jobs. Reusing an `Idempotency-Key` with a different payload/fingerprint returns `409 Conflict`.
- **Transactional commit:** Approval decision handling executes in a **single database transaction**: (1) verify active session & non-revoked status, (2) authorize workspace/project ownership, (3) verify `approval_request` is `pending`, `canonical_hash` matches, dependencies are un-invalidated, and `expected_row_version` matches (CAS), (4) insert `approval_decision`, (5) insert `audit_event`, (6) store `idempotency_records` entry, and (7) enqueue durable continuation `job`. Dependencies and governance state are revalidated when the worker claims the job and again prior to committing effects.

## Reconciled workflow status and stage transitions
**Workflow `stage`** (`ingestion_profiling`, `planning_g1`, `preparation_g2`, `execution_g3`, `reporting_g4`, `publication_passport`) is stored separately from **`workflow.status`**. Statuses reconcile [PRD](../product/PRD.md#14-end-to-end-workflow) lifecycle states (`draft`, `queued`, `running`, `awaiting_approval`, `revision_required`, `validation_failed`, `paused`, `failed`, `completed`, `published`, `cancelled`) with explicit controlled sub-states (`awaiting_clarification`, `rejected`, `cancelling`).

| From status | Event | To status | Governance rule |
|---|---|---|---|
| `draft` | Authorized start | `queued` | Enqueue initial planning/workflow job |
| `queued` | Valid worker claim (leased + fenced) | `running` | Verify ownership and non-cancelled state |
| `running` | Essential ambiguity detected | `awaiting_clarification` | Release worker; clarification never auto-approves |
| `awaiting_clarification` | Valid user clarification submitted | `queued` | Re-enqueue planning/step evaluation |
| `running` | Gate G1/G2/G3/G4 review requested | `awaiting_approval` | Checkpoint + durable request; release worker |
| `awaiting_approval` | Explain or Defer | `awaiting_approval` | Request stays `pending`; no timeout approval |
| `awaiting_approval` | Valid G1/G2/G3 Approve | `queued` | Revalidate hash/deps; enqueue execution continuation |
| `awaiting_approval` | Valid G4 Approve (exact `report_version`) | `queued` | Enqueue staged publication finalizer for **exact** reviewed `report_version` (no silent rerun/content change) |
| `awaiting_approval` | Request revision or Modify proposal | `revision_required` | Prior version `superseded`; requires new validated version |
| `awaiting_approval` | Reject | `rejected` | Blocks exact rejected proposal; never auto-revises or executes |
| `revision_required` | Valid revised proposal/context submitted | `queued` | New version enters validation & fresh gate review |
| `rejected` | Explicit new proposal initiated by owner | `revision_required` | Explicit owner action only; rejected proposal stays blocked |
| `running` | Critical validation failure | `validation_failed` | Non-waivable (`HITL-011`); blocks publication/passport |
| `validation_failed` | Authorized corrective action/restoration | `revision_required` | Invalidate affected approvals; require fresh review |
| `running` | Safe pause or AI budget exceeded | `paused` | Preserves checkpoint; requires authorized resume |
| `paused` | Authorized resume (budget/policy verified) | `queued` | Revalidate state and budget before claim |
| `running` | Unrecoverable or retry-exhausted error | `failed` | Preserves partial/completed artifacts and audit |
| `failed` | Eligible authorized retry | `queued` | Within bounded retry/scope limits |
| Any non-terminal (`draft`, `queued`, `running`, `awaiting_*`, `revision_required`, `validation_failed`, `paused`) | Authorized cancel | `cancelling` | Fence in-flight writes; block new jobs |
| `cancelling` | Safe termination confirmed | `cancelled` | Terminal; no implicit resume; artifacts preserved |
| `running` | Draft deliverables ready (pre-G4) | `completed` | Intermediate analytical/draft completion; awaits G4 before publication |
| `completed` | G4 publication review submitted | `awaiting_approval` | Binds exact `report_version` + SHA-256 hash |
| `running` (publication stage) | G4 verified + staged report & passport committed atomically | `published` | Exact G4-approved `report_version` exposed with current `analysis_passport` |

## Invalidation
- Starting dataset/objective/plan change -> invalidates `G1`–`G4`.
- Transformation change -> invalidates `G2`–`G4`, and **invalidates `G1`** if methodological assumptions, objectives, required variables, or population definitions change.
- Result/validation change -> invalidates `G3`–`G4`.
- Insight/report edit -> invalidates `G4` (new `report_version`).
- Dataset restoration creates a new active `dataset_version` referencing prior immutable bytes, preserves originals and history, and atomically invalidates affected downstream approvals, results, and current report/passport pointers (marking impacted reports/passports `superseded` or `revoked`). Conservative rerun of affected downstream stages applies in Core MVP. See [database design](DATABASE_DESIGN.md), [storage architecture](STORAGE_ARCHITECTURE.md), and [API specification](API_SPECIFICATION.md).
