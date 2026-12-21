# Requirements register — Phase 1 approved product requirements baseline — Version 1.0

**Documentation Baseline Status:** Phase 1 approved product requirements baseline — Version 1.0 (approved 6 December 2026; distinct from application release V1.0).

Companion documents: [PRD](PRD.md), [MVP scope](MVP_SCOPE.md), [acceptance criteria](ACCEPTANCE_CRITERIA.md), [traceability matrix](TRACEABILITY_MATRIX.md).

Functional IDs and original priorities are retained from Section 1.8 of [PRD](PRD.md). Release inclusion is governed by [MVP scope](MVP_SCOPE.md), not priority alone; mandatory security, analytical correctness and human-governance requirements cannot be waived by feature prioritization. All rows are approved in the documentation baseline and remain not yet implemented. Test coverage mappings are tracked in [traceability matrix](TRACEABILITY_MATRIX.md).

## Release scope classifications
- **Core MVP**: Required for the governed single-user tabular business analytics workflow and hosted V1.0 release baseline (delivering V0.1–V0.3 locally and hardened for V1.0 hosted release).
- **Conditional V1**: Included in V1.0 expansion or conditional increments only when explicitly enabled, or required as a mandatory correctness/validation safeguard whenever its associated capability (e.g., predictive modeling) is introduced; never a prerequisite for descriptive Core MVP.
- **Later**: Deferred beyond the Core MVP and Conditional V1 release boundary (post-V1.0 roadmap capabilities).

## User management
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-USR-001 | Registration: Create authenticated user accounts for hosted workspace access without using local development identities in public production. | P0 | Core MVP | NFR-SEC-001 |
| FR-USR-002 | Login and logout: Authenticate users securely into hosted workspaces and terminate active sessions cleanly on sign-out. | P0 | Core MVP | FR-USR-006, NFR-SEC-001, NFR-SEC-014 |
| FR-USR-003 | Identity recovery: Provide secure password/account recovery workflows for authenticated hosted users. | P0 | Core MVP | NFR-SEC-001 |
| FR-USR-004 | Profile management: Allow users to view and update basic account profile metadata. | P1 | Later | — |
| FR-USR-005 | Role-based access control: Enforce mandatory backend project-ownership authorization and strict tenant/workspace isolation in Core MVP; advanced multi-user role assignment (Admin, Analyst, Reviewer, Viewer) is deferred. | P0 | Core MVP | NFR-SEC-002, NFR-SEC-003, FR-USR-009, FR-USR-010, FR-HIT-015 |
| FR-USR-006 | Session management: Issue, validate, expire and revoke user sessions securely on the backend. | P0 | Core MVP | FR-USR-002, NFR-SEC-014 |
| FR-USR-007 | Preferences: Persist user interface and workspace display preferences across sessions. | P1 | Conditional V1 | UI-018 |
| FR-USR-008 | MFA: Support optional multi-factor authentication as a security enhancement for user accounts. | P1 | Conditional V1 | NFR-SEC-016 |
| FR-USR-009 | Organization accounts: Support multi-user organization tenants with shared governance boundaries. | P2 | Later | FR-USR-005, FR-USR-010, FR-HIT-016 |
| FR-USR-010 | Team invitations: Invite and manage additional workspace members within an organization account. | P2 | Later | FR-USR-005, FR-USR-009 |

## Project management
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-PRJ-001 | Create projects: Create an analytical project workspace persisted in backend storage. | P0 | Core MVP | NFR-SCL-004 |
| FR-PRJ-002 | Define objectives: Capture structured business objectives and analytical goals for a project. | P0 | Core MVP | FR-PLN-001 |
| FR-PRJ-003 | Edit metadata: Update project title, description and non-immutable metadata fields safely. | P0 | Core MVP | — |
| FR-PRJ-004 | Display status: Display backend-owned project and workflow lifecycle states accurately in the UI. | P0 | Core MVP | FR-WFL-005, UI-005 |
| FR-PRJ-005 | Reopen projects: Reopen persisted projects and restore prior state, artifacts and audit history. | P0 | Core MVP | FR-WFL-005, FR-WFL-006 |
| FR-PRJ-006 | Associate datasets: Link uploaded structured datasets and active dataset versions to a project. | P0 | Core MVP | FR-DAT-001, FR-DAT-002, FR-DAT-009 |
| FR-PRJ-007 | Search and filter: Search and filter projects by metadata, status or recent activity. | P1 | Conditional V1 | — |
| FR-PRJ-008 | Archive and restore: Archive inactive projects and restore archived projects to active status. | P1 | Conditional V1 | — |
| FR-PRJ-009 | Authorized deletion: Delete projects and associated data/artifacts per retention and authorization rules (distinct from prohibited AI overwriting of originals). | P0 | Core MVP | NFR-PRV-002, NFR-PRV-003, UI-017 |
| FR-PRJ-010 | Duplicate configurations: Clone project configuration and non-data settings for reuse. | P1 | Conditional V1 | — |
| FR-PRJ-011 | Templates: Provide reusable project templates for recurring analytical workflows. | P2 | Later | FR-PLN-012 |

## Dataset management
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-DAT-001 | CSV upload: Ingest UTF-8/tabular CSV files as immutable original project datasets. | P0 | Core MVP | FR-DAT-004, FR-DAT-005, FR-DAT-009 |
| FR-DAT-002 | Excel upload: Ingest XLSX workbook files safely as immutable original project datasets. | P0 | Core MVP | FR-DAT-003, FR-DAT-004, FR-DAT-005, FR-DAT-009 |
| FR-DAT-003 | Worksheet selection: Allow the user to select a specific worksheet from an XLSX workbook (one active analytical table per run). | P0 | Core MVP | FR-DAT-002 |
| FR-DAT-004 | Format validation: Validate file extensions, MIME/structure, encoding, parsing safety and decompression expansion limits before ingestion. | P0 | Core MVP | NFR-SEC-007, FR-VAL-001 |
| FR-DAT-005 | Upload limits: Enforce configurable file size, row count, column count and memory bounds, rejecting oversized inputs gracefully. | P0 | Core MVP | NFR-PER-002, NFR-SCL-005, ANA-014 |
| FR-DAT-006 | Record preview: Render paginated read-only previews of dataset rows and headers without exposing raw data unnecessarily to the LLM. | P0 | Core MVP | NFR-PRV-001, UI-008 |
| FR-DAT-007 | Type detection: Infer column data types (numeric, categorical, datetime, text, boolean) and flag schema ambiguities. | P0 | Core MVP | FR-VAL-001, FR-PRE-008 |
| FR-DAT-008 | Quality reports: Profile read-only originals and report missingness, duplicates, constant/empty columns and distribution summaries. | P0 | Core MVP | FR-PRE-001, FR-PRE-004, FR-PRE-006 |
| FR-DAT-009 | Immutable originals: Store uploaded raw datasets as immutable versions that can never be overwritten by AI or preprocessing. | P0 | Core MVP | AI-003, HITL-012, FR-DAT-012 |
| FR-DAT-010 | Processed versions: Create versioned working datasets after approved transformations, linked to parent versions and parameters. | P0 | Core MVP | FR-PRE-013, FR-AUD-004, ANA-006 |
| FR-DAT-011 | Compare versions: Compare schema, row counts and summary statistics across dataset versions. | P1 | Conditional V1 | FR-PRE-012 |
| FR-DAT-012 | Restore versions: Restore a previous dataset version by creating a new active state without overwriting or erasing the original dataset or version history. | P1 | Core MVP | FR-DAT-009, FR-PRE-014, FR-WFL-014, HITL-006 |
| FR-DAT-013 | Export processed data: Export approved working dataset versions in structured tabular formats. | P1 | Conditional V1 | — |
| FR-DAT-014 | Potential sensitive information detection: Scan schema/sample values to flag potentially sensitive columns (e.g., PII) for masking/minimization; detection is not infallible and external transmission limits remain enforced regardless. | P0 | Core MVP | NFR-PRV-001, NFR-PRV-006, NFR-PRV-008 |
| FR-DAT-015 | Join and merge: Combine multiple tables via validated join/merge operations. | P1 | Later | — |
| FR-DAT-016 | External databases: Connect directly to external SQL databases, warehouses, ERPs or APIs. | P2 | Later | — |

