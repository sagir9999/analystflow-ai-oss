# AnalystFlow AI — Repository Agent Instructions

> Repository-level workspace instructions for AI coding agents working in `<repository-root>`.
> Note: This file guides agent behavior via Antigravity workspace rules discovery; it is **not** an enforceable operating-system security boundary.

## Authority and Precedence
1. Committed Phase 1 product baseline ([docs/product/PRD.md](docs/product/PRD.md), [MVP_SCOPE.md](docs/product/MVP_SCOPE.md), [REQUIREMENTS_REGISTER.md](docs/product/REQUIREMENTS_REGISTER.md), [ACCEPTANCE_CRITERIA.md](docs/product/ACCEPTANCE_CRITERIA.md), [TRACEABILITY_MATRIX.md](docs/product/TRACEABILITY_MATRIX.md)) controls product scope and release classifications (`Core MVP`, `Conditional V1`, `Later`).
2. Committed Phase 2 technical architecture baseline ([docs/architecture/](docs/architecture/SYSTEM_ARCHITECTURE.md), [docs/development/](docs/development/DEVELOPMENT_GUIDELINES.md), [docs/decisions/](docs/decisions/ARCHITECTURE_DECISIONS.md)) controls technical design and module boundaries.
3. Do not silently override, edit, or weaken approved Phase 1 or Phase 2 baselines during implementation tasks. Report any conflict explicitly.

## Architecture Compliance
- Read the relevant approved product and architecture documentation before implementing any component.
- Follow the modular monolith architecture (`backend/src/analystflow/` and `frontend/src/`); keep dependencies flowing inward through typed interfaces and port/adapter boundaries.
- Maintain strict separation between application services, deterministic analytical computation, and AI orchestration/reasoning.
- Preserve independent backend security, authorization, validation, and human-governance enforcement; the frontend never owns numerical truth or approval authority.
- Allow execution strictly through registered, typed, versioned analytical tools (`namespace:tool_name`).
- Never permit unrestricted AI-generated code execution, arbitrary SQL, shell access, or outbound network access from analytical workers.

## Development Workflow
- Implement only the currently authorized task increment; avoid speculative features or premature scaffolding.
- Never silently expand Core MVP scope or enable `Conditional V1` / `Later` capabilities (including `business:contribution`, `business:variance_analysis`, `business:pareto_analysis`, and predictive ML models) without explicit authorization.
- Preserve existing behavior and add regression tests for every fixed defect or critical edge case.
- Introduce dependencies incrementally only when justified; maintain deterministic lockfiles (`uv.lock`, `package-lock.json`) once dependency management is initialized.
- Verify every claimed implementation outcome by running actual commands/tests and reporting exact observed results, failures, and limitations. Never present mocked endpoints, stubbed approvals, or unverified features as working production capabilities.

## Requirement Traceability
- Reference exact approved requirement IDs (`FR-*`, `NFR-*`, `AI-*`, `HITL-*`, `ANA-*`, `UI-*`, `DEV-*`) and planned verification IDs (`UAT-*`, `BENCH-*`, or [TESTING_STRATEGY.md](docs/development/TESTING_STRATEGY.md) IDs) in every implementation task and test.
- Never invent requirement IDs.
- Never mark requirements as implemented or verified without actual implementation and observed test evidence.
- Never describe planned tests as executed or passing tests.

## Security and Data Governance
- Never commit secrets, tokens, `.env` files, private keys, or customer datasets to Git. Keep `.env.example` secret-free.
- Never expose customer information or raw dataset rows to external AI providers without applicable authorization and privacy-gateway compliance.
- Use synthetic or explicitly licensed non-confidential datasets for local development and routine automated testing.
- Preserve uploaded original datasets as immutable (`V0`); transformations and restorations create new lineage versions without overwriting originals.
- Enforce backend project ownership and strict tenant/workspace isolation across every query, job, checkpoint, artifact, and API route.
- Never permit AI self-approval (`HITL-008`), timeout auto-approval (`HITL-010`), or bypassing mandatory Gate G1–G4 checks and critical validation failures (`HITL-011`).
- Hosted production configuration must fail closed if local loopback development authentication is enabled.

## Resource Constraints
- Prioritize lightweight Windows local development using existing Python 3.13 (`uv`) and Node.js 24 (`npm`).
- Do not install Docker, Redis, local PostgreSQL servers, additional WSL distributions, or local LLMs without explicit authorization.
- Respect approved proposed configurable resource and budget limits (`25 MB` max upload, `100,000 × 100` max dimensions, `1` concurrent analytical job, `1,024 MiB` worker budget, `120 s` standard operation timeout, `2` max automatic recoverable retries, `4 GB` soft / `5 GB` hard runtime quota, `500 MB` project quota, `500 MB` temporary storage within runtime allowance, `10 GB` minimum free-disk guard, `$10/month` dev AI budget, `$0.25/project` hard AI cap).
- Avoid unnecessary or heavy dependency downloads that threaten local disk headroom.

## Git Policies
- Never force-push (`git push --force`) or rewrite shared history.
- Never reset, stash, or discard unrelated user changes (`git reset --hard`, `git checkout --`, `git clean -fd`).
- Do not stage, commit, or push changes without explicit user authorization for the current task.
- Stage only specific authorized file paths; never use broad `git add .` or `git add -A` when untracked local files exist.
- Preserve committed `docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/` baselines untouched unless explicitly instructed.

## Agent Execution Boundaries
- Work exclusively within `<repository-root>`.
- Never access, inspect, or modify unrelated external projects, personal files, or system-wide configurations.
- Never purchase cloud services, create external accounts, or execute paid AI API calls without explicit authorization.
- Stop immediately and report if unexpected repository states, protected file changes, or conflicting instructions are detected.
