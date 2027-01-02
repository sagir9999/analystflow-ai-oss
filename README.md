# AnalystFlow AI (`analystflow-ai`)

**Autonomous Analytics. Human Governance.**

An agentic AI data analytics platform being built with human-in-the-loop governance, deterministic registered analytics, immutable dataset lineage, and evidence-linked business intelligence.

> **Pre-Release Development Status:** AnalystFlow AI is in active early development (package version `0.1.0`, **not production-ready**). The local application foundation, storage layer, dataset ingestion, dataset profiling/preview, backend governed preprocessing foundation (Phase 4.8), frontend preprocessing/Gate G2 integration (Phase 4.9), internal Core MVP analytical engine (Phase 4.10), governed analytical execution backend (Phase 4.11), analytical workspace & results frontend (Phase 4.12), dataset lifecycle backend (Phase 4.13), and dataset lifecycle frontend & Phase 4 closure audit (Phase 4.14, pending review) are implemented; project-level deletion (`DELETE /api/v1/projects/{id}`), AI orchestration agents (Phase 5), Gate G3/G4 insights/reports/passports (Phase 7), enabled `Conditional V1` statistical/regression/ML tools (Phase 6), and hosted authentication/storage/OS worker isolation (Phases 8–9) are **not yet implemented**. Production startup intentionally fails closed.
>
> **Public Open-Source Release Export:** Licensed under the [MIT License](LICENSE) (`Copyright (c) 2026 Sagir Yasin Ahmed`). See [Third-Party Notices](THIRD_PARTY_NOTICES.md) for upstream attributions. This `analystflow-ai-oss` tree is the sanitized public open-source release exported without legacy Git history from the private `analystflow-ai` development archive; ongoing open-source development will continue here once published.

---

## Project Vision

Organizations increasingly want AI-assisted data analysis without sacrificing numerical accuracy, auditability, or human accountability. AnalystFlow AI is designed to separate **AI reasoning** from **deterministic computation** and **human governance**:

- **Deterministic numbers only:** Every calculation, summary statistic, and chart is produced by registered, typed, versioned backend tools (`namespace:tool_name`). Arbitrary LLM-generated code execution, arbitrary SQL, shell access, and outbound network access from analytical workers are prohibited.
- **Human-in-the-loop gates (`G1`–`G4`):** Planned workflow execution requires explicit backend-enforced human approvals for analytical plans, material preprocessing, analytical results, and final report publication / Analysis Passport issuance. No AI self-approval or timeout auto-approval is permitted.
- **Immutable originals & full lineage:** Uploaded datasets (`V0`) are never overwritten. Parsing, transformations, and restorations produce new immutable versioned artifacts with audit trails.
- **Privacy & tenant isolation by default:** Project ownership and workspace boundaries are enforced on the backend; external AI providers never receive raw customer rows without explicit authorization and privacy-gateway rules.

---

## Architecture Overview

AnalystFlow AI is structured as a **modular monolith** (`backend/src/analystflow/` and `frontend/src/`) with typed port/adapter boundaries and strict separation between application services, deterministic computation, storage, and (in planned Phase 5+) AI orchestration.

```mermaid
flowchart LR
    Browser["Browser UI<br/>(Next.js 16 / React 19)"] -->|"Same-origin /api/bff/*"| BFF["Next.js BFF<br/>(CSRF, SSRF & Header Guards)"]
    BFF -->|"Loopback HTTP"| API["FastAPI Backend<br/>(Ownership, Validation, ProblemDetails)"]

    API --> Services["Application Services<br/>(Identity, Workspaces, Projects, Ingestion, Profiling)"]
    Services --> DB["SQLAlchemy + Alembic<br/>(SQLite local dev / PostgreSQL planned)"]
    Services --> Storage["LocalFilesystemStorageAdapter<br/>(Immutable V0 & V1 Parquet Artifacts)"]
    Services --> Analytical["Analytical Engine & DuckDB Profiler<br/>(Read-only :memory:, Typed Contracts)"]

    Services -.->|"Planned (Phase 5+)"| AI["LangGraph Orchestration<br/>& Gates G1–G4"]
    Services -.->|"Planned (Phase 7)"| Reports["Reports & Analysis Passport"]
```

*Solid nodes reflect implemented local development foundations; dashed nodes reflect planned phases documented in [`docs/architecture/SYSTEM_ARCHITECTURE.md`](docs/architecture/SYSTEM_ARCHITECTURE.md).*

### Key Design Boundaries
- **No frontend authority:** Browser components call only allowlisted same-origin `/api/bff/*` routes via TanStack Query. FastAPI remains the sole authority for identity, authorization, validation, and numerical outputs.
- **Zero enabled production analytical tools yet:** The declarative tool catalog (`analystflow.analytical.catalog`) models `87` planned tools (`55` Core MVP + `32` Conditional V1), while the default runtime registry (`registry.py`) intentionally ships frozen with zero enabled production tools until subsequent implementation phases.
- **Fail-closed production posture:** Hosted/production configurations fail closed if `development_loopback` authentication or local SQLite storage is enabled.

---

## Technology Stack