## AI planning
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-PLN-001 | Interpret objectives: Translate user business objectives and dataset metadata into structured analytical tasks. | P0 | Core MVP | FR-PRJ-002, FR-WFL-002 |
| FR-PLN-002 | Identify missing information: Detect ambiguous goals, missing metric definitions or insufficient metadata and request clarification. | P0 | Core MVP | — |
| FR-PLN-003 | Recommend techniques: Propose only registered, eligible analytical methods supported for the dataset and release scope. | P0 | Core MVP | FR-WFL-004, FR-VAL-002, ANA-009 |
| FR-PLN-004 | Explain method selection: Provide rationale explaining why each recommended method fits the objective and data profile. | P0 | Core MVP | FR-HIT-003, AI-004 |
| FR-PLN-005 | Structured execution plan: Emit a typed, versioned execution plan with steps, methods, parameters and dependencies for Gate G1 review. | P0 | Core MVP | FR-WFL-003, AI-005, FR-HIT-001 |
| FR-PLN-006 | Identify assumptions: Surface explicit statistical, operational and business-definition assumptions prior to execution. | P0 | Core MVP | NFR-ACC-006, ANA-003 |
| FR-PLN-007 | Define outputs: Specify expected computed outputs, charts and report sections in the proposed plan. | P0 | Core MVP | FR-PLN-005 |
| FR-PLN-008 | Human plan modification: Allow reviewers to edit plan steps, methods or parameters at Gate G1 before execution. | P0 | Core MVP | FR-HIT-008, FR-HIT-009 |
| FR-PLN-009 | Plan versions: Persist immutable numbered plan versions so approvals bind to the exact reviewed plan version. | P0 | Core MVP | HITL-003, FR-AUD-002 |
| FR-PLN-010 | Revise from feedback: Regenerate a new plan version incorporating reviewer feedback and require fresh Gate G1 approval. | P0 | Core MVP | FR-HIT-008, FR-HIT-012 |
| FR-PLN-011 | Alternative methods: Present ranked alternative analytical methods when multiple valid approaches exist. | P1 | Conditional V1 | FR-PLN-004 |
| FR-PLN-012 | Reusable templates: Save and reuse validated analytical plan templates across projects. | P2 | Later | FR-PRJ-011 |

## Preprocessing
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-PRE-001 | Detect missing values: Identify per-column and row-level missingness counts and percentages. | P0 | Core MVP | FR-DAT-008 |
| FR-PRE-002 | Recommend treatment: Propose eligible missingness, duplicate, type and outlier treatments with rationale and non-destructive defaults. | P0 | Core MVP | AI-004, FR-HIT-003 |
| FR-PRE-003 | Approved imputation: Execute mean, median or mode imputation only after Gate G2 approval (when material). | P0 | Core MVP | FR-HIT-001, ANA-010 |
| FR-PRE-004 | Detect duplicates: Identify exact or key-based duplicate records without automatic removal. | P0 | Core MVP | FR-DAT-008 |
| FR-PRE-005 | Approved duplicate removal: Remove duplicates only after preview and explicit Gate G2 approval. | P0 | Core MVP | FR-HIT-001, ANA-010 |
| FR-PRE-006 | Detect outliers: Flag candidate outliers using IQR and Z-score rules without equating outliers with data errors. | P0 | Core MVP | — |
| FR-PRE-007 | Preview treatment alternatives: Show side-by-side retention vs treatment alternatives and exact row/distribution impacts prior to Gate G2 approval. | P0 | Core MVP | FR-HIT-005, FR-PRE-012 |
| FR-PRE-008 | Standardize dates and types: Parse and normalize date formats, numeric types and unit representations under approved rules. | P0 | Core MVP | FR-DAT-007 |
| FR-PRE-009 | Standardize categories: Normalize inconsistent categorical labels (whitespace, casing, mapped synonyms) under approved transformations. | P0 | Core MVP | — |
| FR-PRE-010 | Encode categories: Apply basic categorical encoding when required for approved downstream analytical methods. | P0 | Core MVP | — |
| FR-PRE-011 | Scale features: Apply feature scaling using training-only parameters when predictive modeling methods are introduced. | P0 | Conditional V1 | FR-VAL-005, ANA-005 |
| FR-PRE-012 | Impact reports: Compute exact combined row, null, schema and summary-metric impacts of proposed preprocessing prior to Gate G2 commit. | P0 | Core MVP | FR-HIT-005, FR-PRE-007 |
| FR-PRE-013 | Record parameters: Persist exact transformation specifications, parameters and ordering on the resulting dataset version. | P0 | Core MVP | FR-DAT-010, FR-AUD-004 |
| FR-PRE-014 | Restore prior versions: Reverse preprocessing decisions safely through the dataset restoration mechanism without erasing original data or history. | P1 | Core MVP | FR-DAT-012, FR-WFL-014, HITL-006 |
| FR-PRE-015 | Advanced derived features: Generate complex domain-specific or automated multi-column engineered features. | P2 | Later | — |

## Analytics
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-ANA-001 | Descriptive statistics: Compute count, mean, median, mode, range, population/sample variance and SD, quartiles, percentiles, skewness, kurtosis and CV (when meaningful). | P0 | Core MVP | ANA-001, ANA-013 |
| FR-ANA-002 | EDA: Execute structured exploratory data analysis including distributions, group summaries and anomaly summaries. | P0 | Core MVP | FR-ANA-001 |
| FR-ANA-003 | Correlation: Compute Pearson and Spearman correlation matrices with sample sizes and undefined-value flags. | P0 | Core MVP | ANA-008, FR-BI-006 |
| FR-ANA-004 | Hypothesis tests: Execute t-tests (one-sample, independent/Welch, paired), one-way ANOVA, chi-square/Fisher, Mann–Whitney, Wilcoxon and Kruskal–Wallis with assumption checks. | P1 | Conditional V1 | FR-VAL-003 |
| FR-ANA-005 | Linear regression: Fit ordinary linear regression with diagnostics, coefficients and assumption validation. | P1 | Conditional V1 | FR-ANA-012, FR-VAL-003, FR-VAL-005 |
| FR-ANA-006 | Logistic regression: Fit binary/multiclass logistic regression with leakage-safe splits and baseline comparison. | P1 | Conditional V1 | FR-ANA-012, FR-VAL-005, FR-VAL-006 |
| FR-ANA-007 | Classification: Execute tree/random-forest classification workflows when optional V1 ML expansion is enabled. | P1 | Conditional V1 | FR-ANA-012, FR-VAL-005, FR-VAL-006 |
| FR-ANA-008 | Clustering: Execute K-means clustering with feature scaling and validation diagnostics when optional V1 expansion is enabled. | P1 | Conditional V1 | FR-PRE-011, FR-ANA-012 |
| FR-ANA-009 | Forecasting: Execute naive/moving-average chronological time-series forecasts when optional V1 expansion is enabled. | P1 | Conditional V1 | FR-ANA-012, FR-VAL-005 |
| FR-ANA-010 | Financial ratios: Execute structured horizontal/trend/common-size and financial statement ratio workflows. | P1 | Conditional V1 | FR-ANA-011 |
| FR-ANA-011 | Business KPIs: Compute core business KPIs (aggregations, grouped comparisons, growth rates, trend calculations and basic profit margin calculations); specialized industry-specific KPI libraries remain deferred. | P0 | Core MVP | FR-VIZ-004, FR-BI-001 |
| FR-ANA-012 | Model metrics: Compute leakage-safe train/validation/test evaluation metrics (mandatory when predictive modeling capabilities are introduced; not a descriptive Core MVP prerequisite). | P0 | Conditional V1 | FR-ANA-005..009, FR-VAL-005, FR-VAL-006 |
| FR-ANA-013 | Validate parameters: Validate typed method parameters and eligibility rules deterministically on the backend prior to execution. | P0 | Core MVP | FR-VAL-002, AI-005 |
| FR-ANA-014 | Structured numerical results: Emit typed, immutable computed result records with unique result IDs and undefined-value markers. | P0 | Core MVP | ANA-001, ANA-013, FR-BI-002 |
| FR-ANA-015 | Record execution configuration: Persist dataset version ID, parameters, seeds (when applicable) and environment metadata per run. | P0 | Core MVP | FR-AUD-004, NFR-ACC-007, NFR-ACC-008 |
| FR-ANA-016 | Version analytical tools: Assign and record explicit version identifiers on all registered analytical tools. | P0 | Core MVP | FR-AUD-005, NFR-ACC-007 |
| FR-ANA-017 | Reproducible code export: Export standalone reproducible Python/SQL scripts corresponding to executed workflow steps. | P1 | Conditional V1 | FR-PAS-006 |

