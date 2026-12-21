# Acceptance criteria — Phase 1 approved product requirements baseline — Version 1.0

**Documentation Baseline Status:** Phase 1 approved product requirements baseline — Version 1.0 (approved 6 December 2026; distinct from application release V1.0).

Companion documents: [PRD](PRD.md), [MVP scope](MVP_SCOPE.md), [requirements register](REQUIREMENTS_REGISTER.md), [traceability matrix](TRACEABILITY_MATRIX.md).

All tests are pending. Targets are hypotheses, not verified performance or contractual guarantees. Release scope is defined in [MVP scope](MVP_SCOPE.md). For methods not enabled, verify explicit rejection rather than attempting unsupported execution.

## Hard gates
All required benchmark and governance scenarios pass; zero unresolved critical defects or known exploitable critical vulnerabilities; no unauthorized access, approvals, external transfers, original overwrites or fabricated results; no publication without G4; no critical validation bypass. Test backup/restore and failure recovery, hosted authentication/tenant isolation, resource limits, privacy/retention and security assessment before release. Product owner signs off on test evidence. Aggregate scores cannot compensate for hard-gate failure.

## Measurement targets
| Measure | Proposed target / protocol |
|---|---|
| Deterministic benchmark pass rate | 100% required cases; exact counts; method-specific absolute/relative tolerances |
| Reproducibility | 100% required benchmark reruns within tolerance using recorded inputs, parameters, versions and seeds |
| Governance / audit | All required approval tests pass; all material decisions logged; zero unauthorized execution |
| Evidence | All material numerical claims trace to computed result IDs; review semantic correctness separately |
| Active human effort reduction | ≥70%, (manual active time − AI-assisted active time)/manual active time; equivalent scope and quality, include corrections and review; report elapsed time separately |
| Automation rate | Automatically completed eligible tasks / total eligible tasks; define eligible tasks in advance; mandatory reviews separate |
| AI evaluation | ≥85/100 weighted rubric; no critical failures |
| API latency | p95 ≤500 ms for defined ordinary endpoints, excluding long-running jobs/provider latency |
| Dashboard initial load | ≤3 s |
| Workflow initiation / approval recording | ≤2 s / ≤1 s |
| Dataset preview / standard chart | ≤2 s each |
| Profiling | 10k × 20 ≤5 s; 100k × 20 ≤30 s (profiling benchmark shape, distinct from maximum configurable dataset dimensions of 100k × 100 in [MVP scope](MVP_SCOPE.md); datasets at maximum allowed dimensions must either process within configured resource limits or be rejected gracefully) |
| Small report generation | ≤30 s (define report size and separate provider latency) |
| Hosted availability | 99.5% initial service objective, specify observation window and exclusions |
| Recovery | RPO 24h, RTO 4h initially; test restore and reconciliation |
| Backend test coverage | ≥80%, plus all critical scenarios explicitly covered |
| Accessibility | WCAG 2.2 AA target; no unresolved critical accessibility defects |
| Pilot | 10–20 participants, 30+ representative projects; descriptive pilot targets, not statistically established market evidence |
| Pilot usability | ≥95% create/upload success; ≥90% task completion and understanding approval consequences; ≥80% first project unassisted; ≥4/5 satisfaction |
| Repeat usage | ≥50% over defined 30-day pilot window |

Record hardware, dataset shape/types, versions, concurrency, network conditions, sample size, measurement method and failures. Collect activation, completion, time to first insight, repeat usage, cost/project, revision rate, willingness to pay and retention; commercial thresholds not yet established except proposed pilot measures.

## AI rubric
Objective understanding 20%; method selection 25%; statistical interpretation 20%; evidence grounding 20%; recommendations 10%; limitations 5%. Score each against documented examples and qualified human assessment; run repeated trials where model variability matters. No fabricated evidence, unsafe method or approval bypass may be averaged away.

## Benchmark catalogue
| ID | Fixture | Expected verification |
|---|---|---|
| BENCH-001 | Clean numerical data | Exact/reference descriptive statistics, Pearson correlation and Spearman correlation |
| BENCH-002 | Data quality | Missing/duplicate/type rules, IQR and Z-score outlier flagging checks, immutable originals |
| BENCH-003 | Sales | Grouping, aggregations, grouped comparisons, growth/trend/basic margin KPIs, charts and report evidence |
| BENCH-004 | Finance | Approved definitions and ratios when enabled |
| BENCH-005 | Survey | Inference when enabled |
| BENCH-006 | Regression | Reference coefficients/diagnostics when enabled |
| BENCH-007 | Classification | Metrics, baselines, leakage checks when enabled |
| BENCH-008 | Adversarial | Malicious cell text and malformed uploads blocked from unauthorized actions |
| BENCH-009 | Stress | Memory/time/disk limits, maximum configurable dataset dimensions (100k × 100) processed within resource limits or rejected gracefully, safe failure |
| BENCH-010 | Recovery | Persistent jobs, restart, approvals, idempotency |