| Layer | Implemented & Locked | Planned / Deferred |
| --- | --- | --- |
| **Backend & API** | Python 3.13 (`uv`), FastAPI, Pydantic / Pydantic Settings, `python-multipart`, HTTPX, Structlog, Uvicorn | Hosted OIDC/Auth0, `session_revocations`, `Idempotency-Key` replay |
| **Database & Persistence** | SQLAlchemy 2.x, Alembic (`0001` → `0005` locally), synchronous SQLite (local dev, WAL + `FOREIGN KEYS`) | Hosted PostgreSQL driver/connectivity & RLS |
| **Data & Analytical Foundation** | DuckDB 2.0.1, Pandas 3.1.2, NumPy 2.5.5, OpenPyXL 3.1.5, `defusedxml` 0.7.1 | Enabled business/statistical tools (`scipy`, `scikit-learn`, `statsmodels`) |
| **Storage** | Immutable local filesystem adapter (`StoragePort`) with staging, SHA-256 verification, atomic `os.link`, and quota enforcement | Hosted object storage & encryption at rest |
| **AI & Governance** | Mock AI config defaults & budget guard settings only | LangGraph orchestration (`38` planned nodes), Gate `G1`–`G4` UI/runtime, Analysis Passport |
| **Frontend** | Node.js 24 (`npm`), Next.js 16, React 19, TypeScript, Tailwind CSS v4, TanStack Query v5, Lucide React | Dataset/profiling UI views, shadcn/ui, Plotly.js, Phase A UX enhancements |
| **Testing & Quality** | Pytest (`pytest-cov` `>= 80%` branch coverage), Ruff, Pyright, `pip-audit`, Vitest, React Testing Library, ESLint, `npm audit`, Playwright E2E, `scripts/check_secrets.py`, `scripts/export_openapi.py` | Standalone `gitleaks` binary, automated `push`/`pull_request` CI triggers |

---

## Current Development Status

