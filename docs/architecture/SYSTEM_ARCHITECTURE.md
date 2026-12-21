# System architecture

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](#approval-readiness-summary).

## Purpose and boundaries
AnalystFlow AI — Autonomous Analytics. Human Governance. A governed analytical workspace for analysts, consultants and researchers. AI recommends methodology and interprets evidence; deterministic tools calculate; independent backend services enforce policies; humans authorize consequential decisions. No unrestricted generated-code execution, shell, arbitrary SQL, arbitrary network access or AI self-approval.

## Deployment topology
```mermaid
flowchart TD
  U[Browser] --> F[Next.js BFF]
  F --> B[FastAPI application services]
  B --> G[Governance and authorization]
  B --> DB[(Transactional metadata DB)]
  B --> J[Durable jobs]
  J --> W[Controlled worker]
  W --> G
  W --> R[Registered analytical tools]
  W --> L[LangGraph orchestration]
  L --> P[Privacy and budget gateway]
  P --> M[Cloud LLM]
  R --> S[Artifact storage]
  W --> DB
```
Local: loopback ports `3000`/`8000`, SQLite, DuckDB, private filesystem, one worker, mock AI, explicit loopback-only development identity (fail-closed if enabled in production). Hosted: managed PostgreSQL, private object storage, isolated worker, authenticated BFF, TLS, managed secrets, session revocation and observability. No local Docker, Redis, PostgreSQL server, local LLM or additional WSL distro initially. Backend is a modular monolith, not microservices; API and worker execute in separate processes. One cloud model initially; eight logical modules, not separate model deployments.

## Modules
Identity, projects, datasets (including `worksheet_selections`), planning, workflows, governance, analytics, validation, insights, visualization, reporting, passports, audit, usage. Flow: `Router -> validated request -> application service -> domain policy -> repository/adapter`. Frontend never owns authorization or numerical truth. Dependencies flow inward; provider and storage adapters implement ports. No LLM access to credentials or general execution.

## Workflow
Objective + upload -> preserve original (`V0`) -> worksheet selection (XLSX) -> profile (`V1` Parquet) -> plan -> G1 -> preparation preview -> conditional G2 -> approved preparation (`V2+`) -> registered analytical execution -> validation -> G3 -> evidence-linked insights/charts/report -> G4 -> staged publication and Analysis Passport. Critical errors block progression; invalidations and recovery are durable. Publication means authorized private workspace availability, not public external sharing. Pending human review releases the worker slot. Every material operation records lineage, audit and exact versions. Staged report and passport become `published`/`current` together in a single DB transaction only after all required artifacts and SHA-256 hashes are verified; partial publication never appears successful.

## Constraints
Committed Phase 1 baseline: `329` unique IDs (`273` Core MVP / `39` Conditional V1 / `17` Later; `183` FR + `146` non-FR). Architecture proposals must never silently promote deferred capabilities. Proposed configurable local limits: `25 MB` max upload, `100,000 rows × 100 columns` max dimensions, `1` concurrent analytical job, `1 GiB` worker memory budget, `120 s` standard operation timeout (`300 s` conditional model training), `2` max automatic recoverable retries, `4 GB` soft / `5 GB` hard runtime quota, `500 MB` project quota, `500 MB` temporary storage within runtime allowance, `10 GB` minimum free-disk guard. Local limits require OS-level enforcement implementation and measurement before relying on them. Restrict local data to synthetic/non-confidential datasets until device safeguards are verified. Cross-cutting mandates: access control, privacy, evidence linking, immutable originals, budgets, monitoring, backups, idempotency and safe cancellation.

## Related designs
See [technology](TECHNOLOGY_STACK.md), [repository](REPOSITORY_STRUCTURE.md), [database](DATABASE_DESIGN.md), [API](API_SPECIFICATION.md), [storage](STORAGE_ARCHITECTURE.md), [engine](ANALYTICAL_ENGINE.md), [orchestration](AI_ORCHESTRATION.md), [governance](HUMAN_GOVERNANCE.md), [security](SECURITY_ARCHITECTURE.md), [frontend](FRONTEND_ARCHITECTURE.md), [traceability](ARCHITECTURE_TRACEABILITY.md), [testing](../development/TESTING_STRATEGY.md), [deployment](../development/DEPLOYMENT_STRATEGY.md), [guidelines](../development/DEVELOPMENT_GUIDELINES.md), and [decisions](../decisions/ARCHITECTURE_DECISIONS.md).

## Approval-readiness summary
- **Phase 1 Baseline Reference:** Committed checkpoint *Phase 1 Product Baseline v1.0* (Phase 1 Baseline Version 1.0, 6 December 2026).
- **Architecture Version:** `1.0` *(technical architecture baseline version only; distinct from application release `V1.0`)*.
- **Current Status:** **Approved — Phase 2 technical architecture baseline** · Approved by: **Product Owner** · Approval date: **8 December 2026** *(architecture approval does not authorize implementation of `Conditional V1` or `Later` capabilities, and the three business analytical tools `business:contribution`, `business:variance_analysis`, `business:pareto_analysis` remain disabled until separately authorized and verified)*.
- **Settled Design Policies:** `CAD-01`, `CAD-03`–`CAD-10`, `CAD-12`–`CAD-15`, `CAD-17`–`CAD-21`, `CAD-23`–`CAD-27` in [architecture decisions](../decisions/ARCHITECTURE_DECISIONS.md).
- **Provisional Provider Decisions:** `CAD-02` (exact package pins), `CAD-11` (cloud LLM `GPT-5 mini` candidate & verified pricing), `CAD-16` (`Auth0` candidate, not purchased/finalized), `CAD-22` (hosting/storage/backup vendors).
- **Deferred Implementation Details:** Phase 3–9 application code, SQL/Alembic DDL, Phase 3 BFF auth/session-revocation endpoint contracts, `Conditional V1` (`39` requirements / `32` analytical tools / `5` API endpoints), and `Later` (`17` requirements / `1` API endpoint) capabilities.
- **Remaining Release-Blocking Requirements:** Local worker resource enforcement + hosted execution isolation (`SEC-OS-01`), production session revocation verification (`SEC-REV-01`), independent pre-launch security assessment (`NFR-SEC-017`), method-specific numerical benchmarks (`BENCH-001`–`010`), Gate G1–G4 E2E (`UAT-001`–`030`), `>= 80%` backend coverage (`TST-COV-01`), privacy/DPA/retention legal review (`PRV-POL-01`), and owner release sign-off.
- **Requirement & Test Traceability Status:** `329 / 329` requirements mapped (`273` Core MVP, `39` Conditional V1, `17` Later), `100%` explicit planned test coverage (`30` UAT + `10` BENCH + `67` new technical tests), and `0 / 329` implemented/executed.