## Workflow
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-WFL-001 | Initialize workflows: Create backend-owned durable workflow instances with unique run IDs and initial draft/queued state. | P0 | Core MVP | NFR-REL-001 |
| FR-WFL-002 | Decompose objectives: Map approved plans into ordered, typed execution steps. | P0 | Core MVP | FR-PLN-001, FR-PLN-005 |
| FR-WFL-003 | Dependencies: Track step, dataset-version and approval dependencies across workflow stages. | P0 | Core MVP | FR-WFL-014 |
| FR-WFL-004 | Registered tools: Restrict execution strictly to registered, versioned backend tools (no arbitrary LLM-generated code execution in MVP). | P0 | Core MVP | NFR-SEC-013, AI-005, FR-ANA-016 |
| FR-WFL-005 | Persist state: Persist workflow checkpoints, states and artifact references in transactional backend storage. | P0 | Core MVP | NFR-SCL-004, NFR-REL-001, HITL-009 |
| FR-WFL-006 | Resume interrupted workflows: Recover safely from restarts or transient failures using persisted checkpoints without duplicating side effects. | P0 | Core MVP | FR-WFL-010, HITL-009, NFR-REL-001 |
| FR-WFL-007 | Pause at approval gates: Halt execution deterministically at Gates G1, G2 (when material), G3 and G4 until authorized human decision. | P0 | Core MVP | HITL-001, HITL-004, HITL-010 |
| FR-WFL-008 | Bounded retries: Enforce maximum retry counts (initially 2 recoverable retries) for transient failures within authorized scope. | P0 | Core MVP | FR-AUD-007, NFR-CST-001 |
| FR-WFL-009 | Cancel: Safely cancel active or paused workflows, blocking new task scheduling while preserving completed artifacts and audit records. | P0 | Core MVP | NFR-REL-001 |
| FR-WFL-010 | Prevent duplicate effects: Enforce idempotency keys and concurrency guards so retries, restarts or duplicate clicks never duplicate mutations. | P0 | Core MVP | HITL-005, HITL-013, NFR-REL-001 |
| FR-WFL-011 | Record events: Emit chronological structured workflow lifecycle and state-transition events. | P0 | Core MVP | FR-AUD-001, NFR-OBS-001 |
| FR-WFL-012 | Track AI consumption: Record LLM provider/model, call counts, token usage and estimated cost per step and workflow. | P0 | Core MVP | NFR-OBS-002, FR-AUD-006 |
| FR-WFL-013 | Enforce budgets: Enforce call, token, time and retry budgets; exceeding a budget triggers a safe workflow pause requiring authorized resumption. | P0 | Core MVP | AI-008, NFR-CST-001 |
| FR-WFL-014 | Reexecute affected downstream work: Invalidate affected downstream results and approvals upon upstream change or dataset restoration and conservatively re-execute dependent downstream stages (advanced node-level optimization is deferred). | P1 | Core MVP | FR-DAT-012, FR-PRE-014, FR-HIT-012, HITL-006 |
| FR-WFL-015 | Parallel tasks: Execute independent analytical tasks concurrently across multiple workers. | P2 | Later | NFR-SCL-006 |
| FR-WFL-016 | Multiple providers: Route across multiple LLM providers or specialized models dynamically. | P2 | Later | — |

## Human review
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-HIT-001 | Generate approval requests: Create structured backend approval requests at Gates G1, G2 (if material), G3 and G4 bound to exact proposal/artifact versions. | P0 | Core MVP | FR-WFL-007, HITL-001, HITL-003 |
| FR-HIT-002 | Pending requests: Display pending and historical approval requests in the Review Center. | P0 | Core MVP | UI-007 |
| FR-HIT-003 | Method explanations: Present human-readable rationale, assumptions and alternatives alongside every approval request. | P0 | Core MVP | FR-PLN-004, AI-004 |
| FR-HIT-004 | Evidence: Attach supporting profiling summaries, validation outcomes and computed result references to review requests. | P0 | Core MVP | FR-VAL-007, FR-BI-002 |
| FR-HIT-005 | Impact previews: Display exact transformation impacts and affected downstream scope before Gate G2 or restoration approval. | P0 | Core MVP | FR-PRE-007, FR-PRE-012 |
| FR-HIT-006 | Approve: Record authorized reviewer approval for the exact proposal/result/report version and allow authorized continuation. | P0 | Core MVP | HITL-002, HITL-003, FR-HIT-011 |
| FR-HIT-007 | Reject: Record reviewer rejection, keep the gated operation blocked and record rationale. | P0 | Core MVP | HITL-004 |
| FR-HIT-008 | Revise: Support requesting revisions on plans, transformations or deliverables without executing unapproved changes. | P0 | Core MVP | FR-PLN-010 |
| FR-HIT-009 | Modify parameters: Allow reviewers to adjust parameters, generating a new validated proposal version requiring explicit approval. | P0 | Core MVP | FR-PLN-008, HITL-003 |
| FR-HIT-010 | Comments: Capture structured reviewer comments and rationale attached to approval decisions. | P0 | Core MVP | FR-AUD-003 |
| FR-HIT-011 | Resume authorized workflows: Re-verify reviewer authorization and proposal version identity on the backend before resuming workflow execution. | P0 | Core MVP | FR-WFL-006, HITL-001, HITL-002 |
| FR-HIT-012 | Invalidate outdated approvals: Automatically mark prior approvals superseded/invalid when upstream datasets, plans or parameters change. | P0 | Core MVP | FR-WFL-014, HITL-006 |
| FR-HIT-013 | Approval history: Maintain immutable chronological history of all approval requests, versions and reviewer decisions. | P0 | Core MVP | FR-AUD-003, HITL-007 |
| FR-HIT-014 | Filter requests: Filter pending and historical review items by gate, project or status. | P1 | Conditional V1 | FR-HIT-002 |
| FR-HIT-015 | Independent reviewers: Assign separate reviewer users enforcing separation of duties. | P2 | Later | FR-USR-005, FR-USR-009 |
| FR-HIT-016 | Organization policies: Configure organization-wide approval escalation chains and governance policies. | P2 | Later | FR-USR-009, FR-HIT-015 |

