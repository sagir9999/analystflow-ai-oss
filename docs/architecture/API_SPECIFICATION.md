# Backend API specification

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Contracts
Versioned REST `/api/v1`; JSON except bounded multipart upload/download. `GET` read; `POST` create/action; `PATCH` allowlisted metadata; `PUT` replace preferences; `DELETE` authorized removal. UUIDs and UTC timestamps. Next.js BFF forwards authenticated requests to FastAPI; frontend never directly accesses DB or workers. OpenAPI generated from real Pydantic schemas will become authoritative; this draft is not executable OpenAPI. HTTP status codes: `200`/`201`/`202`/`204`, `400`/`401`/`403`/`404`/`409`/`413`/`415`/`422`/`429`/`500`/`503`. Problem details include stable `code`, safe `detail`, `request_id` and `retryable` without secrets or stack traces. List responses return `items`, `cursor`, `limit`, `has_more` (default `20`–`50`, max `100`–`200`; dataset preview default `50`, max `200`). `202 Accepted` returns only after durable DB acceptance and includes job/status URL.

## Reconciled backend operation inventory (117 operations)
Mechanically verified count: **115** `/api/v1` operations + **2** unversioned health routes = **117 operations**. All operations are `Planned — not implemented`; `Conditional V1` and `Later` endpoints must remain disabled behind feature/capability guards until authorized. Hosted BFF authentication and session-revocation endpoint contracts (`/api/auth/login`, `/api/auth/callback`, `/api/auth/logout`, `/api/auth/session`) will be finalized during Phase 3 authentication scaffolding (`FR-USR-001`–`003`, `FR-USR-006`, `NFR-SEC-001`, `NFR-SEC-014`).

