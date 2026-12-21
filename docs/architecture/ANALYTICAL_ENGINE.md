# Registered analytical engine

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Registry and contracts
Every registered tool carries an immutable `namespace:tool_name` ID and version, category, description, typed Pydantic input/output schema, eligibility and assumption rules, risk/approval policy (`R0`–`R4`), release classification, resource limits, validator and benchmark references. Lifecycle: `planned -> implemented -> validated -> enabled`. AI may propose **only** enabled registered tools (`FR-WFL-004`, `NFR-SEC-013`). Request binds workflow/execution/dataset version, typed params and server-authorized context; result carries status, structured values/units, method, valid sample count, warnings, validation, artifact refs and hashes. Separate execution success from analytical validity. Undefined values return `null` + explanation (`ANA-013`).

## Reconciled analytical tool inventory (87 tools)
Mechanically verified count: **87 unique `namespace:tool_name` identifiers** across 11 namespaces (`2+8+14+12+6+2+10+2+12+10+9 = 87`), aligned with [orchestration](AI_ORCHESTRATION.md) and [API specification](API_SPECIFICATION.md). **Final distribution: `55` Core MVP, `32` Conditional V1, `0` Unresolved (Total: `87`).** All tools remain `Planned — not implemented`.

### Justification for `business:contribution`, `business:variance_analysis`, and `business:pareto_analysis`
- `business:contribution`: Classified **`Conditional V1`** (disabled in Core MVP) under approved requirements `FR-ANA-010` (common-size/financial ratio workflows) and `FR-BI-009` (domain-specific templates); extends beyond Core MVP basic profit margin/grouped KPIs (`FR-ANA-011`).
- `business:variance_analysis`: Classified **`Conditional V1`** (disabled in Core MVP) under approved requirements `FR-ANA-010` and `FR-BI-009` as part of next-increment financial statement/performance decomposition beyond Core MVP growth/trend KPIs (`FR-ANA-011`).
- `business:pareto_analysis`: Classified **`Conditional V1`** (disabled in Core MVP) under approved requirements `FR-BI-009` (domain insights) and `FR-BI-008` (prioritize recommendations) as specialized 80/20 concentration ranking beyond Core MVP general EDA (`FR-ANA-002`).