## Validation
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-VAL-001 | Schema: Validate dataset schema, column types, empty/constant columns and structural integrity before execution. | P0 | Core MVP | FR-DAT-004, FR-DAT-007 |
| FR-VAL-002 | Method eligibility: Verify that data types, sample sizes, non-null counts and release scope satisfy registered method prerequisites. | P0 | Core MVP | FR-ANA-013, ANA-002 |
| FR-VAL-003 | Statistical assumptions: Check method-specific statistical assumptions (e.g., zero denominators, constant variance, inference/regression assumptions when enabled) and emit warnings. | P0 | Core MVP | ANA-003, NFR-ACC-006 |
| FR-VAL-004 | Invalid outputs: Detect NaN, Inf, divide-by-zero, numerical instability or schema-violating outputs. | P0 | Core MVP | NFR-ACC-004, NFR-ACC-009, ANA-013 |
| FR-VAL-005 | Potential leakage: Detect train/test data leakage or future-time leakage (mandatory when predictive modeling capabilities are introduced; not a descriptive Core MVP prerequisite). | P0 | Conditional V1 | FR-PRE-011, FR-ANA-012, ANA-005 |
| FR-VAL-006 | Baseline comparison: Validate predictive models against simple baselines (mandatory when predictive modeling capabilities are introduced; not a descriptive Core MVP prerequisite). | P0 | Conditional V1 | FR-ANA-005..009, FR-ANA-012 |
| FR-VAL-007 | Method-specific reports: Generate structured validation reports per executed method detailing checks passed, warnings and failures. | P0 | Core MVP | FR-RPT-005, NFR-ACC-005 |
| FR-VAL-008 | Flag unreliable results: Attach visible non-dismissible warnings to results with assumption violations, small samples or edge-case caveats. | P0 | Core MVP | ANA-004, NFR-UX-009, UI-011 |
| FR-VAL-009 | Block critical failures: Block verification, publication and Gate G4 approval when critical validation checks fail (cannot be waived by approval). | P0 | Core MVP | NFR-ACC-010, HITL-011, HITL-014 |
| FR-VAL-010 | Verify insight references: Verify every material numerical claim in AI insights and reports resolves to a valid computed result ID and matching value. | P0 | Core MVP | NFR-ACC-003, AI-001, AI-009, FR-BI-002 |
| FR-VAL-011 | Reproducibility checks: Re-run or verify deterministic outputs against recorded inputs, parameters, versions and seeds within method tolerances. | P1 | Conditional V1 | NFR-ACC-001, FR-PAS-006, ANA-011 |
| FR-VAL-012 | Sensitivity analysis: Evaluate robustness of conclusions across parameter or outlier perturbations. | P2 | Later | — |
| FR-VAL-013 | Corrective recommendations: Propose actionable corrective steps when validation checks warn or fail. | P1 | Conditional V1 | FR-VAL-007 |

## Business intelligence
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-BI-001 | Generate findings: Synthesize computed statistical and KPI results into structured analytical findings. | P0 | Core MVP | FR-ANA-011, FR-ANA-014 |
| FR-BI-002 | Evidence links: Link every material numerical finding and insight strictly to computed result IDs and dataset versions. | P0 | Core MVP | FR-VAL-010, AI-009, NFR-ACC-003 |
| FR-BI-003 | Business implications: Translate statistical/KPI findings into domain-relevant business implications grounded in computed evidence. | P0 | Core MVP | FR-BI-001, FR-BI-002 |
| FR-BI-004 | Recommendations: Formulate actionable business recommendations supported by computed evidence and project objectives. | P0 | Core MVP | FR-BI-002 |
| FR-BI-005 | Limitations: Explicitly document data quality caveats, sample limitations, missingness and failed/warning checks. | P0 | Core MVP | AI-006, AI-007, FR-RPT-006 |
| FR-BI-006 | Association versus causation: Explicitly distinguish correlation/association from causal claims in all generated narratives. | P0 | Core MVP | FR-ANA-003, ANA-008 |
| FR-BI-007 | Additional information needs: Identify supplementary data or context needed to resolve remaining analytical uncertainty. | P1 | Conditional V1 | FR-BI-005 |
| FR-BI-008 | Prioritize recommendations: Rank business recommendations by supported relevance or feasibility. | P1 | Conditional V1 | FR-BI-004 |
| FR-BI-009 | Domain insights: Tailor analytical framing using domain-specific templates (sales, finance, survey, churn, inventory). | P1 | Conditional V1 | — |
| FR-BI-010 | Quantify supported impact: Estimate bounded financial/operational impact ranges where assumptions are explicitly validated. | P2 | Later | FR-BI-004 |

## Visualization
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-VIZ-001 | Select charts: Select appropriate chart types for computed distributions, comparisons, correlations and trends. | P0 | Core MVP | — |
| FR-VIZ-002 | Computed chart data: Populate charts exclusively from backend-computed result records (never LLM-invented series). | P0 | Core MVP | FR-ANA-014, AI-001, ANA-001 |
| FR-VIZ-003 | Interactive charts: Render interactive web charts (e.g., Plotly) with tooltips and responsive layout. | P0 | Core MVP | UI-010 |
| FR-VIZ-004 | KPI cards: Render core summary KPI cards with values, comparisons/trends and explicit units. | P0 | Core MVP | FR-ANA-011, FR-VIZ-005 |
| FR-VIZ-005 | Labels and units: Display clear axis labels, titles, legends, sample sizes and measurement units on all charts/cards. | P0 | Core MVP | UI-016, NFR-UX-007 |
| FR-VIZ-006 | Interpret charts: Provide evidence-linked narrative captions explaining key chart patterns and caveats. | P0 | Core MVP | FR-BI-002 |
| FR-VIZ-007 | Modify chart configuration: Allow user adjustment of chart groupings, axes or display options on computed series. | P1 | Conditional V1 | — |
| FR-VIZ-008 | Dashboard filtering: Filter interactive dashboard views by category or date slice. | P1 | Conditional V1 | — |
| FR-VIZ-009 | Chart exports: Export individual charts as image or structured data files. | P1 | Conditional V1 | — |
| FR-VIZ-010 | Custom layouts: Customize multi-chart dashboard grid arrangements. | P2 | Later | — |
| FR-VIZ-011 | Domain dashboards: Provide pre-configured dashboard views tailored to specific business domains. | P1 | Conditional V1 | FR-BI-009 |

## Reporting
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-RPT-001 | Executive summary: Generate a concise executive summary anchored in verified findings and KPI evidence. | P0 | Core MVP | FR-BI-001, FR-BI-002 |
| FR-RPT-002 | Detailed report: Compile structured analytical sections covering objectives, data profile, findings and recommendations. | P0 | Core MVP | FR-RPT-001 |
| FR-RPT-003 | Methodology: Document dataset versions, preprocessing steps, analytical methods, parameters and tool versions. | P0 | Core MVP | FR-PAS-003, UI-009 |
| FR-RPT-004 | Charts and evidence: Embed computed charts and result-ID evidence references within reports. | P0 | Core MVP | FR-VIZ-002, FR-BI-002 |
| FR-RPT-005 | Validation: Include method validation summaries and warning disclosures inside every report. | P0 | Core MVP | FR-VAL-007, FR-PAS-004 |
| FR-RPT-006 | Limitations: Include explicit analytical limitations, data caveats and scope boundaries in every report. | P0 | Core MVP | FR-BI-005 |
| FR-RPT-007 | Review and edit: Allow authorized reviewer inspection and editing prior to Gate G4 final approval. | P0 | Core MVP | FR-HIT-001, FR-RPT-013 |
| FR-RPT-008 | PDF export: Export formatted analytical reports to PDF (planned post-Core export; advanced passport PDF formatting deferred). | P1 | Conditional V1 | — |
| FR-RPT-009 | Excel export: Export structured tables and summary sheets to XLSX workbooks. | P1 | Conditional V1 | — |
| FR-RPT-010 | Structured export: Export machine-readable structured analytical results and report bundles (e.g., JSON). | P0 | Core MVP | FR-PAS-008 |
| FR-RPT-011 | DOCX export: Export editable Word documents. | P2 | Later | — |
| FR-RPT-012 | PPTX export: Export presentation slide decks. | P2 | Later | — |
| FR-RPT-013 | Report versions: Maintain immutable numbered report versions bound to Gate G4 approvals. | P0 | Core MVP | FR-RPT-014, HITL-003 |
| FR-RPT-014 | Draft versus approved: Clearly label draft, superseded and Gate G4-approved deliverables; prohibit publishing unapproved outputs. | P0 | Core MVP | UI-015, HITL-014 |

