# Development guidelines and Antigravity boundaries

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](../architecture/SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Roles and scope
Product owner authorizes changes and checkpoints; architecture designs and reviews specifications; implementation executes scoped tasks and reports verifiable evidence. Turbo mode preference never overrides repository, OS, or authorization boundaries. Work exclusively inside `<repository-root>`. Never inspect or modify unrelated directories/files, and never include credentials or secrets in outputs or commits. No destructive commands, system configuration changes, global package installs, paid cloud/AI calls, force pushes, public deployments, or unauthorized scope expansion.

## Engineering workflow
Read the committed Phase 1 requirements/traceability and approved architecture documents; identify exact requirement IDs, target files, test IDs, and acceptance criteria before coding. Check `git status` and branch; stop on unexpected conflicts or protected file modifications. Use short-lived feature branches after authorized foundation work; keep `main` stable. Add dependencies incrementally with locked `uv.lock` / `package-lock.json`, verify Windows/Linux compatibility, and review licenses/security. Keep runtime data outside Git. Maintain typed Pydantic/TypeScript boundaries and modular monolith separation; never execute arbitrary LLM-generated code. Run automated tests with synthetic data and mock AI by default; live AI tests require explicit owner budget authorization. Every exposed feature must satisfy applicable security and governance checks incrementally (`MVP_SCOPE.md`).

## Definition of done
Requirement ID mapping; approved release scope; clean implementation and automated tests; deterministic numerical benchmarks where relevant; negative/adversarial tests; failure/recovery verification; security and tenant checks; regression tests; updated documentation and traceability; zero secrets or unrelated edits; `git diff` review; human review and checkpoint. Never represent mock endpoints, stubbed approvals, or placeholder numbers as working features. Evidence reports must include exact commands, exit codes, changed files, test counts, known failures, unresolved decisions, resource impact, and `git status`. Never fabricate test passes or commit/push without explicit authorization.

## Phase sequencing
- **Phase 3 (Foundation):** Engineering skeleton, central configuration, initial DB models/migrations, auth/identity context, project API/UI, foundation tests.
- **Phase 4 (Deterministic Analytics & Storage):** Upload/worksheet selection/profiling, immutable storage, preprocessing preview/G2, registered analytical tools, validation, numerical benchmarks.
- **Phase 5 (AI Orchestration & Governance):** LangGraph orchestration, G1–G4 workflows, canonical hashing/idempotency, privacy/budget gateway, checkpoint recovery.
- **Phase 6 (Conditional Expansion — only if authorized):** Hypothesis testing, regression, financial ratios, predictive ML models with mandatory leakage/baseline/scaling validation.
- **Phase 7 (Deliverables & Passports):** Insights, interactive charts, reports, staged publication, basic Analysis Passports.
- **Phase 8 (Hardening & Verification):** OS-level worker isolation, full security/load/recovery/accessibility/E2E testing, independent security assessment.
- **Phase 9 (Staging & Production Release):** Controlled pilot and hosted deployment after hard release gates and owner sign-off.

No dependency installation, scaffolding, or application code creation is authorized during Phase 2 documentation remediation. See [repository structure](../architecture/REPOSITORY_STRUCTURE.md) and [testing strategy](TESTING_STRATEGY.md).

## Phase 3 foundation increment readiness checklist
Once Phase 2 architecture is approved and Phase 3 is authorized, the foundation increment has explicit direction across all required boundaries:
- **Repository structure & hygiene:** Monorepo layout (`backend/src/analystflow/`, `frontend/src/`, `benchmarks/`, `.github/workflows/`) per [repository structure](../architecture/REPOSITORY_STRUCTURE.md); `.gitignore` excludes `.env`, secrets, `.venv`, `node_modules`, SQLite files, logs, staging, backups, and runtime data outside Git (`%LOCALAPPDATA%\AnalystFlowAI`).
- **Dependency management & lightweight local execution:** Isolated `uv` (`uv.lock`, Python 3.13 first) and `npm` (`package-lock.json`, Node 24) installed incrementally; **no local Docker, Redis, PostgreSQL server, or local LLM required**.
- **Local configuration & `.env.example`:** Typed Pydantic central configuration (`NFR-MNT-005`) with `.env.example` containing placeholder defaults only (zero real secrets, loopback-only dev identity, mock AI default).
- **Application boundaries & typed contracts:** Next.js BFF (`localhost:3000`) -> FastAPI modular monolith (`localhost:8000`) -> SQLite + Alembic migrations (`PRAGMA foreign_keys = ON`); TypeScript client contracts generated/validated from Pydantic OpenAPI schemas (`NFR-MNT-004`, `NFR-MNT-006`).
- **Identity & ownership:** Loopback-only development identity restricted strictly to local dev (fail-closed startup in production); backend project and workspace ownership enforced on all routes (`FR-USR-005`, `NFR-SEC-002`).
- **Testing conventions:** Pytest, HTTPX, Ruff, Vitest, ESLint, and Playwright/axe configured with synthetic fixtures and mock AI (`TESTING_STRATEGY.md`).
