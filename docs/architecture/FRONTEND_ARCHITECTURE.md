# Frontend technical architecture

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Design and routes
Next.js/React/TypeScript, Tailwind CSS, shadcn/ui, Lucide; dark-first professional desktop-first theme (secondary light theme deferred). Semantic tokens: bg `#0B1120`, surface `#111827`, border `#334155`, primary `#6366F1`, AI `#8B5CF6`, text `#F8FAFC`, success `#10B981`, warning `#F59E0B`, critical `#EF4444`; verify WCAG 2.2 AA contrast and never rely on color alone to convey status. Inter and JetBrains Mono fonts proposed. Collapsible sidebar `224`–`240 px`; header `~56 px`; flexible center work area; collapsible/resizable AI panel `320`–`400 px`. Tablet responsive drawers; full mobile authoring deferred. Branding concept not finalized.

| Main navigation | Routes |
|---|---|
| Entry/auth | `/`, `/login` |
| Overview | `/overview` |
| Projects | `/projects`, `/projects/new` |
| Project workspace | `/projects/{id}/{analyst,dataset,analysis,workflow,validation,insights,history}` |
| Review Center | `/reviews`, `/reviews/{id}` |
| Reports | `/reports`, `/reports/{id}` |
| Passport | `/passports/{id}` |
| Settings | `/settings` |

## Screen behavior
- **Overview:** Project/activity summaries and pending Gate G1–G4 human reviews.
- **Project wizard:** Capture name, domain, objective, CSV/XLSX upload (with XLSX worksheet selection), and initial review; preserve draft on failure.
- **AI Analyst:** Structured plan cards, quality summaries, transformation proposals, review links, evidence refs, and workflow status; conversational "yes" is never treated as formal gate approval.
- **Dataset Explorer:** Bounded preview (default `50` / max `200` rows), schema, quality, distributions, transformations, version lineage, and restoration with confirmation (`UAT-029`); never load full large datasets into browser memory.
- **Analysis Studio:** Computed results, expandable methodology, warnings, and evidence; `Conditional V1` / `Later` methods disabled transparently (`GET /api/v1/system/capabilities`).
- **Workflow Monitor:** Backend-authoritative states (`draft` through `published`/`cancelled`), pause/cancel/resume controls, no invented progress ETAs.
- **Validation:** Explicit `passed`, `warning`, `critical`, and `not evaluated` states; never label unchecked items as passed or allow waiving critical failures.
- **Insights:** KPI cards and Plotly charts sourced strictly from backend computed series with units/labels, accessible data table alternatives, and clear filter scope.
- **Reports:** Structured JSON export (`Core MVP`; PDF/XLSX `Conditional V1`; DOCX/PPTX `Later`), executive/technical views anchored in identical evidence IDs, edits create new `report_version`s, Gate G4 required prior to publication.
- **Passport:** Unique ID, dataset/plan/method/validation/approval lineage, artifact SHA-256 hashes, `current`/`superseded`/`revoked` status badge, JSON export; clearly noted as a check record, not certification.
- **History & Settings:** Audit/version history; preferences (`Conditional V1`) and authorized AI usage/budget visibility.

## State and integration
TanStack Query server state, React local UI state, URL navigation/filter state, React Hook Form + Zod validation as needed; avoid Redux/Zustand unless justified. TypeScript types generated/validated against FastAPI OpenAPI schemas. Next.js BFF manages server-side OIDC sessions and forwards requests (`HttpOnly Secure SameSite` cookies; no bearer tokens in `localStorage`); FastAPI enforces all authorization and session revocation. Clear TanStack Query caches on logout or workspace/user change. Never apply optimistic UI success for gate approvals, publication, cancellation, or dataset restoration; require `Idempotency-Key` and handle `409` conflicts via refetch. Adaptive polling (~2 s with backoff on active jobs, slower while pending review, stop at terminal states). Lazy-load charts, paginate/virtualize tables, dispose subscriptions, and render structured trusted components only (never arbitrary AI-generated HTML).

## Quality
Explicit loading, empty, error, recoverable, and blocked states; exact version badges distinguishing `proposal`, `computed`, `validated`, `approved`, `published`, `superseded`, and `revoked`. Target applicable WCAG 2.2 AA (`NFR-UX-005`–`010`): full keyboard navigation, visible focus rings, form/chart labels, contrast, zoom/reflow, reduced motion, and accessible chart data tables. Verify desktop/tablet layouts, OpenAPI contract conformance, and cache isolation on logout. Latency targets (`dashboard <= 3 s`, `preview/chart <= 2 s`) remain unmeasured until implementation. Install frontend packages incrementally; never present mock screens as working features. See [API specification](API_SPECIFICATION.md) and [testing strategy](../development/TESTING_STRATEGY.md).