## Audit
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-AUD-001 | Operations: Record actors, timestamps and lifecycle events for all workflow, dataset and deliverable operations. | P0 | Core MVP | FR-WFL-011, NFR-OBS-001 |
| FR-AUD-002 | AI proposals: Persist complete versioned AI proposals, prompts/metadata (redacted of secrets) and rationales. | P0 | Core MVP | FR-PLN-009, AI-012 |
| FR-AUD-003 | Human decisions: Persist all Gate G1–G4 human approval, rejection, revision and parameter-change records. | P0 | Core MVP | FR-HIT-013, HITL-007 |
| FR-AUD-004 | Dataset versions: Record immutable original and processed dataset version lineage and transformation parameters. | P0 | Core MVP | FR-DAT-009, FR-DAT-010, FR-PAS-002 |
| FR-AUD-005 | Tool versions: Record exact registered analytical tool identifiers and versions per executed step. | P0 | Core MVP | FR-ANA-016, NFR-ACC-007 |
| FR-AUD-006 | Model/provider IDs: Record cloud LLM provider, model identifier and usage metrics per AI invocation. | P0 | Core MVP | FR-WFL-012, FR-PAS-003 |
| FR-AUD-007 | Errors/retries: Record validation errors, runtime failures, retry attempts and cancellation events without exposing secrets. | P0 | Core MVP | FR-WFL-008, NFR-PRV-004 |
| FR-AUD-008 | Artifact references: Record storage identifiers and integrity metadata for generated charts, reports and passports. | P0 | Core MVP | FR-PAS-007, FR-PAS-009 |
| FR-AUD-009 | Prevent unauthorized modification: Protect audit logs as append-only backend records inaccessible to AI mutation or arbitrary deletion. | P0 | Core MVP | NFR-SEC-002 |
| FR-AUD-010 | Chronological history: Provide searchable chronological project audit timeline views. | P1 | Conditional V1 | FR-AUD-001 |
| FR-AUD-011 | Audit export: Export project audit trails in structured machine-readable formats. | P1 | Conditional V1 | — |
| FR-AUD-012 | Compare executions: Diff parameters, versions and results across two workflow runs. | P1 | Conditional V1 | FR-DAT-011 |

## Passport
| ID | Requirement | Priority | Release Scope | Cross-references |
|---|---|---|---|---|
| FR-PAS-001 | Unique ID: Assign a globally unique identifier to each generated basic Analysis Passport (record of checks, not formal certification). | P1 | Core MVP | FR-AUD-008 |
| FR-PAS-002 | Dataset versions: Record immutable original and working dataset version identifiers used in the analysis. | P1 | Core MVP | FR-AUD-004, FR-DAT-009, FR-DAT-010 |
| FR-PAS-003 | Methodology: Record executed analytical methods, parameters, registered tool versions and LLM provider/model identifiers from stored records. | P1 | Core MVP | FR-RPT-003, FR-AUD-005, FR-AUD-006 |
| FR-PAS-004 | Validation: Record all method-specific validation outcomes, warnings and critical-check statuses from persistent records. | P1 | Core MVP | FR-VAL-007, FR-RPT-005 |
| FR-PAS-005 | Approvals: Record Gate G1–G4 human reviewer decisions, timestamps and reviewed version identifiers. | P1 | Core MVP | FR-HIT-013, FR-AUD-003 |
| FR-PAS-006 | Reproducibility: Record execution configuration, environment/tool versions and random seeds (when applicable) needed to reproduce results. | P1 | Core MVP | FR-ANA-015, NFR-ACC-007, NFR-ACC-008 |
| FR-PAS-007 | Deliverable references: Reference the exact Gate G4-approved report and artifact version identifiers covered by the passport. | P1 | Core MVP | FR-AUD-008, FR-RPT-013 |
| FR-PAS-008 | Export: Export the basic Analysis Passport in structured JSON format (advanced PDF formatting, digital signatures and formal certification are deferred). | P1 | Core MVP | FR-RPT-010 |
| FR-PAS-009 | Artifact hashes: Compute and record cryptographic integrity hashes for passport-referenced input datasets and final deliverable artifacts. | P1 | Core MVP | FR-AUD-008 |
| FR-PAS-010 | Superseded/revoked status: Track and prominently display whether a passport is current, superseded by downstream changes/restoration, or revoked. | P1 | Core MVP | FR-HIT-012, FR-RPT-014 |

Functional count: **183** across 14 modules.

## Non-functional register
All applicable Core MVP controls are mandatory for hosted V1.0 release unless explicitly marked `Conditional V1` or `Later`. Quantitative targets are defined in [acceptance criteria](ACCEPTANCE_CRITERIA.md).

### NFR-SEC
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-SEC-001 | Authentication: Require real user authentication for hosted access; never use local development identities in public production. | Core MVP | FR-USR-001, FR-USR-002, FR-USR-003 |
| NFR-SEC-002 | Backend authorization: Enforce all ownership, permission and gate checks authoritatively in the backend API/workers. | Core MVP | FR-USR-005, DEV-003 |
| NFR-SEC-003 | Tenant isolation: Enforce strict tenant/workspace isolation across database queries, jobs and artifact storage URLs. | Core MVP | FR-USR-005 |
| NFR-SEC-004 | HTTPS: Enforce TLS/HTTPS for all hosted external and API communications. | Core MVP | — |
| NFR-SEC-005 | Encryption at rest: Encrypt hosted database, object storage and backup artifacts at rest. | Core MVP | NFR-DR-001 |
| NFR-SEC-006 | Secret management: Store all API keys and secrets outside Git using environment/secret-manager controls. | Core MVP | DEV-005 |
| NFR-SEC-007 | File/input validation: Validate uploaded file types, sizes, decompression bounds and typed API inputs strictly. | Core MVP | FR-DAT-004, FR-DAT-005 |
| NFR-SEC-008 | SQL injection prevention: Use parameterized queries and validated identifiers; disallow raw unvalidated SQL interpolation. | Core MVP | NFR-SEC-013 |
| NFR-SEC-009 | XSS prevention: Sanitize and safely encode rendered user/dataset content in the frontend. | Core MVP | AI-011 |
| NFR-SEC-010 | Prompt injection mitigation: Treat dataset cell values and user text as untrusted data; never let data text trigger tools or override policy. | Core MVP | AI-011, ANA-015 |
| NFR-SEC-011 | Rate limits: Apply API and AI-endpoint rate limits to prevent abuse and runaway costs. | Core MVP | NFR-CST-001 |
| NFR-SEC-012 | Dependency scanning: Scan Python and Node dependencies for known vulnerabilities prior to release. | Core MVP | NFR-MNT-007 |
| NFR-SEC-013 | Restricted tools: Permit execution only via explicitly registered, parameterized backend tools (no arbitrary code execution in MVP). | Core MVP | FR-WFL-004, AI-005 |
| NFR-SEC-014 | Session expiration/revocation: Enforce bounded session lifetimes and immediate server-side revocation on logout/compromise. | Core MVP | FR-USR-006 |
| NFR-SEC-015 | Security logs: Log authentication attempts, authorization failures, gate bypass attempts and security events without secrets. | Core MVP | FR-AUD-001, NFR-OBS-001 |
| NFR-SEC-016 | MFA (enhancement): Support optional multi-factor authentication for hosted user accounts. | Conditional V1 | FR-USR-008 |
| NFR-SEC-017 | Independent security assessment before public launch: Complete independent security review/assessment prior to public launch. | Core MVP | — |

