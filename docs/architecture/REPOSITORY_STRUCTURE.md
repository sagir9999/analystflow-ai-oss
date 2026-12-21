# Repository structure

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Proposed monorepo (not created)
```text
analystflow-ai/
  docs/{product,architecture,development,decisions}/
  frontend/
    src/{app,components,features,hooks,lib,services,types,styles}/
    tests/
    package.json
    package-lock.json
  backend/
    src/analystflow/
      api/
      core/
      domain/
      services/
      repositories/
      analytical/{registry,ingestion,profiling,preprocessing,statistics,business,visualization,validation}/
      ai/{providers,prompts,schemas,graph}/
      governance/
      storage/
      workers/
    alembic/
    tests/{unit,integration,security}/
    pyproject.toml
    uv.lock
  benchmarks/{fixtures,reference_results}/
  .github/workflows/
  .env.example
  .gitignore
  README.md
```
Proposed modular monolith structure, not an exact reconstruction of earlier informal folder drafts. Verify naming and path conventions before Phase 3 code scaffolding. Keep analytical, AI, governance, and storage modules inside `backend/src/analystflow/` unless separately justified. **No application source folders, scaffolding, or migrations are created during Phase 2 documentation remediation.**

## Runtime data and repository hygiene
Runtime data root: configurable `%LOCALAPPDATA%\AnalystFlowAI` locally (outside Git). Exclude real datasets, virtual environments, caches, build artifacts, secrets, `.env` files, SQLite/DB files, logs, backups, and staging files via `.gitignore`. Commit small synthetic benchmark fixtures only; generate large stress fixtures (`100k × 100`) on demand. Never store tokens or credentials in Git URLs, code, or logs; keep secrets in ignored local config or hosted secret managers. Use relative Markdown links within `docs/`. Existing Phase 1 files in [docs/product/](../product/PRD.md), [README.md](../../README.md), and untracked remain protected and unmodified. See [system architecture](SYSTEM_ARCHITECTURE.md) and [development guidelines](../development/DEVELOPMENT_GUIDELINES.md).
