# MVP scope — Phase 1 approved product requirements baseline — Version 1.0

**Documentation Baseline Status:** Phase 1 approved product requirements baseline — Version 1.0 (approved 6 December 2026; distinct from application release V1.0).

Companion documents: [PRD](PRD.md), [requirements register](REQUIREMENTS_REGISTER.md), [acceptance criteria](ACCEPTANCE_CRITERIA.md), [traceability matrix](TRACEABILITY_MATRIX.md).

## Release boundary
Core release means a complete single-user governed workflow for structured tabular business analysis, not the full long-term catalogue. This document controls release inclusion and resolves earlier inconsistent uses of V1 and P0/P1; approved by product owner on 6 December 2026. Mandatory security, analytical correctness and human-governance requirements cannot be waived by feature prioritization.

| Capability | Core MVP | Conditional expansion / later |
|---|---|---|
| Project management | Create/edit/reopen/delete authorized projects; persistent state | Templates, team workspaces |
| Ingestion | CSV, XLSX, worksheet selection; one active analytical table per run | Joins, databases, ERP/APIs |
| Preparation | Profile, missing/duplicate/outlier (IQR/Z-score) detection, approved imputation/removal, types/dates/categories, basic encoding, sensitive-data detection & transmission safeguards (detection is not infallible; external transmission limits always enforced) | Advanced feature engineering; feature scaling (`Conditional V1` when ML enabled) |
| Analytics | Descriptive statistics, EDA, Pearson/Spearman correlation, aggregations, grouped comparisons, growth rates, trend calculations and basic profit margin KPIs (with method-specific validation) | Specialized industry KPI libraries, full financial ratios/common-size, inference and linear/logistic regression next increment; trees, forests, K-means, forecasts (`Conditional V1`, with mandatory metrics/leakage/baseline validation when enabled) |
| AI | One cloud provider; structured plan, registered tools, explanations, evidence-linked insights; exceeding budget triggers a safe workflow pause requiring authorized resumption | Multi-model routing, independent agents, arbitrary code sandbox |
| Governance | G1/G2 (if applicable)/G3/G4; version-specific decisions, revision, pause/resume/cancel, audit, downstream invalidation | Independent reviewers, organizational approval/escalation chains |
| Versioning | Immutable original, versioned working data, safe version restoration without overwriting originals, conservative rerun of affected downstream stages | Advanced node-level dependency optimization |
| Deliverables | Web charts/KPIs, reviewed report, basic Analysis Passport (unique ID, dataset versions, methodology, validation outcomes, human approvals, reproducibility metadata, final artifact references, JSON export, artifact integrity hashes, superseded/revoked status), structured result export | PDF/XLSX exports planned; DOCX/PPTX/custom builder, advanced passport PDF formatting, digital signatures and formal certification later |
| UI | Overview, Projects, Review Center, Reports, Settings; project tabs; professional mode | Separate proficiency modes, secondary theme |
| Hosted production | Real user authentication, session management, project ownership authorization, strict tenant/workspace isolation, backend permission enforcement (local dev identity never used in public production), durable jobs, secure storage, monitoring, backup/restore, release testing | Advanced multi-user RBAC, enterprise HA, billing, mobile apps |

Core business KPIs (aggregations, grouped comparisons, growth rates, trend calculations and basic profit margin calculations) are Core MVP; specialized industry-specific KPI libraries and financial statement ratio workflows remain deferred/next increment. All 10 basic Analysis Passport capabilities (`FR-PAS-001`–`FR-PAS-010`) and safe version restoration with downstream invalidation (`FR-DAT-012`, `FR-PRE-014`, `FR-WFL-014`) are Core MVP despite earlier P1 labels. Predictive-specific requirements (`FR-PRE-011` scaling, `FR-ANA-012` model evaluation metrics, `FR-VAL-005` leakage detection, `FR-VAL-006` baseline comparison) are `Conditional V1`: mandatory when predictive modeling is introduced, not prerequisites for descriptive Core MVP. All enabled techniques require method-specific validation and benchmark coverage, even optional ones. Unsupported methods must be rejected transparently. No unrestricted AI-generated code, local LLM, real-time streaming, deep learning or advanced optimization in core MVP.

## Milestones and work packages
| Milestone | Work packages | Exit evidence |
|---|---|---|
| V0.1 | 01 engineering skeleton; 02 application shell/projects | Running local frontend/backend, migrations, tests |
| V0.2 | 03 upload/profiling; 04 preprocessing; 05 analytics | Real input files, immutable originals, reference numerical tests |
| V0.3 | 06 AI planning; 07 governance/orchestration; 08 reports | Complete flagship workflow, four gates, recovery and evidence traceability |
| V1.0 | 09 selected extended methods (conditional); 10 production hardening | All mandatory acceptance/release gates; controlled hosted pilot |

Security, tests and validation start in each work package, not only in package 10. No time commitments. Scope changes require documented impact, requirements/test updates and owner approval. Do not use optional expansion to delay critical release fixes.

## Initial local constraints (proposed)
Windows 11, 16 GB RAM at prior audit (not current measurement); one concurrent analytical job, 25 MB upload, 100,000 rows, 100 columns maximum configurable dataset dimensions, initial worker budget 1 GiB, 120 s ordinary operation / 300 s model training, two recoverable retries. The 100,000-row × 20-column profiling benchmark in [acceptance criteria](ACCEPTANCE_CRITERIA.md) is distinct from the maximum configurable dataset dimensions; datasets at the maximum allowed dimensions must either be processed within configured resource limits or rejected gracefully. Limits must also consider decompressed file size, parsing expansion, algorithm complexity and disk use. Benchmark before relying on these caps. Next.js/TypeScript/npm, FastAPI/Python/uv, SQLite/SQLAlchemy/Alembic, DuckDB, Pandas/NumPy, LangGraph, Plotly, OpenPyXL; SciPy/Statsmodels/scikit-learn when needed. Production PostgreSQL/object storage/durable workers; no local Docker, WSL distro, Redis or local PostgreSQL required now. Pin compatible versions during Phase 2. Never commit customer data or secrets.