### NFR-PRV
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-PRV-001 | Minimize transfers: Transmit only minimal required metadata and aggregated summaries to external LLM providers (raw rows not sent by default). | Core MVP | FR-DAT-006, FR-DAT-014 |
| NFR-PRV-002 | Authorized deletion: Execute authorized deletion of projects, datasets and derived artifacts across primary and storage layers. | Core MVP | FR-PRJ-009, NFR-PRV-003 |
| NFR-PRV-003 | Retention policy: Define and enforce data and backup retention/deletion schedules prior to hosted pilot/launch. | Core MVP | FR-PRJ-009, NFR-PRV-002 |
| NFR-PRV-004 | Redacted logs: Redact secrets, tokens and sensitive dataset payloads from application, error and audit logs. | Core MVP | FR-AUD-007, NFR-OBS-002 |
| NFR-PRV-005 | No unauthorized training use: Ensure customer datasets and prompts are not used for model training or cross-customer sharing without explicit authorization. | Core MVP | NFR-PRV-007, NFR-PRV-010 |
| NFR-PRV-006 | Transfer audit: Log external LLM payload metadata/transfer events to verify transmission-policy compliance. | Core MVP | FR-DAT-014, FR-WFL-012 |
| NFR-PRV-007 | Processing disclosures: Provide clear disclosures detailing third-party LLM processing and data handling prior to external transmission. | Core MVP | NFR-PRV-005, NFR-PRV-010 |
| NFR-PRV-008 | Masking/redaction: Mask or redact flagged sensitive fields in metadata/payloads; external transmission restrictions remain enforced even when detection misses sensitive values. | Core MVP | FR-DAT-014, NFR-PRV-001 |
| NFR-PRV-009 | Access boundaries: Restrict internal/support and service-to-service access strictly to authorized tenant boundaries. | Core MVP | NFR-SEC-003 |
| NFR-PRV-010 | Third-party processing documentation: Maintain documented data-processing agreements/terms and legal review prior to commercial/regulated use. | Core MVP | NFR-PRV-005, NFR-PRV-007 |

### NFR-SCL
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-SCL-001 | Separate API and execution: Decouple HTTP request handling from long-running analytical and AI execution workers. | Core MVP | NFR-PER-002 |
| NFR-SCL-002 | SQLite to PostgreSQL migration: Use SQLAlchemy/Alembic migration-friendly models supporting SQLite in local dev and PostgreSQL in hosted production. | Core MVP | NFR-MNT-010 |
| NFR-SCL-003 | Storage abstraction: Abstract dataset/artifact file storage between local filesystem (dev) and object storage (production). | Core MVP | — |
| NFR-SCL-004 | Persistent state: Store all workflow, dataset, approval and artifact state in durable backend storage rather than process memory. | Core MVP | FR-WFL-005 |
| NFR-SCL-005 | Configurable limits: Externalize upload size, row/column caps, worker memory, timeouts and budget thresholds via configuration. | Core MVP | FR-DAT-005, NFR-MNT-005 |
| NFR-SCL-006 | Independent worker scaling: Scale analytical worker processes independently of API servers in multi-user hosted deployments. | Conditional V1 | FR-WFL-015 |
| NFR-SCL-007 | Concurrent projects: Support multiple concurrent active projects/jobs across hosted tenants without resource starvation. | Conditional V1 | NFR-SCL-008 |
| NFR-SCL-008 | Workload fairness: Enforce per-tenant queueing and execution fairness across concurrent hosted jobs. | Conditional V1 | NFR-SCL-007 |

### NFR-ACC
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-ACC-001 | Independently tested functions: Verify every deterministic analytical function with isolated unit and reference numerical tests. | Core MVP | DEV-002, NFR-TST-001 |
| NFR-ACC-002 | Reference datasets: Validate analytical calculations against curated benchmark fixtures with explicit conventions and tolerances. | Core MVP | ANA-011, ANA-012 |
| NFR-ACC-003 | Block unsupported verified claims: Prevent reports/insights from presenting claims lacking valid computed result IDs as verified. | Core MVP | FR-VAL-010, FR-BI-002, AI-009 |
| NFR-ACC-004 | Identify undefined results: Explicitly flag undefined statistics (e.g., zero variance, zero denominators, empty groups) rather than coercing to zero. | Core MVP | FR-VAL-004, ANA-013 |
| NFR-ACC-005 | Preserve failed checks: Persist and display all failed validation checks and warnings even across revisions or retries. | Core MVP | AI-007, FR-VAL-007 |
| NFR-ACC-006 | Record assumptions: Persist method assumptions and eligibility checks alongside computed outputs and reports. | Core MVP | FR-PLN-006, FR-VAL-003 |
| NFR-ACC-007 | Version inputs/tools: Link every computed result to exact dataset version IDs and registered analytical tool versions. | Core MVP | FR-ANA-015, FR-ANA-016, FR-AUD-005 |
| NFR-ACC-008 | Record seeds: Record random seeds deterministically for any stochastic/sampled/ML method when enabled. | Core MVP | ANA-007, FR-ANA-015, FR-PAS-006 |
| NFR-ACC-009 | Numerical instability detection: Detect overflow, NaN/Inf, singular matrices or convergence failures and mark results unreliable/failed. | Core MVP | FR-VAL-004 |
| NFR-ACC-010 | Block critical validation bypass: Prohibit human approval or AI overrides from bypassing critical validation failures. | Core MVP | FR-VAL-009, HITL-011 |

### NFR-MNT
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-MNT-001 | Modular architecture: Organize backend as a clean modular monolith with explicit domain boundaries. | Core MVP | — |
| NFR-MNT-002 | Separate reasoning and computation: Separate LLM orchestration/narrative generation strictly from deterministic Python/SQL calculation engines. | Core MVP | AI-005, ANA-001 |
| NFR-MNT-003 | Naming conventions: Enforce consistent Python (Ruff) and TypeScript/React naming and linting conventions. | Core MVP | — |
| NFR-MNT-004 | Typed schemas: Use strict typed contracts (e.g., Pydantic/TypeScript interfaces) across API, tools and UI boundaries. | Core MVP | NFR-MNT-006 |
| NFR-MNT-005 | Central configuration: Manage environment settings, limits and feature flags through typed central configuration. | Core MVP | NFR-SCL-005 |
| NFR-MNT-006 | API contracts: Maintain documented OpenAPI/typed request and response schemas for all backend endpoints. | Core MVP | NFR-MNT-004 |
| NFR-MNT-007 | Locked dependencies: Pin and commit reproducible Python (`uv`) and Node (`npm`) dependency lockfiles during Phase 2+. | Core MVP | DEV-004, NFR-SEC-012 |
| NFR-MNT-008 | Regression tests: Maintain automated regression tests preventing reintroduction of fixed defects or numerical drift. | Core MVP | DEV-006 |
| NFR-MNT-009 | Architecture decisions: Document significant architectural decisions in `docs/decisions/`. | Core MVP | — |
| NFR-MNT-010 | Controlled migrations: Apply all database schema changes through versioned Alembic migrations. | Core MVP | NFR-SCL-002 |

### NFR-UX
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-UX-001 | Consistent UI: Use consistent reusable components, layout and design tokens across Overview, Projects, Review Center, Reports and Settings. | Core MVP | UI-001, UI-004 |
| NFR-UX-002 | Responsive desktop/tablet: Support desktop-first three-panel layout with clean tablet responsiveness. | Core MVP | UI-002 |
| NFR-UX-003 | Loading indicators: Display accurate loading, queued and running states without fabricating progress estimates. | Core MVP | UI-013 |
| NFR-UX-004 | Clear errors: Present actionable, non-technical error messages with expandable technical details when appropriate. | Core MVP | UI-013 |
| NFR-UX-005 | Keyboard controls: Ensure full keyboard navigation across primary workflows, modals and approval controls toward WCAG 2.2 AA. | Core MVP | UI-014 |
| NFR-UX-006 | Contrast: Meet WCAG 2.2 AA contrast ratios and never rely on color alone to convey status or warnings. | Core MVP | UI-003 |
| NFR-UX-007 | Labels: Provide explicit labels, units and form/chart descriptions for screen readers and clarity. | Core MVP | FR-VIZ-005 |
| NFR-UX-008 | Consequential action confirmation: Require explicit confirmation before destructive or irreversible actions (e.g., project deletion, gate decisions). | Core MVP | UI-017, FR-PRJ-009 |
| NFR-UX-009 | Visible warnings: Display analytical warnings, caveats and critical failures prominently without hiding them behind collapses. | Core MVP | UI-011, FR-VAL-008 |
| NFR-UX-010 | Chart alternatives: Provide accessible tabular/textual alternatives for every data visualization. | Core MVP | UI-020 |