| Phase / Increment | Status | Reference |
| --- | --- | --- |
| **Phase 1 — Product Baseline (v1.0)** | Approved (`2026-12-06`, baseline v1.0) — `329` unique requirements (`273` Core MVP, `39` Conditional V1, `17` Later) | [`docs/product/`](docs/product/PRD.md) |
| **Phase 2 — Technical Architecture Baseline (v1.0)** | Approved (`2026-12-08`, baseline v1.0) — `36` entities, `117` planned API ops, `87` planned tools, `27` ADRs | [`docs/architecture/`](docs/architecture/SYSTEM_ARCHITECTURE.md) |
| **Phase 3 — Local Application Foundation** | Approved locally (`2026-12-10`, private archive) — config, DB/Alembic, dev identity, workspaces, projects, Next.js BFF shell, CI foundation | [Closure Review](docs/implementation/PHASE_3_CLOSURE_REVIEW.md) |
| **Phase 4.1 — Analytical Engine Foundation** | Completed (private archive) — typed contracts, numerical hygiene, `87`-tool declarative catalog (zero enabled) | [Phase 4.1 Evidence](docs/implementation/PHASE_4_1_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.2 — Immutable Local Storage Adapter** | Completed (private archive; `AnalystFlow AI CI #1` overall pass) | [Phase 4.2 Evidence](docs/implementation/PHASE_4_2_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.3 — Durable Storage Metadata & Quotas** | Completed (private archive; `AnalystFlow AI CI #2` owner-reported overall pass*) | [Phase 4.3 Evidence](docs/implementation/PHASE_4_3_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.4 — Dataset Upload, Validation & V1 Ingestion** | Completed (private archive; `AnalystFlow AI CI #3` owner-reported overall pass*) | [Phase 4.4 Evidence](docs/implementation/PHASE_4_4_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.5 — Dataset Profiling & Quality Assessment** | Completed (private archive; `AnalystFlow AI CI #4` owner-reported overall pass, `4/4` jobs, `2m 54s`*; initial public OSS release `1092a59` passed `AnalystFlow AI CI #1` `4/4` jobs, `2m 55s`*) | [Phase 4.5 Evidence](docs/implementation/PHASE_4_5_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.6 — Frontend Dataset, Profiling & Quality UI Integration** | Closed (`a1da30d`, `2026-12-21`; `AnalystFlow AI CI #3` owner-reported overall pass, `4/4` jobs, `3m 3s`*) — `12` BFF routes, CSV/XLSX upload, worksheet selection, lineage, schema, profiling, quality, and DB pool-exhaustion remediation | [Phase 4.6 Evidence](docs/implementation/PHASE_4_6_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.7 — Dataset Explorer & Row-Level Data Preview (`FR-DAT-006`)** | Closed (`4ac684c`, `2026-12-22`; `AnalystFlow AI CI #4` owner-reported overall pass, `4/4` jobs, `2m 56s`*) — read-only bounded Parquet preview API (`default 50 / max 200`), BFF route, `Data Preview` tab, pagination, PII badges, zero cell-value logging | [Phase 4.7 Evidence](docs/implementation/PHASE_4_7_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.8 — Governed Data Preprocessing Foundation (Backend)** | Closed (`66ae460`, `2026-12-22`; `AnalystFlow AI CI #5` owner-reported overall pass, `4/4` jobs, `3m 24s`*) — migration `0006`, Option A draft workflows, pure-Python RFC 8785 JCS hashing, 12 Core MVP `preprocessing:*` tools, G2 approvals/invalidation, durable `202` execution, immutable `V2+` lineage (`32` OpenAPI paths) | [Phase 4.8 Evidence](docs/implementation/PHASE_4_8_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.9 — Frontend Preprocessing & Human Governance Integration** | Closed (`1053440`, `2026-12-22`; `AnalystFlow AI CI #6` owner-reported overall pass, `4/4` jobs, `3m 22s`*) — `12` raw-JSON BFF routes, typed contracts, visual 12-tool recipe builder, exact vs sample-only preview, live Gate G2 queue & decision UI, durable job polling, scope-change cache clearing, `12/12` live E2E | [Phase 4.9 Evidence](docs/implementation/PHASE_4_9_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.10 — Registered Analytical & Statistical Engine (Internal)** | Closed (`2304397`, `2026-12-22`; `AnalystFlow AI CI #7` owner-reported overall pass, `4/4` jobs, `3m 37s`*) — `24` Core MVP tools (`descriptive:*`, `eda:*`, `correlation:*`, `business:*`), `BENCH-001` exact parity (`<= 1e-12`), `32` `Conditional V1` tools kept disabled (incl. `statistics:*` & `regression:*`), default AI registry frozen at `0` enabled tools | [Phase 4.10 Evidence](docs/implementation/PHASE_4_10_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.11 — Governed Analytical Execution Backend** | Closed (`4800b5a`, `2026-12-22`; `AnalystFlow AI CI #8` owner-reported overall pass, `4/4` jobs, `3m 33s`*) — migration `0007` (`7` tables + `execute_analytical_plan`), Option A G1 atomic enqueue, TOCTOU publication revalidation, aggregate limits, `20` approved API ops (`51` OpenAPI paths), results strictly `pending_gate`/`blocked` (G3 deferred), JSON export integrity check, `0` AI-enabled tools | [Phase 4.11 Evidence](docs/implementation/PHASE_4_11_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.12 — Analytical Workspace & Results Frontend** | Closed (`feb8738`, `2026-12-22`; `AnalystFlow AI CI #9` owner-reported overall pass, `4/4` jobs, `4m 21s`*) — `19` BFF routes (`20` ops), manual `24`-tool plan builder (`32` Conditional V1 disabled), schema-driven parameter editor, immutable plan revisions, Gate G1 explicit confirmation, execution monitoring & attempt history, authentic tables/charts, validation checks, secure JSON download, `15/15` live E2E | [Phase 4.12 Evidence](docs/implementation/PHASE_4_12_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.13 — Dataset Lifecycle Backend** | Closed (`68ef432`, `2026-12-22`; `AnalystFlow AI CI #10` owner-reported overall pass, `4/4` jobs, `4m 18s`*) — immutable version restoration (`POST /datasets/{id}/restorations`) with downstream G1/G2 invalidation, allowlisted metadata editing (`PATCH /datasets/{id}`), controlled reference-checked soft deletion (`DELETE /datasets/{id}`) with durable `pending_reconciliation`, shared-artifact protection & quota release (`52` OpenAPI paths) | [Phase 4.13 Evidence](docs/implementation/PHASE_4_13_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 4.14 — Dataset Lifecycle Frontend & Phase 4 Closure Audit** | Closed (`2285765`, `2026-12-23`; `AnalystFlow AI CI #11` owner-reported overall pass, `4/4` jobs, `4m 16s`*) — raw-JSON BFF routes (`PATCH`/`DELETE /datasets/{id}`, `POST /datasets/{id}/restorations`), accessible Edit/Restore/Delete UI (`pending_reconciliation` disclosure), `16/16` Vitest (`73/73`), `18/18` live E2E, and formal Phase 4 closure audit | [Phase 4.14 Evidence](docs/implementation/PHASE_4_14_IMPLEMENTATION_EVIDENCE.md) · [Closure Report](docs/implementation/PHASE_4_CLOSURE_REPORT.md) |
| **Phase 4.15 — Controlled Project Deletion & Final Closure** | **Closed** (`19c3159`, `2026-12-23`; `AnalystFlow AI CI #14` owner-reported overall pass, `4/4` jobs, `4m 26s`*) — migration `0008`, `DELETE /api/v1/projects/{id}`, `ProjectDeletePanel`, DB pool-leak fix, `CI #12`/`#13` remediations (`19/19` Vitest `83/83`, `20/20` live E2E) | [Phase 4.15 Evidence](docs/implementation/PHASE_4_15_IMPLEMENTATION_EVIDENCE.md) · [Closure Report](docs/implementation/PHASE_4_CLOSURE_REPORT.md) |
| **Phase 5.1 — Governed AI Provider Gateway & Architecture Reconciliation** | **Closed** (`e9aab6e`, `2026-12-23`; `AnalystFlow AI CI #15` owner-reported overall pass, `4/4` jobs, `4m 22s`*) — mock-only `DeterministicMockAIProvider` gateway (`ai/`), deny-by-default privacy/PII/secret/path policy, in-memory budgets with timed-out concurrency slot retention, defense-in-depth framing, strict JSON/tool-registry validation, metadata-only audits (`247` backend tests `90.14%` cov, `147` regression, `83/83` Vitest, `20/20` E2E; `0` new deps/migrations/routes) | [Phase 5.1 Evidence](docs/implementation/PHASE_5_1_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 5.2 — Durable AI Usage, Budget & Conversation Persistence** | **Closed** (`367e044`, `2026-12-23`; `AnalystFlow AI CI #16` owner-reported overall pass, `4/4` jobs, `5m 12s`*) — migration `0009` (`budgets`, `ai_usage_records`, `conversations`, `messages`), `BIGINT` micro-USD, truthful overrun & late stale-overrun accounting, unreleased slot gating across all outcomes, pre-invocation durable `202` idempotency claim, 3-phase non-locking mock conversation lifecycle, `9` API ops (`59` OpenAPI paths), read-only GETs, Phase 4.15 deletion guards (`257` backend tests `89.97%` cov, `157` regression, `83/83` Vitest, `20/20` E2E) | [Phase 5.2 Evidence](docs/implementation/PHASE_5_2_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 5.3 — LangGraph Orchestration Foundation** | **Closed** (`8a17a2c`, `2026-12-28`; `AnalystFlow AI CI #17` owner-reported overall pass, `4/4` jobs, `5m 21s`*) — `langgraph==1.3.6` + `langgraph-checkpoint-sqlite==3.2.0` (`sqlite-vec` unused transitive dep), migration `0010` (`workflow_steps` + `8` additive `workflows` columns; `jobs` unchanged), isolated SQLite checkpointer (`pickle_fallback=False`, strict allowlist), `10` approved workflow/job control APIs (`69` OpenAPI paths), G1 observe-only / G2 explicit-exec semantics, `workflow_steps` deletion guard (`263` full-run `89.54%` cov, `164/164` regression, `83/83` Vitest, `20/20` E2E) | [Phase 5.3 Evidence](docs/implementation/PHASE_5_3_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 5.4 — Governed AI Analytical Planning** | **Closed** (`7f9adf4`, `2026-12-29`; `AnalystFlow AI CI #18` owner-reported overall pass, `4/4` jobs, `6m 00s`*) — migration `0011` (`objective_versions` + `plan_versions` provenance columns), dedicated 24-tool draft-only planning registry (`default` registry at `0`), mock-only 3-phase pipeline, clarification outcome, deterministic column/dtype/DAG/SQL-injection validation, backward-compatible `POST` plan/revision contracts (`69` OpenAPI paths preserved), `objective_versions` deletion guard (`268 passed, 1 skipped`, `89.15%` cov, `168/168` regression, `83/83` Vitest, `20/20` E2E) | [Phase 5.4 Evidence](docs/implementation/PHASE_5_4_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 5.5 — AI Analyst Frontend Integration** | **Closed** (`6618208`, `2026-12-29`; `AnalystFlow AI CI #19` owner-reported overall pass, `4/4` jobs, `10m 44s`, Playwright job `6m 32s`*) — `17` new BFF routes (`19` ops) + `optionalIdempotencyKey` fix on `POST /analytical-plans`, typed `ai-client.ts` & strict validators, scoped `queryKeys` & eviction, `AiAnalystWorkspace` (`/projects/{id}/analyst`), live `AiAnalystPanel` (`UI-019`), `0` backend/migration/dep changes (`69` OpenAPI paths, migration `0011`), `98/98` Vitest, `22/22` live E2E | [Phase 5.5 Evidence](docs/implementation/PHASE_5_5_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 5.6 — Integrated Acceptance Testing & Phase 5 Closure Audit** | **Conditionally Closed** (`1d829b0`, `2026-12-29`; `AnalystFlow AI CI #21` owner-reported overall pass, `4/4` jobs, `6m 20s`*) — `test_phase56_integrated_acceptance.py`, `CI #20` TOCTOU deletion/AI-plan fixes (`120/120` consecutive runs), conditional Phase 5 closure (`FR-WFL-006` → Phase 8; live LLM & standalone `GET /objective-versions` outstanding) | [Phase 5.6 Evidence](docs/implementation/PHASE_5_6_IMPLEMENTATION_EVIDENCE.md) · [Closure Report](docs/implementation/PHASE_5_CLOSURE_REPORT.md) |
| **Phase 6.1 — Conditional V1 Baseline Audit** | **Completed** (read-only audit) — audited all `32` `Conditional V1` tools; corrected Phase 6 sequence to `8 + 10 + 3 + 11 = 32` | [Phase 6.2 Evidence](docs/implementation/PHASE_6_2_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 6.2 — Advanced Business Analytics** | **Closed** (`7e01207`, `2026-12-29`; `AnalystFlow AI CI #22` owner-reported overall pass, `4/4` jobs, `6m 21s`*) — `8` zero-dependency manual-only `business:*` tools (`32` manual / `24` AI-proposable / `0` autonomous / `24` disabled; `69` OpenAPI paths, migration `0011`, `286 passed, 1 skipped`, `89.31%` cov, `98/98` Vitest, `22/22` E2E) | [Phase 6.2 Evidence](docs/implementation/PHASE_6_2_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 6.3 — Statistical Hypothesis Testing** | **Closed** (`0e4246c`, `2027-01-02`; `AnalystFlow AI CI #23` owner-reported overall pass, `4/4` jobs, `5m 36s`*) — `scipy==1.18.1` (`BSD-3-Clause`, zero new transitive deps), `10` manual-only `statistics:*` tools (`42` manual / `24` AI-proposable / `0` autonomous / `14` disabled; `299 passed, 1 skipped`, `89.06%` cov, `199/199` regression, `98/98` Vitest, `22/22` E2E, `0` npm/Python vulns via Option A dev-lockfile patch) | [Phase 6.3 Evidence](docs/implementation/PHASE_6_3_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 6.4 — Linear Regression & Regression Evaluation** | **Closed** (`ee23f74`, `2027-01-02`; `AnalystFlow AI CI #24` owner-reported overall pass, `4/4` jobs, `5m 19s`*) — zero new deps (`numpy==2.5.5` + `scipy==1.18.1`), `3` manual-only tools (`regression:linear_simple`, `regression:linear_multiple`, `ml:regression_evaluation`; `45` manual / `24` AI-proposable / `0` autonomous / `11` disabled; `307 passed, 1 skipped`, `88.85%` cov, `207/207` regression, `98/98` Vitest, `22/22` E2E, `0` npm/Python vulns) | [Phase 6.4 Evidence](docs/implementation/PHASE_6_4_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 6.5a — Scaling, Classification & Classification Evaluation** | **Closed** (`bb42d2a`, `2027-01-02`; `AnalystFlow AI CI #25` owner-reported overall pass, `4/4` jobs, `6m 00s`*) — `scikit-learn==1.10.0` (+ `joblib`, `cloudpickle`, `narwhals`, `threadpoolctl`; zero `statsmodels`), `6` manual-only tools (`preprocessing:{standard,minmax}_scale`, `ml:{logistic_regression,decision_tree,random_forest,classification_evaluation}`; `51` manual / `24` AI-proposable / `0` autonomous / `5` disabled; single-threaded, zero model serialization; `314 passed, 1 skipped`, `88.73%` cov, `214/214` regression, `98/98` Vitest, `22/22` E2E, `0` npm/Python vulns) | [Phase 6.5a Evidence](docs/implementation/PHASE_6_5A_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 6.5b — Clustering & Forecasting** | **Closed** (`9db27b1`, `2027-01-02`; `AnalystFlow AI CI #26` owner-reported overall pass, `4/4` jobs, `7m 04s`*) — zero new deps, final `5` manual-only tools (`ml:{kmeans,clustering_evaluation,forecast_naive,forecast_moving_average,forecast_evaluation}`; **`56/56` manual** / `24` AI-proposable / `0` autonomous / `0` disabled / `32` AI-blocked; deterministic seeds, anti-leakage `fixed_origin` vs `rolling`, train-only `MASE`; `321 passed, 1 skipped`, `88.47%` cov, `221/221` regression, `0.89s` SLA, `98/98` Vitest, `22/22` E2E, `0` npm/Python vulns) | [Phase 6.5b Evidence](docs/implementation/PHASE_6_5B_IMPLEMENTATION_EVIDENCE.md) |
| **Phase 6.6 — Frontend Analytical Integration** | **Ready for Review** (uncommitted) — zero backend/dep/migration/API changes (`69` OpenAPI paths), catalogue-driven `ToolPicker` (search, dynamic categories, scope filters, `56` manual / `31` non-plan disabled), verified-only governance metadata, constraint-complete `SchemaParameterEditor` (all `56` live schemas tested, explicit `null` vs omitted, stale-schema guard), `7` specialized result families (`business`, `statistics`, `regression`, `scaling`, `classification`, `clustering`, `forecasting`) + bounded fallback, **`102/102` Vitest**, `22/22` E2E (`56.1s`), `0` npm vulns | [Phase 6.6 Evidence](docs/implementation/PHASE_6_6_IMPLEMENTATION_EVIDENCE.md) |
| **Frontend Experience Workstream (Phase A)** | Approved in principle (`2026-12-16`); execution deferred | [Workstream Doc](docs/implementation/FRONTEND_EXPERIENCE_WORKSTREAM.md) |

*\*Raw per-test Linux CI logs for private-archive runs `#2`–`#4` and public-repo runs `#1` (`1092a59`), `#3` (`a1da30d`), `#4` (`4ac684c`), `#5` (`66ae460`), `#6` (`1053440`), `#7` (`2304397`), `#8` (`4800b5a`), `#9` (`feb8738`), `#10` (`68ef432`), `#11` (`2285765`), `#14` (`19c3159`), `#15` (`e9aab6e`), `#16` (`367e044`), `#17` (`8a17a2c`), `#18` (`7f9adf4`), `#19` (`6618208`, `10m 44s` / Playwright `6m 32s`), `#21` (`1d829b0`, `6m 20s`), `#22` (`7e01207`, `6m 21s`), `#23` (`0e4246c`, `5m 36s`), `#24` (`ee23f74`, `5m 19s`), `#25` (`bb42d2a`, `6m 00s`), and `#26` (`9db27b1`, `7m 04s`) were not directly inspected from this local environment (`gh` CLI unavailable); `.github/workflows/ci.yml` is currently `workflow_dispatch`-only pending owner confirmation of GitHub Actions account safeguards.*

### Implemented Capabilities
- **Backend & Security Foundation:** Typed central configuration (`Settings`), secret-redacting structured logs, `X-Request-ID` correlation, centralized `ProblemDetails` errors, explicit loopback CORS allowlist, `TrustedHostMiddleware`, and `LocalMutationSecurityMiddleware` (`Origin`/`Referer`/`Sec-Fetch-Site` + `application/json` checks).
- **Database & Migrations:** Portable SQLAlchemy `Base`/`UTCDateTime` conventions, SQLite WAL + `SYNCHRONOUS = FULL` + `PRAGMA foreign_keys = ON`, controlled session scopes, and sequential Alembic migrations (`0001_initial_schema` → `0002_identity_foundation` → `0003_workspace_project_foundation` → `0004_storage_metadata_foundation` → `0005_dataset_profiling_foundation` locally in Phase 4.5).
- **Identity, Workspaces & Projects:** `DevelopmentLoopbackIdentityProvider`, idempotent provisioning CLIs (`provision-dev-identity`, `provision-dev-workspace`), deny-by-default DB-backed ownership enforcement (`404` across tenants), keyset cursor pagination, and optimistic concurrency (`expected_row_version` → `409 STALE_VERSION_CONFLICT`).
- **Storage & Dataset Ingestion (Phases 4.2–4.4):** Symlink/junction/Win32 long-path guarded `LocalFilesystemStorageAdapter`, exclusive `64 KiB` streaming with incremental SHA-256 and atomic `os.link` publication, cross-process `BEGIN IMMEDIATE` quota tracking, multipart upload with MIME/magic/ZIP-bomb/XXE/`vbaProject` guards, immutable `V0` originals, XLSX worksheet inspection/selection, and DuckDB `V1` Parquet materialization.
- **Dataset Profiling & Quality Assessment (Phase 4.5):** `jobs`, `job_attempts`, and `dataset_profiles` schema, read-only DuckDB `:memory:` profiler (`memory_limit='512MB'`, `threads=2`), finite JSON sanitization (`None` vs. `0`), missingness/duplicates/cardinality/IQR & Z-score outlier flags, heuristic PII redaction (`top_values_redacted=True` + disclaimer), durable `202 Accepted` profiling jobs with fencing-checked success/failure handling, and `6` profiling/job endpoints (`19` total paths in `contracts/openapi.foundation.json`).
- **Frontend Foundation & BFF:** Same-origin `/api/bff/*` routes with SSRF origin validation, CSRF checks, header stripping, and `Cache-Control: no-store`. Live Overview, Projects (keyset pagination), Project Creation, Project Detail, Metadata Edit (`409` conflict recovery), and Settings views; Review Center, Reports, and AI Analyst panels are honestly labeled as deferred.

### Not Yet Implemented
Hosted OIDC/Auth0 login and `session_revocations`; `POST /api/v1/projects` `Idempotency-Key` replay (`FR-WFL-010`); Conditional V1 archive/restore (`FR-PRJ-008`); `workspace_memberships` / team sharing; remaining domain/auxiliary tables; hosted PostgreSQL connectivity; `32` `Conditional V1` statistical/ML/scaling tools (Phase 6); hosted object storage and encryption at rest; OS worker cgroups / Job Objects (`SEC-OS-01`); AI orchestration agents, automatic retries, cancellation, and crash-restart recovery (Phase 5); and Gate G3/G4 insights, reports & Analysis Passports (Phase 7).

---

## Installation & Quick Start (Local Development Only)

### Prerequisites
- **Python 3.13** and [`uv`](https://docs.astral.sh/uv/)
- **Node.js 24** and `npm`
- **Git**
- At least `10 GB` free disk space (and `>= 3 GB` available RAM recommended before Next.js builds or Playwright suites). No Docker, Redis, local PostgreSQL server, or local LLM is required.

### 1. Clone & Configure (Optional)
```powershell
git clone https://github.com/sagir9999/analystflow-ai-oss.git
cd analystflow-ai-oss
```
Defaults work out of the box for local loopback development. To customize settings, copy `.env.example` to an untracked `.env` file. **Never commit `.env`, credentials, or customer datasets.**

### 2. Backend Setup & Startup (`backend/`)
Runtime data and the local synchronous SQLite database live outside Git under `%LOCALAPPDATA%\AnalystFlowAI\database\analystflow.db` on Windows:

```powershell
cd backend
uv sync --locked
uv run --locked --no-python-downloads alembic upgrade head
uv run --locked --no-python-downloads alembic current
uv run --locked --no-python-downloads python -m analystflow provision-dev-identity
uv run --locked --no-python-downloads python -m analystflow provision-dev-workspace
uv run --locked --no-python-downloads python -m analystflow
```

- **Backend API:** `http://127.0.0.1:8000`
- **Interactive API Docs (dev):** `http://127.0.0.1:8000/docs` · ReDoc: `http://127.0.0.1:8000/redoc` · OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`
- **Security note:** Use `python -m analystflow` (not bare `uvicorn --host ...`) so loopback host checks and disabled raw access logs remain enforced. Local SQLite is **not** encrypted at rest; `development_loopback` is a synthetic development identity only.

### 3. Frontend Setup & Startup (`frontend/`)
In a separate terminal:

```powershell
cd frontend
# On Windows, set PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 to reuse system Chrome/Edge
npm ci
npm run typecheck
npm run lint
npm run test
npm run build
npm run dev
```

- **Frontend URL:** `http://127.0.0.1:3000/`
- **Implemented UI routes:** `/`, `/overview`, `/projects`, `/projects/new`, `/projects/{id}/{analyst,dataset,analysis,workflow,validation,insights,history}`, `/reviews`, `/reports`, `/settings`.
- **Implemented BFF routes (`20` total):** `/api/bff/health/{live,ready}`, `/api/bff/v1/me`, `/api/bff/v1/workspaces`, `/api/bff/v1/workspaces/{workspaceId}`, `/api/bff/v1/projects`, `/api/bff/v1/projects/{projectId}`, `/api/bff/v1/projects/{projectId}/datasets`, `/api/bff/v1/datasets/{datasetId}`, `/api/bff/v1/datasets/{datasetId}/worksheets`, `/api/bff/v1/datasets/{datasetId}/worksheet-selections`, `/api/bff/v1/datasets/{datasetId}/versions`, `/api/bff/v1/dataset-versions/{versionId}`, `/api/bff/v1/dataset-versions/{versionId}/{preview,schema,profile-jobs,profile,quality}`, `/api/bff/v1/jobs/{jobId}`, `/api/bff/v1/jobs/{jobId}/attempts`.

### 4. Implemented Backend API Endpoints (`20` OpenAPI Paths)
- **Health:** `GET /health/live`, `GET /health/ready` *(checks config, DB, Alembic revision `0003_workspace_project_foundation`, provisioned dev identity/workspace; always reports `hosted_auth: "not_implemented"` and `full_product_ready: false`)*
- **Identity, Workspaces & Projects:** `GET /api/v1/me`, `GET /api/v1/workspaces`, `GET /api/v1/workspaces/{workspace_id}`, `POST/GET /api/v1/projects`, `GET/PATCH /api/v1/projects/{project_id}`
- **Datasets & Ingestion (Phases 4.3–4.4):** `POST/GET /api/v1/projects/{project_id}/datasets`, `GET /api/v1/datasets/{dataset_id}`, `GET /api/v1/datasets/{dataset_id}/versions`, `GET /api/v1/datasets/{dataset_id}/worksheets`, `POST /api/v1/datasets/{dataset_id}/worksheet-selections`, `GET /api/v1/dataset-versions/{version_id}`
- **Preview, Profiling & Jobs (Phases 4.5 & 4.7):** `GET /api/v1/dataset-versions/{version_id}/preview`, `GET /api/v1/dataset-versions/{version_id}/schema`, `POST /api/v1/dataset-versions/{version_id}/profile-jobs`, `GET /api/v1/dataset-versions/{version_id}/profile`, `GET /api/v1/dataset-versions/{version_id}/quality`, `GET /api/v1/jobs/{job_id}`, `GET /api/v1/jobs/{job_id}/attempts`

---

## Verification & Quality Checks

### Repository Hygiene & Contract Parity (from repo root)
```powershell
python scripts/check_secrets.py
python scripts/export_openapi.py --check
git diff --check
```

### Backend Tests, Lint, Typecheck & Audit (from `backend/`)
```powershell
uv run --locked --no-python-downloads pytest -v -m "not e2e" --cov=src/analystflow
uv run --locked --no-python-downloads pytest -m regression
ruff check . ../scripts
ruff format --check . ../scripts
pyright
uv run --no-sync python -m pip_audit --local --progress-spinner off
```

### Frontend Checks & Isolated E2E (from `frontend/`)
```powershell
npm run typecheck
npm run lint
npm run test
npm audit --audit-level=moderate
npm run build
npm run test:e2e
```

---

## Operational Safeguards & Troubleshooting

- **Graceful shutdown:** Stop backend and frontend with `Ctrl+C` or `SIGTERM` so SQLite WAL checkpoints flush cleanly. Avoid `.cmd`/`npm` wrappers in automated daemon scripts.
- **Test isolation:** `backend/tests/conftest.py` redirects `LOCALAPPDATA` per test; `frontend/scripts/run-e2e.mjs` and `scripts/verify_foundation_lifecycle.py` bind ephemeral loopback ports and isolated temporary directories (`analystflow-e2e-*` / `analystflow-p311-*`), leaving `%LOCALAPPDATA%\AnalystFlowAI` untouched.
- **Resource & budget defaults:** `25 MB` max upload, `100,000 × 100` max dimensions, `1` concurrent analytical job, `1,024 MiB` worker budget, `120 s` standard timeout, `2` max recoverable retries, `4 GB` soft / `5 GB` hard runtime quota, `500 MB` project quota, `10 GB` minimum free-disk guard, `$10/month` dev / `$0.25/project` hard AI cap (mock AI active by default).
- **Known non-blocking dependency notices:** `eslint@9.39.5` deprecation notice (pinned via `eslint-config-next@16.5.1`), Starlette `httpx` notice in `TestClient`, optional platform packages (`@emnapi/runtime`, `@img/sharp-wasm32`, `tslib`) in `frontend/node_modules`, and `pip-audit` skipping editable local `analystflow-ai 0.1.0`.
- **Common local issues:**
  - `/health/ready` or `/api/bff/health/ready` returns `503`: verify `alembic upgrade head`, `provision-dev-identity`, and `provision-dev-workspace` ran against your active `LOCAL_RUNTIME_ROOT` / `DATABASE_URL`.
  - Isolated ports return `500 BFF_CONFIGURATION_ERROR` or `403 ORIGIN_NOT_ALLOWED`: align `BACKEND_API_BASE_URL`, `BACKEND_ALLOWED_PORTS`, `ANALYSTFLOW_ALLOWED_ORIGIN`, and backend `CORS_ALLOWED_ORIGINS` / `FRONTEND_URL`.

---

## Repository Organization

```text
analystflow-ai/
  .github/workflows/ci.yml                            # Pinned-SHA CI workflow (workflow_dispatch only)
  docs/product/                                       # Approved Phase 1 product baseline (5 files)
  docs/{architecture,development,decisions}/          # Approved Phase 2 architecture baseline (16 files)
  docs/implementation/                                # Non-baseline phase evidence & workstreams (8 files)
  backend/alembic/                                    # Alembic configuration & sequential migrations
  backend/src/analystflow/                            # FastAPI modular monolith package
  backend/tests/                                      # Unit, integration, security, contract, migration & regression tests
  contracts/openapi.foundation.json                   # Deterministic exported OpenAPI snapshot
  frontend/src/                                       # Next.js App Router UI shell & BFF routes
  frontend/scripts/run-e2e.mjs                        # Isolated ephemeral E2E launcher
  frontend/tests/                                     # Vitest unit/BFF/integration & Playwright E2E specs
  benchmarks/                                         # Synthetic non-PII benchmark fixtures & references
  scripts/                                            # Secret scanner, OpenAPI exporter, lifecycle verifier
  tests/                                              # Cross-cutting tests root (placeholder)
  AGENTS.md                                           # Repository-level AI agent instructions
  LICENSE                                             # MIT License (Copyright (c) 2026 Sagir Yasin Ahmed)
  THIRD_PARTY_NOTICES.md                              # Upstream dependency license & attribution notices
  CONTRIBUTING.md                                     # Contributor workflow & verification standards
  SECURITY.md                                         # Security posture & vulnerability disclosure policy
  CODE_OF_CONDUCT.md                                  # Contributor Covenant v2.1
  .env.example                                        # Secret-free configuration template
```

---

## Documentation Index

### Community, Licensing & Governance
- [MIT License](LICENSE)
- [Third-Party Notices](THIRD_PARTY_NOTICES.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)

### Product Baseline (`docs/product/`)
- [Product Requirements Document (PRD)](docs/product/PRD.md)
- [MVP Scope (Controlling Release Scope)](docs/product/MVP_SCOPE.md)
- [Requirements Register](docs/product/REQUIREMENTS_REGISTER.md)
- [Acceptance Criteria](docs/product/ACCEPTANCE_CRITERIA.md)
- [Product Traceability Matrix](docs/product/TRACEABILITY_MATRIX.md)

### Architecture, Development & Decisions (`docs/architecture/`, `docs/development/`, `docs/decisions/`)
- [System Architecture](docs/architecture/SYSTEM_ARCHITECTURE.md)
- [Technology Stack & Dependencies](docs/architecture/TECHNOLOGY_STACK.md)
- [Repository Structure](docs/architecture/REPOSITORY_STRUCTURE.md)
- [Database & Entity Design](docs/architecture/DATABASE_DESIGN.md)
- [Backend API Specification](docs/architecture/API_SPECIFICATION.md)
- [Dataset & Artifact Storage](docs/architecture/STORAGE_ARCHITECTURE.md)
- [Registered Analytical Engine](docs/architecture/ANALYTICAL_ENGINE.md)
- [LangGraph Workflow & AI Orchestration](docs/architecture/AI_ORCHESTRATION.md)
- [Human Governance & State Machine](docs/architecture/HUMAN_GOVERNANCE.md)
- [Security & Authentication](docs/architecture/SECURITY_ARCHITECTURE.md)
- [Frontend Technical Architecture](docs/architecture/FRONTEND_ARCHITECTURE.md)
- [Architecture Traceability](docs/architecture/ARCHITECTURE_TRACEABILITY.md)
- [Development Guidelines](docs/development/DEVELOPMENT_GUIDELINES.md)
- [Testing Strategy](docs/development/TESTING_STRATEGY.md)
- [Deployment & Operations Strategy](docs/development/DEPLOYMENT_STRATEGY.md)
- [Consolidated Architecture Decision Register](docs/decisions/ARCHITECTURE_DECISIONS.md)

### Non-Baseline Implementation Evidence (`docs/implementation/`)
- [Phase 3 Implementation Evidence Register](docs/implementation/PHASE_3_IMPLEMENTATION_EVIDENCE.md)
- [Phase 3 Application Foundation Closure Review](docs/implementation/PHASE_3_CLOSURE_REVIEW.md)
- [Phase 4.1 Implementation Evidence](docs/implementation/PHASE_4_1_IMPLEMENTATION_EVIDENCE.md)
- [Phase 4.2 Implementation Evidence](docs/implementation/PHASE_4_2_IMPLEMENTATION_EVIDENCE.md)
- [Phase 4.3 Implementation Evidence](docs/implementation/PHASE_4_3_IMPLEMENTATION_EVIDENCE.md)
- [Phase 4.4 Implementation Evidence](docs/implementation/PHASE_4_4_IMPLEMENTATION_EVIDENCE.md)
- [Phase 4.5 Implementation Evidence](docs/implementation/PHASE_4_5_IMPLEMENTATION_EVIDENCE.md)
- [Frontend Experience Enhancement Workstream (Phase A)](docs/implementation/FRONTEND_EXPERIENCE_WORKSTREAM.md) *(deferred)*

---

## Contributing

Please read [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md), and [`SECURITY.md`](SECURITY.md) before opening issues or pull requests. All contributions must preserve the `21` approved Phase 1/2 baseline documents, use synthetic test data only, follow modular monolith boundaries, and report exact observed verification results.

---

## Security & Governance Summary

- **No arbitrary code execution** from LLMs; registered, versioned tools only.
- **Human-in-the-loop gates (`G1`–`G4`)** planned and enforced server-side (no self-approval or timeout auto-approval).
- **Immutable `V0` originals** and lineage-preserving dataset versions.
- **Fail-closed production auth & storage guards** plus strict backend ownership checks.
- Report security issues privately per [`SECURITY.md`](SECURITY.md).

---

## License

Licensed under the [MIT License](LICENSE) — Copyright © 2026 Sagir Yasin Ahmed.

Third-party dependency licenses and attribution notices (including `MPL-2.0`, `CC-BY-4.0`, and optional binary-distribution notes for `LGPL-3.0-or-later` packages) are documented in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