| Tool ID | Requirement Refs | Release Scope | Availability Status | Governance & Validation |
|---|---|---|---|---|
| `ingestion:csv` | FR-DAT-001, FR-DAT-004, FR-DAT-005 | Core MVP | Planned — not implemented | R0/System; format, size (`25 MB`) & dimension (`100k×100`) checks |
| `ingestion:xlsx` | FR-DAT-002, FR-DAT-003, FR-DAT-004, FR-DAT-005 | Core MVP | Planned — not implemented | R0/System; sheet selection, zip/XML expansion & no macro/formula execution |
| `profile:summary` | FR-DAT-008, FR-VAL-001 | Core MVP | Planned — not implemented | R0 read-only; shape & memory guard |
| `profile:schema` | FR-DAT-007, FR-VAL-001 | Core MVP | Planned — not implemented | R0 read-only; type inference & ambiguity flags |
| `profile:missing_values` | FR-DAT-008, FR-PRE-001 | Core MVP | Planned — not implemented | R0 read-only; per-column/row counts |
| `profile:duplicates` | FR-DAT-008, FR-PRE-004 | Core MVP | Planned — not implemented | R0 read-only; exact/key duplicate detection |
| `profile:distribution` | FR-DAT-008, FR-ANA-002 | Core MVP | Planned — not implemented | R0 read-only; histogram/quantile summaries |
| `profile:cardinality` | FR-DAT-008, FR-VAL-001 | Core MVP | Planned — not implemented | R0 read-only; constant/unique/high-cardinality flags |
| `profile:sensitivity` | FR-DAT-014, NFR-PRV-008 | Core MVP | Planned — not implemented | R0 read-only; imperfect detector, deny-by-default transmission stays active |
| `profile:quality` | FR-DAT-008, FR-VAL-001 | Core MVP | Planned — not implemented | R0 read-only; consolidated quality report |
| `preprocessing:impute_mean` | FR-PRE-003, FR-PRE-012 | Core MVP | Planned — not implemented | R3; mandatory Gate G2 for analytical variables |
| `preprocessing:impute_median` | FR-PRE-003, FR-PRE-012 | Core MVP | Planned — not implemented | R3; mandatory Gate G2 for analytical variables |
| `preprocessing:impute_mode` | FR-PRE-003, FR-PRE-012 | Core MVP | Planned — not implemented | R3; mandatory Gate G2 for analytical variables |
| `preprocessing:drop_missing` | FR-PRE-003, FR-PRE-012 | Core MVP | Planned — not implemented | R3; any observation removal requires Gate G2 |
| `preprocessing:drop_duplicates` | FR-PRE-005, FR-PRE-012 | Core MVP | Planned — not implemented | R3; any observation removal requires Gate G2 |
| `preprocessing:outlier_iqr` | FR-PRE-006 | Core MVP | Planned — not implemented | R0 flagging only; does not equate outliers with errors |
| `preprocessing:outlier_zscore` | FR-PRE-006 | Core MVP | Planned — not implemented | R0 flagging only; handles zero SD safely |
| `preprocessing:outlier_treatment` | FR-PRE-006, FR-PRE-007 | Core MVP | Planned — not implemented | R3; outlier removal/replacement requires Gate G2 |
| `preprocessing:cast_type` | FR-PRE-008 | Core MVP | Planned — not implemented | R2/R3; ambiguous or lossy casts require Gate G2 |
| `preprocessing:normalize_dates` | FR-PRE-008 | Core MVP | Planned — not implemented | R2/R3; unparseable/lossy dates require Gate G2 |
| `preprocessing:normalize_categories` | FR-PRE-009 | Core MVP | Planned — not implemented | R1/R3; value/cardinality merges require Gate G2 |
| `preprocessing:encode_categorical` | FR-PRE-010 | Core MVP | Planned — not implemented | R2; approved working version + G1/G2 check |
| `preprocessing:standard_scale` | FR-PRE-011, ANA-005 | Conditional V1 | Planned — disabled until ML enabled | Mandatory training-only fit when predictive ML enabled; G2/G1 |
| `preprocessing:minmax_scale` | FR-PRE-011, ANA-005 | Conditional V1 | Planned — disabled until ML enabled | Mandatory training-only fit when predictive ML enabled; G2/G1 |
| `descriptive:summary` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; G1 approved plan, method validation + G3 |
| `descriptive:mean` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; empty/non-numeric eligibility check |
| `descriptive:median` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; explicit quantile interpolation |
| `descriptive:mode` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; multimodal/empty tie handling |
| `descriptive:variance` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; explicit `ddof` (population vs sample) |
| `descriptive:stddev` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; explicit `ddof`, `n >= 2` check for sample |
| `descriptive:range` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; min/max/span |
| `descriptive:quantiles` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; quartiles/percentiles + interpolation |
| `descriptive:frequency` | FR-ANA-001, FR-ANA-002 | Core MVP | Planned — not implemented | R0/R2; counts and proportions |
| `descriptive:skewness` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; zero-variance -> undefined (`null`) |
| `descriptive:kurtosis` | FR-ANA-001 | Core MVP | Planned — not implemented | R0/R2; zero-variance -> undefined (`null`) |
| `descriptive:grouped_summary` | FR-ANA-001, FR-ANA-011 | Core MVP | Planned — not implemented | R0/R2; sample size per group + G3 |
| `eda:univariate` | FR-ANA-002 | Core MVP | Planned — not implemented | R0/R2; G1 + G3 |
| `eda:bivariate` | FR-ANA-002 | Core MVP | Planned — not implemented | R0/R2; G1 + G3 |
| `eda:cross_tabulation` | FR-ANA-002 | Core MVP | Planned — not implemented | R0/R2; cell counts & row/col shares |
| `eda:grouped_comparison` | FR-ANA-002, FR-ANA-011 | Core MVP | Planned — not implemented | R0/R2; group metrics & sample counts |
| `eda:correlation_matrix` | FR-ANA-002, FR-ANA-003 | Core MVP | Planned — not implemented | R0/R2; non-causal disclaimer (`FR-BI-006`) |
| `eda:distribution_comparison` | FR-ANA-002 | Core MVP | Planned — not implemented | R0/R2; G1 + G3 |
| `correlation:pearson` | FR-ANA-003, ANA-008 | Core MVP | Planned — not implemented | R0/R2; constant column -> `null`, `[-1,1]` check, non-causal |
| `correlation:spearman` | FR-ANA-003, ANA-008 | Core MVP | Planned — not implemented | R0/R2; rank ties, constant column -> `null`, non-causal |
| `statistics:ttest_one_sample` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; normality/sample-size checks, effect size, CI, G1+G3 |
| `statistics:ttest_independent` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; equal-variance/sample-size checks, effect size, CI |
| `statistics:ttest_paired` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; paired alignment/diff normality checks |
| `statistics:ttest_welch` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; unequal-variance t-test + effect size |
| `statistics:anova_one_way` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; homogeneity/normality checks + effect size |
| `statistics:chi_square` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; expected cell count eligibility (`>=5`) |
| `statistics:fisher_exact` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; 2×2 contingency eligibility |
| `statistics:mann_whitney` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; non-parametric two-group assumptions |
| `statistics:wilcoxon` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; paired non-parametric assumptions |
| `statistics:kruskal_wallis` | FR-ANA-004, FR-VAL-003 | Conditional V1 | Planned — disabled until authorized | R2; multi-group non-parametric assumptions |
| `regression:linear_simple` | FR-ANA-005, FR-ANA-012, FR-VAL-003, FR-VAL-005 | Conditional V1 | Planned — disabled until authorized | R2; residual diagnostics, leakage/baseline checks if predictive |
| `regression:linear_multiple` | FR-ANA-005, FR-ANA-012, FR-VAL-003, FR-VAL-005 | Conditional V1 | Planned — disabled until authorized | R2; collinearity/assumption diagnostics, leakage/baseline checks |
| `business:grouped_kpis` | FR-ANA-011 | Core MVP | Planned — not implemented | R0/R2; aggregations & grouped comparisons, unit/period confirmation |
| `business:growth_rate` | FR-ANA-011 | Core MVP | Planned — not implemented | R0/R2; `(current-prior)/prior`, zero prior -> `null` |
| `business:trend_analysis` | FR-ANA-011 | Core MVP | Planned — not implemented | R0/R2; `current/base*100`, zero base -> `null` |
| `business:profitability` | FR-ANA-011 | Core MVP | Planned — not implemented | R0/R2; basic profit margin `(revenue-COGS)/revenue`, zero revenue -> `null` |
| `business:contribution` | FR-ANA-010, FR-BI-009 | Conditional V1 | Planned — disabled until authorized | R2; segment/common-size contribution share (next-increment financial/domain workflow; disabled in Core MVP) |
| `business:horizontal_analysis` | FR-ANA-010 | Conditional V1 | Planned — disabled until authorized | R2; next-increment financial statement workflow |
| `business:common_size` | FR-ANA-010 | Conditional V1 | Planned — disabled until authorized | R2; next-increment financial statement workflow |
| `business:liquidity_ratios` | FR-ANA-010 | Conditional V1 | Planned — disabled until authorized | R2; next-increment financial statement workflow |
| `business:solvency_ratios` | FR-ANA-010 | Conditional V1 | Planned — disabled until authorized | R2; next-increment financial statement workflow |
| `business:efficiency_ratios` | FR-ANA-010 | Conditional V1 | Planned — disabled until authorized | R2; next-increment financial statement workflow |
| `business:variance_analysis` | FR-ANA-010, FR-BI-009 | Conditional V1 | Planned — disabled until authorized | R2; financial variance decomposition (next-increment financial/domain workflow; disabled in Core MVP) |
| `business:pareto_analysis` | FR-BI-009, FR-BI-008 | Conditional V1 | Planned — disabled until authorized | R2; 80/20 concentration ranking (domain insights/prioritization; disabled in Core MVP) |
| `ml:logistic_regression` | FR-ANA-006, FR-ANA-012, FR-VAL-005, FR-VAL-006 | Conditional V1 | Planned — disabled until authorized | R2; `300 s` cap, leakage-safe split, seed, baseline required |
| `ml:decision_tree` | FR-ANA-007, FR-ANA-012, FR-VAL-005, FR-VAL-006 | Conditional V1 | Planned — disabled until authorized | R2; `300 s` cap, leakage-safe split, seed, baseline required |
| `ml:random_forest` | FR-ANA-007, FR-ANA-012, FR-VAL-005, FR-VAL-006 | Conditional V1 | Planned — disabled until authorized | R2; `300 s` cap, leakage-safe split, seed, baseline required |
| `ml:kmeans` | FR-ANA-008, FR-PRE-011, FR-ANA-012 | Conditional V1 | Planned — disabled until authorized | R2; scaling required, seed, stability/silhouette diagnostics |
| `ml:forecast_naive` | FR-ANA-009, FR-ANA-012, FR-VAL-005 | Conditional V1 | Planned — disabled until authorized | R2; chronological time-series split only |
| `ml:forecast_moving_average` | FR-ANA-009, FR-ANA-012, FR-VAL-005 | Conditional V1 | Planned — disabled until authorized | R2; chronological time-series split only |
| `ml:classification_evaluation` | FR-ANA-012, FR-VAL-005, FR-VAL-006 | Conditional V1 | Planned — disabled until ML enabled | Mandatory accuracy/precision/recall/F1/ROC-AUC + baseline |
| `ml:regression_evaluation` | FR-ANA-012, FR-VAL-005, FR-VAL-006 | Conditional V1 | Planned — disabled until ML enabled | Mandatory MAE/RMSE/R² + baseline |
| `ml:clustering_evaluation` | FR-ANA-008, FR-ANA-012 | Conditional V1 | Planned — disabled until ML enabled | Mandatory clustering validity diagnostics |
| `ml:forecast_evaluation` | FR-ANA-009, FR-ANA-012 | Conditional V1 | Planned — disabled until ML enabled | Mandatory out-of-sample chronological error metrics |
| `visualization:histogram` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; computed data only + accessible table alternative |
| `visualization:boxplot` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; computed quantiles/outliers + accessible table |
| `visualization:bar` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; computed values + units/labels |
| `visualization:line` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; computed time/trend series |
| `visualization:scatter` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; computed pairs + non-causal note |
| `visualization:heatmap` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; correlation/matrix + accessible table |
| `visualization:pie` | FR-VIZ-001..005 | Core MVP | Planned — not implemented | R0; bounded share slices + bar fallback if noisy |
| `visualization:kpi_card` | FR-VIZ-004, FR-ANA-011 | Core MVP | Planned — not implemented | R0; computed KPI + comparison + unit |
| `visualization:table` | FR-VIZ-002, UI-020 | Core MVP | Planned — not implemented | R0; bounded rows + accessible markup |