### Additional quality requirements (consolidated IDs)
| ID | Requirement | Release Scope | Cross-references |
|---|---|---|---|
| NFR-PER-001 | Benchmark UI/API/profile/report latency under specified workload (API p95 ≤500 ms, dashboard ≤3 s, profiling 10k×20 ≤5 s / 100k×20 ≤30 s, preview/chart ≤2 s, small report ≤30 s). | Core MVP | NFR-PER-002 |
| NFR-PER-002 | Asynchronous long-running jobs; bounded memory/time/file limits (25 MB, 100k rows × 100 cols max cap handled within limits or rejected gracefully, 1 GiB worker, 120s/300s). | Core MVP | FR-DAT-005, NFR-SCL-001 |
| NFR-REL-001 | Durable state, idempotency, recovery, safe cancellation across restarts and crashes. | Core MVP | FR-WFL-005, FR-WFL-006, FR-WFL-009, FR-WFL-010 |
| NFR-REL-002 | Hosted availability objective (99.5%) and measured error rates with defined observation window. | Core MVP | — |
| NFR-OBS-001 | Structured logs, request/task IDs, latency, errors and resource monitoring. | Core MVP | FR-WFL-011, FR-AUD-001 |
| NFR-OBS-002 | AI token/cost and approval-wait monitoring; redact secrets from all logs. | Core MVP | FR-WFL-012, NFR-PRV-004 |
| NFR-DR-001 | Tested backup/restore of metadata, datasets, artifacts and state meeting initial RPO 24h / RTO 4h objectives. | Core MVP | NFR-SEC-005 |
| NFR-CST-001 | Enforce call/token/time budgets and bounded retries; trigger safe pause on budget exhaustion. | Core MVP | FR-WFL-008, FR-WFL-013, AI-008 |
| NFR-TST-001 | Unit, integration, E2E, numerical, security and recovery tests executed with recorded results. | Core MVP | DEV-002, NFR-ACC-001 |
| NFR-TST-002 | Backend coverage target (≥80%) and zero unresolved critical release defects. | Core MVP | DEV-007 |

## AI cross-cutting rules
| ID | Rule | Release Scope | Cross-references |
|---|---|---|---|
| AI-001 | No fabricated numbers: LLM must never invent metrics, statistics or chart values; all numbers derive from computed tools. | Core MVP | FR-VAL-010, FR-VIZ-002, ANA-001 |
| AI-002 | No approval bypass: AI cannot skip or auto-satisfy Gates G1–G4. | Core MVP | HITL-004, HITL-008, HITL-011 |
| AI-003 | No overwrite of originals: AI operations must never mutate or delete uploaded original datasets. | Core MVP | FR-DAT-009, HITL-012 |
| AI-004 | Justify material decisions: AI must attach explicit rationale and assumptions to proposed plans and transformations. | Core MVP | FR-PLN-004, FR-PRE-002, FR-HIT-003 |
| AI-005 | Structured tools: AI invokes only typed, registered backend tools validated by schema and policy. | Core MVP | FR-WFL-004, NFR-SEC-013, NFR-MNT-002 |
| AI-006 | Disclose uncertainty: AI narratives must explicitly communicate analytical caveats, sample limits and uncertainty. | Core MVP | FR-BI-005 |
| AI-007 | Preserve failed checks: AI must never suppress, omit or minimize failed validation checks or warnings. | Core MVP | NFR-ACC-005, FR-BI-005 |
| AI-008 | Respect budgets: AI execution tracks token/call/retry limits and triggers safe workflow pause when budgets are exceeded. | Core MVP | FR-WFL-013, NFR-CST-001 |
| AI-009 | Evidence-linked insights: Every material AI insight must reference persistent computed result IDs. | Core MVP | FR-BI-002, FR-VAL-010, NFR-ACC-003 |
| AI-010 | No self-granted permissions: AI cannot elevate privileges, unlock tools or modify governance policies. | Core MVP | NFR-SEC-002, HITL-008 |
| AI-011 | Untrusted dataset content: Treat all dataset cell strings and metadata as untrusted data resistant to prompt injection. | Core MVP | NFR-SEC-009, NFR-SEC-010, ANA-015 |
| AI-012 | Audit material decisions: Persist every AI proposal, rationale, model ID and tool invocation in audit records. | Core MVP | FR-AUD-002, FR-AUD-006 |

## HITL cross-cutting rules
| ID | Rule | Release Scope | Cross-references |
|---|---|---|---|
| HITL-001 | Backend enforcement: Enforce all four gate pauses and transition checks in backend state machines, never UI-only. | Core MVP | FR-WFL-007, FR-HIT-001, FR-HIT-011 |
| HITL-002 | Authorized reviewers: Verify authenticated reviewer identity and project authorization before accepting any gate decision. | Core MVP | FR-HIT-006, FR-HIT-011, NFR-SEC-002 |
| HITL-003 | Exact proposal version: Bind every approval strictly to the exact immutable version/hash of the reviewed plan, transformation or deliverable. | Core MVP | FR-PLN-009, FR-HIT-006, FR-RPT-013 |
| HITL-004 | Block unapproved actions: Block execution of gated transformations, methods or publication until explicit approval is recorded. | Core MVP | FR-WFL-007, FR-HIT-007, AI-002 |
| HITL-005 | Duplicate submission safety: Handle duplicate or retried approval submissions idempotently without duplicate execution. | Core MVP | FR-WFL-010, HITL-013 |
| HITL-006 | Invalidate affected approvals: Invalidate downstream approvals automatically whenever upstream datasets, versions or plans change. | Core MVP | FR-DAT-012, FR-PRE-014, FR-WFL-014, FR-HIT-012 |
| HITL-007 | Audit decisions: Record every approve/reject/revise/modify decision with actor, timestamp and rationale. | Core MVP | FR-HIT-013, FR-AUD-003 |
| HITL-008 | No AI self-approval: Prohibit any AI module or system worker from submitting gate approvals. | Core MVP | AI-002, AI-010 |
| HITL-009 | Restart persistence: Preserve pending approval requests and exact gate states across server/worker restarts. | Core MVP | FR-WFL-005, FR-WFL-006 |
| HITL-010 | No timeout authorization: Never auto-approve gated operations upon timeout or inactivity. | Core MVP | FR-WFL-007 |
| HITL-011 | Block unauthorized bypass: Reject gate bypass attempts including attempts to approve past critical validation failures. | Core MVP | FR-VAL-009, NFR-ACC-010 |
| HITL-012 | Preserve originals: Never overwrite or delete original uploaded datasets during approved transformations or restorations. | Core MVP | FR-DAT-009, AI-003 |
| HITL-013 | Concurrent decision consistency: Serialize or lock concurrent gate submissions so conflicting decisions cannot corrupt state. | Core MVP | FR-WFL-010, HITL-005 |
| HITL-014 | No verified label for failed/superseded results: Never label failed, draft or superseded results/reports/passports as verified or approved. | Core MVP | FR-VAL-009, FR-RPT-014, FR-PAS-010 |

