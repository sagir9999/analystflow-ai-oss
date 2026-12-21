# Technology stack and dependencies

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Selections and constraints
| Layer | Initial selection | Hosted / conditional |
|---|---|---|
| Runtime | Python 3.13 via `uv`; Node 24 via `npm` | Pin compatible supported releases after resolver tests |
| Frontend | Next.js, React, TypeScript, Tailwind, shadcn/ui, Lucide | TanStack Query/Table, Plotly.js, React Hook Form, Zod as needed |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic | PostgreSQL driver when hosted integration begins |
| Data | SQLite metadata, DuckDB, Pandas, NumPy, OpenPyXL | SciPy, statsmodels and scikit-learn only by enabled method scope; PyArrow when needed |
| AI | Mock provider; LangGraph at integration | OpenAI adapter (`GPT-5 mini` provisional candidate subject to availability, cost and evaluation) |
| Checkpoints | Persistent SQLite checkpointer adapter | PostgreSQL checkpointer adapter |
| Jobs | Durable database-backed claims and leases, separate worker | PostgreSQL durable jobs; dedicated broker only if justified |
| Auth | Explicit loopback-only development identity (fail closed in prod) | Auth0 provisional candidate (not purchased/finalized), OIDC Auth Code + PKCE, BFF + session revocation |
| Testing | Pytest, HTTPX, Ruff, type checker, ESLint, Vitest | Playwright, security/accessibility checks, hosted PostgreSQL CI |
| Storage | Filesystem adapter, Parquet derived data | Private object storage adapter |

## Installation and locking
Use isolated `uv` environment with `uv.lock`, `npm` `package-lock.json` and reproducible installs. No global upgrades or uninstalls. Try existing Python 3.13 first; pin 3.12 only if documented compatibility issue justifies it. Resolve packages incrementally in Phases 3–5; verify Windows wheel availability, license, package origin, security and disk impact. Exact package versions remain open until Phase 3+. Test Linux and Windows. No dependency installs are authorized during Phase 2 documentation remediation.

## AI budget
Proposed configurable expenditure caps: **$10/month** development AI budget and **$0.25/project** hard per-project expenditure limit (`30` calls, `150k` input tokens, `30k` billable output tokens per workflow). *(Note: the `$0.10/project` figure in [deployment strategy](../development/DEPLOYMENT_STRATEGY.md) is a hypothetical average pilot consumption illustration, distinct from the `$0.25/project` hard budget cap.)* Reserve maximum estimated cost before calls, reconcile actual usage, account for provider retries and unknown-charge outcomes conservatively. Default mock AI; paid live evaluation requires separate explicit authorization. No ChatGPT subscription is assumed to cover API usage. Provider/model, current prices, privacy settings, legal terms and billing limits remain open until verified. Never silently switch provider/model or transmit real customer data.

## Local resource policy
Previously audited laptop baseline: Windows 11, 16 GB RAM (remeasure before installing dependencies). Proposed configurable local storage/memory defaults: `4 GB` runtime soft quota, `5 GB` runtime hard quota, `500 MB` project quota, `500 MB` temporary storage within the runtime allowance, `10 GB` minimum free-disk guard, `1` concurrent analytical job, `1 GiB` worker memory budget, `25 MB` max upload, `100,000 rows × 100 columns` max dimensions, `120 s` standard operation timeout, `2` max automatic recoverable retries. Avoid heavy optional packages and extra browser downloads. Do not modify system settings.