## Computation, validation, and resource limits
Six validation levels apply to every execution: input, methodology, numerical, cross-result, interpretation, and governance (`FR-VAL-001`–`010`). Critical checks block publication (`FR-VAL-009`, `HITL-011`); missing mandatory checks never count as pass. Method-specific numerical tolerances will be established alongside independently verified analytical benchmark implementations (`BENCH-001`–`BENCH-007`). Exact integer counts and applicable financial/accounting precision rules must never be replaced with an inappropriate universal floating-point tolerance (`1e-8` is an illustrative starting suggestion for suitable simple floating-point statistics only). Required numerical benchmark failures must prevent capability release. Preserve dataset hash, tool/version, params, seed, code revision, lock hash, validation and output refs. Proposed configurable local limits: `1` concurrent analytical job, `1 GiB` worker memory budget, `120 s` standard operation timeout (`300 s` conditional model training), `2` automatic recoverable retries. **Note:** local Windows separate-process execution is **not** a complete OS sandbox; local resource enforcement must be implemented and verified alongside the analytical worker, hosted execution isolation remains mandatory for production release, and arbitrary AI-generated code execution remains prohibited (`SEC-OS-01`). See [AI orchestration](AI_ORCHESTRATION.md), [security architecture](SECURITY_ARCHITECTURE.md), and [testing strategy](../development/TESTING_STRATEGY.md).