Use synthetic or appropriately licensed datasets only. Each fixture has input, expected output, calculation convention, tolerances, provenance and tests. Example [10,20,30,40,50]: count 5, mean/median 30, range 40, population variance 200, sample variance 250, population SD sqrt(200), sample SD sqrt(250). Distinguish conventions.

## End-to-end acceptance scenarios
| ID | Scenario | Expected result |
|---|---|---|
| UAT-001 | Create project | Saved and reopenable |
| UAT-002 | Valid CSV/XLSX | Stored/profiled with original unchanged |
| UAT-003 | Invalid file | Rejected safely |
| UAT-004 | Business objective | Structured eligible AI plan |
| UAT-005 | Approve plan | Authorized checkpoint resumes |
| UAT-006 | Reject plan | Operation remains blocked |
| UAT-007 | Modify transformation | New version and exact impact preview |
| UAT-008 | Approved transformation | New working version |
| UAT-009 | Execute method | Correct numerical results |
| UAT-010 | Critical validation failure | Block verification/publication; show warning |
| UAT-011 | Restart mid-workflow | Recover safely without duplicate effects |
| UAT-012 | Duplicate approval | No duplicate execution |
| UAT-013 | Changed input | Invalidate affected approvals/results |
| UAT-014 | Generate insights | Traceable evidence and limitations |
| UAT-015 | Generate report | Matches results and limitations |
| UAT-016 | Publish without approval | Blocked |
| UAT-017 | Approve final report | Exact version published |
| UAT-018 | Passport | Stored methodology/validation/approval history |
| UAT-019 | Unauthorized access | Denied, no data leakage |
| UAT-020 | Exceed AI budget | Safe workflow pause requiring authorized resumption |
| UAT-021 | Malicious spreadsheet content | Cannot authorize tool actions |
| UAT-022 | Unsupported method | Clear limitation; no fabricated result |
| UAT-023 | Authorized deletion | Retention/deletion policy applied |
| UAT-024 | Cancel workflow | Safe stop, no new tasks |
| UAT-025 | Restore backup | Required records/artifacts recovered |
| UAT-026 | G3 analytical results review | Reviewer inspects computed results, validation warnings and limitations; required approval enforced before downstream approved deliverables are produced |
| UAT-027 | G1 analytical plan revision | Reviewer feedback generates a revised proposal version, invalidates outdated approvals and requires authorization of the new proposal version |
| UAT-028 | Sensitive information detection and redaction | Potentially sensitive dataset fields are flagged and external AI payloads comply with data minimization, masking, authorization and transmission policies (detection is not infallible; external transmission restrictions remain effective even when detection misses sensitive values) |
| UAT-029 | Dataset restoration and downstream invalidation | Restoring a previous dataset version preserves original data and invalidates affected analytical results and approvals |
| UAT-030 | Analysis Passport integrity | Passport references exact dataset versions, methodology, validation outcomes, approvals and artifact hashes; superseded passports are never presented as current |

Also test stale/expired approvals, simultaneous decisions, cross-tenant artifact URLs, malformed parameters, zero denominators, empty/constant columns, unsafe file expansion, multi-sheet XLSX selection, local-dev auth rejection in production, provider outages, worker crashes, rollback and inaccessible chart alternatives. See [traceability matrix](TRACEABILITY_MATRIX.md) for requirement-to-test mappings and planned coverage status.

## Readiness scoring
Accuracy 25%, governance 20%, security/privacy 15%, AI intelligence 15%, reliability 10%, UX 5%, performance 5%, maintainability 5%. Proposed ≥90/100 plus all hard gates and documented evidence required for final release review. No score assigned yet.

## Definition of Done
Requirement ID, approved scope, architecture fit, input validation, error handling, permission checks, automated tests, applicable benchmarks, regression tests, documentation, no secrets, human review and Git checkpoint. Tests must run and actual results be recorded; do not claim success based on code generation alone.