## ANA cross-cutting rules
| ID | Rule | Release Scope | Cross-references |
|---|---|---|---|
| ANA-001 | Computed numerical results: Perform all numerical, statistical and KPI calculations deterministically in registered Python/SQL tools. | Core MVP | FR-ANA-014, NFR-MNT-002, AI-001 |
| ANA-002 | Method eligibility: Enforce explicit method eligibility rules before execution and reject ineligible configurations. | Core MVP | FR-VAL-002, FR-PLN-003 |
| ANA-003 | Assumption checks: Execute method-specific assumption checks and surface warnings when assumptions are stressed or violated. | Core MVP | FR-PLN-006, FR-VAL-003 |
| ANA-004 | Visible failures: Display validation and analytical failures clearly rather than masking or substituting fallback estimates. | Core MVP | FR-VAL-008, NFR-UX-009 |
| ANA-005 | Prevent leakage: Enforce chronological/training-only splits and training-only preprocessing when predictive modeling is enabled. | Core MVP | FR-PRE-011, FR-VAL-005 |
| ANA-006 | Exact dataset version: Bind every analytical execution and result explicitly to an immutable dataset version ID. | Core MVP | FR-DAT-010, FR-ANA-015 |
| ANA-007 | Record seeds: Record deterministic random seeds whenever any stochastic or sampled operation executes. | Core MVP | NFR-ACC-008, FR-ANA-015 |
| ANA-008 | Association versus causation: Enforce non-causal framing for observational descriptive and correlational outputs. | Core MVP | FR-ANA-003, FR-BI-006 |
| ANA-009 | Reject unsupported methods: Explicitly reject unsupported or deferred analytical methods with clear explanation and zero fabricated fallback. | Core MVP | FR-PLN-003 |
| ANA-010 | Approval for material changes: Require Gate G2 approval before committing material data transformations. | Core MVP | FR-PRE-003, FR-PRE-005 |
| ANA-011 | Reproducibility tolerances: Define and verify absolute/relative numerical tolerances for benchmark and rerun reproducibility. | Core MVP | NFR-ACC-002, FR-VAL-011 |
| ANA-012 | Reference and edge-case tests: Test every enabled analytical method against reference outputs and edge cases (zeros, constants, nulls, NaNs). | Core MVP | NFR-ACC-002, NFR-TST-001 |
| ANA-013 | Undefined metrics disclosed: Explicitly report undefined metrics (e.g., CV with zero mean, correlation of constant columns). | Core MVP | NFR-ACC-004, FR-ANA-014 |
| ANA-014 | Resource limits: Execute analytical operations within configured row/column/memory/timeout limits or reject gracefully. | Core MVP | FR-DAT-005, NFR-PER-002 |
| ANA-015 | Untrusted data cannot override policy: Prevent malicious cell values or headers from altering query semantics, tool eligibility or governance rules. | Core MVP | NFR-SEC-010, AI-011 |

## UI cross-cutting rules
| ID | Rule | Release Scope | Cross-references |
|---|---|---|---|
| UI-001 | Reusable components: Build UI screens with consistent reusable Tailwind/shadcn components. | Core MVP | NFR-UX-001 |
| UI-002 | Responsive desktop-first: Implement desktop-first three-panel workspace supporting tablet viewports cleanly. | Core MVP | NFR-UX-002 |
| UI-003 | Dark/light themes (secondary theme deferred): Ship dark-first indigo/slate theme in Core MVP; secondary light theme is deferred. | Core MVP | NFR-UX-006 |
| UI-004 | Persistent navigation: Maintain consistent top-level navigation across Overview, Projects, Review Center, Reports and Settings. | Core MVP | NFR-UX-001 |
| UI-005 | AI status: Surface live backend-accurate workflow and AI execution status indicators. | Core MVP | FR-PRJ-004 |
| UI-006 | Distinguish proposals/results: Visually distinguish unapproved AI proposals from verified computed analytical results. | Core MVP | UI-015 |
| UI-007 | Accessible approvals: Provide keyboard-accessible Gate G1–G4 review cards with rationale, impact and decision controls. | Core MVP | FR-HIT-002, NFR-UX-005 |
| UI-008 | Dataset exploration: Provide dataset preview, schema, data-quality and version-history tabs. | Core MVP | FR-DAT-006, FR-DAT-008 |
| UI-009 | Expandable methodology: Provide expandable technical methodology, parameters and assumption details alongside business summaries. | Core MVP | FR-RPT-003 |
| UI-010 | Interactive charts: Render interactive charts with clear labels, units and hover details. | Core MVP | FR-VIZ-003, FR-VIZ-005 |
| UI-011 | Visible warnings: Display analytical warnings, limitations and critical errors prominently without hiding them. | Core MVP | NFR-UX-009, FR-VAL-008 |
| UI-012 | Empty states: Render informative empty states guiding initial dataset upload or workflow initiation. | Core MVP | — |
| UI-013 | Loading/error states: Provide clear loading states and actionable error views without fabricated progress percentages. | Core MVP | NFR-UX-003, NFR-UX-004 |
| UI-014 | Keyboard interaction: Support complete keyboard navigation and focus visibility across interactive UI controls. | Core MVP | NFR-UX-005 |
| UI-015 | Draft/approved distinction: Clearly badge draft, superseded, failed and Gate G4-approved outputs. | Core MVP | FR-RPT-014, UI-006 |
| UI-016 | Number formatting: Format numbers, percentages, currencies and precisions consistently with explicit units. | Core MVP | FR-VIZ-005 |
| UI-017 | Action confirmation: Confirm consequential actions (deletion, gate approvals, version restoration) explicitly in the UI. | Core MVP | NFR-UX-008, FR-PRJ-009 |
| UI-018 | Persistent preferences: Persist workspace UI preferences cleanly when preference storage is enabled. | Core MVP | FR-USR-007 |
| UI-019 | Collapsible AI panel: Allow collapsing/expanding the AI Analyst side panel without disrupting the main analytical work area. | Core MVP | UI-002 |
| UI-020 | Accessible chart alternatives: Provide accessible data tables or text summaries alongside every rendered chart. | Core MVP | NFR-UX-010 |

## DEV cross-cutting rules
| ID | Rule | Release Scope | Cross-references |
|---|---|---|---|
| DEV-001 | Requirement IDs: Reference governing requirement IDs in every implementation task, pull request and test suite. | Core MVP | — |
| DEV-002 | Automated tests: Require automated unit/integration/E2E tests to run and record actual observed results. | Core MVP | NFR-TST-001, NFR-ACC-001 |
| DEV-003 | Backend security enforcement: Implement all authentication, authorization, validation and gate checks on the backend. | Core MVP | NFR-SEC-002, HITL-001 |
| DEV-004 | Document dependencies: Pin, document and review all runtime and dev dependencies before adoption. | Core MVP | NFR-MNT-007 |
| DEV-005 | No secrets in Git: Never commit credentials, tokens, `.env` secrets or customer datasets to Git. | Core MVP | NFR-SEC-006 |
| DEV-006 | Regression tests: Add regression tests for every bug fix and scope-critical edge case. | Core MVP | NFR-MNT-008 |
| DEV-007 | Acceptance criteria: Verify release increments strictly against [acceptance criteria](ACCEPTANCE_CRITERIA.md) hard gates and benchmarks. | Core MVP | NFR-TST-002 |
| DEV-008 | Review code before production: Require human code and security review prior to hosted production deployment. | Core MVP | — |
| DEV-009 | No fake operational features: Never ship mocked backends, stubbed approvals or placeholder calculations presented as working features. | Core MVP | AI-001 |
| DEV-010 | Update requirements on changes: Update [requirements register](REQUIREMENTS_REGISTER.md), [MVP scope](MVP_SCOPE.md), [acceptance criteria](ACCEPTANCE_CRITERIA.md) and [traceability matrix](TRACEABILITY_MATRIX.md) whenever scope or contracts change. | Core MVP | — |