| Operation | Requirement Refs | Release Scope | Availability Status | Governance & Auth |
|---|---|---|---|---|
| `GET /api/v1/me` | FR-USR-002, FR-USR-006, NFR-SEC-001 | Core MVP | Planned — not implemented | Auth + Active Session |
| `PATCH /api/v1/me` | FR-USR-004 | Later | Planned — disabled until Later | Auth + Active Session |
| `GET /api/v1/me/preferences` | FR-USR-007, UI-018 | Conditional V1 | Planned — disabled until authorized | Auth + Active Session |
| `PUT /api/v1/me/preferences` | FR-USR-007, UI-018 | Conditional V1 | Planned — disabled until authorized | Auth + Active Session |
| `GET /api/v1/workspaces` | FR-USR-005, NFR-SEC-003 | Core MVP | Planned — not implemented | Auth + Tenant Scope |
| `GET /api/v1/workspaces/{id}` | FR-USR-005, NFR-SEC-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/projects` | FR-PRJ-001, FR-PRJ-002 | Core MVP | Planned — not implemented | Auth + Tenant Scope |
| `GET /api/v1/projects` | FR-PRJ-004, FR-PRJ-005 | Core MVP | Planned — not implemented | Auth + Tenant Scope |
| `GET /api/v1/projects/{id}` | FR-PRJ-004, FR-PRJ-005 | Core MVP | Planned — not implemented | Auth + Ownership |
| `PATCH /api/v1/projects/{id}` | FR-PRJ-002, FR-PRJ-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `DELETE /api/v1/projects/{id}` | FR-PRJ-009, NFR-PRV-002 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + Audit |
| `POST /api/v1/projects/{id}/archive` | FR-PRJ-008 | Conditional V1 | Planned — disabled until authorized | Auth + Ownership |
| `POST /api/v1/projects/{id}/restore` | FR-PRJ-008 | Conditional V1 | Planned — disabled until authorized | Auth + Ownership |
| `GET /api/v1/projects/{id}/summary` | FR-PRJ-004, FR-HIT-002 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/projects/{id}/activity` | FR-AUD-001, FR-PRJ-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/projects/{id}/datasets` | FR-DAT-001, FR-DAT-002, FR-DAT-004, FR-DAT-005, FR-DAT-009 | Core MVP | Planned — not implemented | Auth + Ownership + Upload/Size Policy + Audit |
| `GET /api/v1/projects/{id}/datasets` | FR-PRJ-006, FR-DAT-006 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/datasets/{id}` | FR-PRJ-006, FR-DAT-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `PATCH /api/v1/datasets/{id}` | FR-PRJ-003, FR-DAT-009 | Core MVP | Planned — not implemented | Auth + Ownership (no byte overwrite) |
| `DELETE /api/v1/datasets/{id}` | FR-PRJ-009, NFR-PRV-002 | Core MVP | Planned — not implemented | Auth + Ownership + Reference Check + Audit |
| `GET /api/v1/datasets/{id}/worksheets` | FR-DAT-002, FR-DAT-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/datasets/{id}/worksheet-selections` | FR-DAT-003, FR-DAT-007 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + Audit |
| `GET /api/v1/datasets/{id}/versions` | FR-DAT-009, FR-DAT-010 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/dataset-versions/{id}` | FR-DAT-010, FR-AUD-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/dataset-versions/{id}/preview` | FR-DAT-006, NFR-PRV-001 | Core MVP | Planned — not implemented | Auth + Ownership + Bounded Rows |
| `GET /api/v1/dataset-versions/{id}/schema` | FR-DAT-007, FR-VAL-001 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/dataset-versions/{id}/profile` | FR-DAT-008, FR-DAT-014 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/dataset-versions/{id}/profile-jobs` | FR-DAT-008, FR-DAT-014 | Core MVP | Planned — not implemented | Auth + Ownership + Durable 202 |
| `GET /api/v1/dataset-versions/{id}/quality` | FR-DAT-008, FR-PRE-001, FR-PRE-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/datasets/{id}/restorations` | FR-DAT-012, FR-PRE-014, FR-WFL-014 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + Invalidation |
| `GET /api/v1/dataset-versions/{id}/download` | FR-DAT-013 | Conditional V1 | Planned — disabled until authorized | Auth + Ownership + Tenant Scope |
| `POST /api/v1/projects/{id}/analytical-plans` | FR-PLN-001..007 | Core MVP | Planned — not implemented | Auth + Ownership + AI Budget + Audit |
| `GET /api/v1/projects/{id}/analytical-plans` | FR-PLN-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/analytical-plans/{id}` | FR-PLN-005, FR-PLN-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/analytical-plans/{id}/versions` | FR-PLN-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/plan-versions/{id}` | FR-PLN-005, FR-PLN-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/plan-versions/{id}/steps` | FR-PLN-005, FR-WFL-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/analytical-plans/{id}/revisions` | FR-PLN-008, FR-PLN-010 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + G1 Invalidation |
| `POST /api/v1/plan-versions/{id}/review-requests` | FR-HIT-001, FR-PLN-009 | Core MVP | Planned — not implemented | Auth + Ownership + Gate G1 |
| `POST /api/v1/workflows/{id}/transformations` | FR-PRE-002, FR-PRE-007 | Core MVP | Planned — not implemented | Auth + Ownership + Audit |
| `GET /api/v1/workflows/{id}/transformations` | FR-PRE-013 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/transformations/{id}` | FR-PRE-013 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/transformations/{id}/preview` | FR-PRE-007, FR-PRE-012 | Core MVP | Planned — not implemented | Auth + Ownership + Impact Preview |
| `POST /api/v1/transformations/{id}/review-requests` | FR-HIT-001, FR-HIT-005 | Core MVP | Planned — not implemented | Auth + Ownership + Materiality Policy / Gate G2 |
| `POST /api/v1/transformations/{id}/executions` | FR-PRE-003, FR-PRE-005, FR-PRE-008..010 | Core MVP | Planned — not implemented | Auth + Ownership + Gate G2 Verified + Idempotency |
| `GET /api/v1/transformations/{id}/result` | FR-DAT-010, FR-PRE-013 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/approval-requests` | FR-HIT-002, FR-HIT-014 | Core MVP | Planned — not implemented | Auth + Ownership (filter params Conditional V1) |
| `GET /api/v1/approval-requests/{id}` | FR-HIT-001, FR-HIT-003, FR-HIT-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/approval-requests/{id}/decisions` | FR-HIT-013, FR-AUD-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/approval-requests/{id}/decisions` | FR-HIT-006..011, HITL-001..013 | Core MVP | Planned — not implemented | Auth + Session Revocation Check + Canonical Hash + CAS + Idempotency + Audit |
| `GET /api/v1/approval-requests/{id}/invalidations` | FR-HIT-012, HITL-006 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/approvals` | FR-HIT-013 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/review-center/summary` | FR-HIT-002 | Core MVP | Planned — not implemented | Auth + Tenant Scope |
| `POST /api/v1/projects/{id}/workflows` | FR-WFL-001, FR-WFL-002 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency |
| `GET /api/v1/projects/{id}/workflows` | FR-WFL-005, FR-PRJ-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}` | FR-WFL-005, FR-PRJ-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/workflows/{id}/start` | FR-WFL-001, FR-WFL-007 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + Durable 202 |
| `POST /api/v1/workflows/{id}/pause` | FR-WFL-007, NFR-REL-001 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency |
| `POST /api/v1/workflows/{id}/resume` | FR-WFL-006, FR-WFL-013, FR-HIT-011 | Core MVP | Planned — not implemented | Auth + Ownership + Budget/Gate Verification + Idempotency |
| `POST /api/v1/workflows/{id}/cancel` | FR-WFL-009, NFR-REL-001 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + Audit |
| `POST /api/v1/workflows/{id}/retry` | FR-WFL-008 | Core MVP | Planned — not implemented | Auth + Ownership + Retry Cap + Idempotency |
| `GET /api/v1/workflows/{id}/steps` | FR-WFL-002, FR-WFL-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/events` | FR-WFL-011, FR-AUD-001 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/progress` | FR-WFL-005, UI-005 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/jobs` | FR-WFL-005, NFR-SCL-001 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/jobs/{id}` | FR-WFL-005, NFR-SCL-001 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/jobs/{id}/attempts` | FR-WFL-008, FR-AUD-007 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/jobs/{id}/cancel` | FR-WFL-009 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency |
| `GET /api/v1/analytical-tools` | FR-WFL-004, FR-ANA-016 | Core MVP | Planned — not implemented | Auth + Scope Filtering |
| `GET /api/v1/analytical-tools/{toolId}` | FR-ANA-016, FR-VAL-002 | Core MVP | Planned — not implemented | Auth + Scope Filtering |
| `GET /api/v1/analytical-tools/{toolId}/schema` | FR-ANA-013, FR-WFL-004 | Core MVP | Planned — not implemented | Auth + Scope Filtering |
| `GET /api/v1/workflows/{id}/executions` | FR-ANA-015, FR-AUD-005 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/tool-executions/{id}` | FR-ANA-015, FR-AUD-005 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/results` | FR-ANA-014 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/analytical-results/{id}` | FR-ANA-014 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/analytical-results/{id}/methodology` | FR-ANA-015, FR-RPT-003, UI-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/analytical-results/{id}/download` | FR-RPT-010 | Core MVP | Planned — not implemented | Auth + Ownership (JSON structured export) |
| `GET /api/v1/workflows/{id}/validation-reports` | FR-VAL-007, FR-VAL-008 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/validation-reports/{id}` | FR-VAL-007, FR-VAL-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/validation-reports/{id}/checks` | FR-VAL-003, FR-VAL-004, FR-VAL-007 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/insights` | FR-BI-001..006 | Core MVP | Planned — not implemented | Auth + Ownership + Gate G3 Status |
| `GET /api/v1/insights/{id}` | FR-BI-001..006 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/insights/{id}/evidence` | FR-BI-002, FR-VAL-010 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/charts` | FR-VIZ-001..006 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/charts/{id}` | FR-VIZ-002, FR-VIZ-003, FR-VIZ-005 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/projects/{id}/dashboard` | FR-VIZ-003, FR-VIZ-004, FR-ANA-011 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/kpis` | FR-ANA-011, FR-VIZ-004 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/workflows/{id}/reports` | FR-RPT-001..006 | Core MVP | Planned — not implemented | Auth + Ownership + Gate G3 Verified |
| `GET /api/v1/projects/{id}/reports` | FR-RPT-013, FR-RPT-014 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/reports/{id}` | FR-RPT-013, FR-RPT-014 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/reports/{id}/versions` | FR-RPT-013 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/report-versions/{id}` | FR-RPT-002, FR-RPT-013, FR-RPT-014 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/reports/{id}/revisions` | FR-RPT-007, FR-RPT-013 | Core MVP | Planned — not implemented | Auth + Ownership + Idempotency + G4 Invalidation |
| `POST /api/v1/report-versions/{id}/review-requests` | FR-HIT-001, FR-RPT-007 | Core MVP | Planned — not implemented | Auth + Ownership + Gate G4 |
| `POST /api/v1/report-versions/{id}/publish` | FR-RPT-014, FR-PAS-001..010 | Core MVP | Planned — not implemented | Auth + Session Revocation Check + Gate G4 Verified + Non-Waivable Validation + Idempotency + Staged Publication |
| `GET /api/v1/report-versions/{id}/download` | FR-RPT-010, FR-RPT-008, FR-RPT-009 | Core MVP | Planned — not implemented | Auth + Ownership (JSON Core MVP; PDF/XLSX Conditional V1; DOCX/PPTX Later) |
| `GET /api/v1/projects/{id}/passports` | FR-PAS-001, FR-PAS-010 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/passports/{id}` | FR-PAS-001..007, FR-PAS-010 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/passports/{id}/references` | FR-PAS-002..007 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/passports/{id}/integrity` | FR-PAS-009, FR-PAS-010 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/passports/{id}/integrity-checks` | FR-PAS-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/passports/{id}/download` | FR-PAS-008 | Core MVP | Planned — not implemented | Auth + Ownership (JSON export Core MVP; PDF deferred) |
| `POST /api/v1/projects/{id}/conversations` | FR-PLN-001, FR-PLN-002 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/projects/{id}/conversations` | FR-PLN-002 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/conversations/{id}` | FR-PLN-002 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/conversations/{id}/messages` | FR-PLN-002, FR-HIT-003 | Core MVP | Planned — not implemented | Auth + Ownership |
| `POST /api/v1/conversations/{id}/messages` | FR-PLN-001, FR-PLN-002, NFR-SEC-010 | Core MVP | Planned — not implemented | Auth + Ownership + Untrusted Input Sanitization + AI Budget |
| `GET /api/v1/projects/{id}/audit-events` | FR-AUD-001..009, FR-AUD-010 | Core MVP | Planned — not implemented | Auth + Ownership (advanced search/export Conditional V1) |
| `GET /api/v1/workflows/{id}/audit-events` | FR-AUD-001..009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/audit-events/{id}` | FR-AUD-001, FR-AUD-009 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workspaces/{id}/usage` | FR-WFL-012, NFR-OBS-002 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/projects/{id}/usage` | FR-WFL-012, NFR-OBS-002 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workspaces/{id}/budgets` | FR-WFL-013, NFR-CST-001 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/workflows/{id}/usage` | FR-WFL-012, FR-WFL-013 | Core MVP | Planned — not implemented | Auth + Ownership |
| `GET /api/v1/system/capabilities` | FR-VAL-002, ANA-009 | Core MVP | Planned — not implemented | Auth (advertises enabled scope & tools: 55 Core MVP, 32 Conditional V1 disabled until authorized) |
| `GET /health/live` | NFR-REL-002, NFR-OBS-001 | Core MVP | Planned — not implemented | Public Liveness (no secrets/DB leakage) |
| `GET /health/ready` | NFR-REL-002, NFR-OBS-001 | Core MVP | Planned — not implemented | Public Readiness (minimal dependency check) |

## Consequential requests and rate limits
Approval requests require `decision`, `proposal_version`, `canonical_hash`, `expected_row_version`, `feedback` (as applicable) and `Idempotency-Key`. Server derives reviewer identity and UTC timestamp, verifies active session/revocation, ownership, dependencies, current state and non-waivable validation, and executes decision/audit/continuation atomically. Rate limits (proposed, hosted enforcement): `120` general requests/min/user, `5` uploads/plans/starts/min, `30` decisions/min. Budget exhaustion returns `AI_BUDGET_EXCEEDED` and pauses the workflow safely (`UAT-020`). Undefined numerical results use `null` + explanation (`ANA-013`). Standard error codes: `STALE_APPROVAL`, `APPROVAL_REQUIRED`, `WORKFLOW_STATE_CONFLICT`, `CRITICAL_VALIDATION_FAILURE`, `AI_BUDGET_EXCEEDED`, `TOOL_NOT_AVAILABLE`, `INVALID_TOOL_PARAMETERS`, `DATASET_TOO_LARGE`, `RESOURCE_ACCESS_DENIED`, `ARTIFACT_INTEGRITY_FAILURE`. See [human governance](HUMAN_GOVERNANCE.md), [database design](DATABASE_DESIGN.md), [storage architecture](STORAGE_ARCHITECTURE.md), and [security architecture](SECURITY_ARCHITECTURE.md).
