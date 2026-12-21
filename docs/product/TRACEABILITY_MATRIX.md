# Requirements traceability matrix — Phase 1 approved product requirements baseline — Version 1.0

**Documentation Baseline Status:** Phase 1 approved product requirements baseline — Version 1.0 (approved 6 December 2026; distinct from application release V1.0).

Companion documents: [PRD](PRD.md), [MVP scope](MVP_SCOPE.md), [requirements register](REQUIREMENTS_REGISTER.md), [acceptance criteria](ACCEPTANCE_CRITERIA.md).

## Coverage status notice
All requirements and test mappings below represent **planned test coverage only**. **No application code or automated tests have been implemented or executed yet** (`Implemented Coverage: 0 / 329`). Any requirement lacking an explicit `UAT-*` or `BENCH-*` ID in [acceptance criteria](ACCEPTANCE_CRITERIA.md) is explicitly flagged as a **Planned coverage gap** to be closed during Phase 2+ test design.

## Test category legend
- **UAT Scenarios**: End-to-end acceptance scenarios `UAT-001`–`UAT-030` defined in [acceptance criteria](ACCEPTANCE_CRITERIA.md).
- **Benchmark Cases**: Reference/stress/adversarial fixtures `BENCH-001`–`BENCH-010` defined in [acceptance criteria](ACCEPTANCE_CRITERIA.md).
- **Security Tests**: Planned verification suites — `SEC-AUTH` (authentication/session/local-dev rejection), `SEC-AUTHZ` (backend ownership/gate enforcement), `SEC-TENANT` (tenant/workspace isolation & signed URLs), `SEC-UPLOAD` (file/MIME/expansion/size validation), `SEC-INJECT` (SQLi/XSS/prompt-injection defenses), `SEC-PRIV` (PII minimization/masking/redaction/deletion), `SEC-AUDIT` (append-only audit/hash integrity), `SEC-DEPS` (dependency/secret scanning & TLS/encryption), `SEC-ASSESS` (pre-launch independent security assessment).
- **Unit & Integration Categories**: `Unit (Backend)`, `Integration (API/DB)`, `Numerical Reference`, `Worker/Recovery`, `Governance/Gate`, `Frontend/E2E`, `Accessibility (WCAG)`, `CI/Static`.

---

## Functional requirements traceability (183 IDs)

### User management (`FR-USR-001`–`FR-USR-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-USR-001 | Core MVP | UAT-019 | — | SEC-AUTH | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-USR-002 | Core MVP | UAT-019 | — | SEC-AUTH | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-USR-003 | Core MVP | — | — | SEC-AUTH | Integration (API/DB), Frontend/E2E | Planned coverage gap (no explicit UAT) |
| FR-USR-004 | Later | — | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned coverage gap (deferred Later) |
| FR-USR-005 | Core MVP | UAT-019 | — | SEC-AUTH, SEC-AUTHZ, SEC-TENANT | Unit (Backend), Integration (API/DB) | Planned (not implemented; multi-role RBAC deferred Later) |
| FR-USR-006 | Core MVP | UAT-019 | — | SEC-AUTH | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-USR-007 | Conditional V1 | — | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-USR-008 | Conditional V1 | — | — | SEC-AUTH | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-USR-009 | Later | — | — | SEC-TENANT, SEC-AUTHZ | Integration (API/DB) | Planned coverage gap (deferred Later) |
| FR-USR-010 | Later | — | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned coverage gap (deferred Later) |

### Project management (`FR-PRJ-001`–`FR-PRJ-011`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-PRJ-001 | Core MVP | UAT-001 | — | SEC-AUTHZ, SEC-TENANT | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PRJ-002 | Core MVP | UAT-001, UAT-004 | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PRJ-003 | Core MVP | UAT-001 | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PRJ-004 | Core MVP | UAT-001, UAT-005, UAT-011 | — | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PRJ-005 | Core MVP | UAT-001, UAT-011 | BENCH-010 | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PRJ-006 | Core MVP | UAT-002 | — | SEC-AUTHZ, SEC-TENANT | Integration (API/DB) | Planned (not implemented) |
| FR-PRJ-007 | Conditional V1 | — | — | SEC-TENANT | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-PRJ-008 | Conditional V1 | — | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-PRJ-009 | Core MVP | UAT-023 | — | SEC-AUTHZ, SEC-PRIV | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PRJ-010 | Conditional V1 | — | — | SEC-AUTHZ | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-PRJ-011 | Later | — | — | — | Integration (API/DB), Frontend/E2E | Planned coverage gap (deferred Later) |

### Dataset management (`FR-DAT-001`–`FR-DAT-016`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-DAT-001 | Core MVP | UAT-002, UAT-003 | BENCH-001, BENCH-002, BENCH-003 | SEC-UPLOAD | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-DAT-002 | Core MVP | UAT-002, UAT-003 | BENCH-002, BENCH-008 | SEC-UPLOAD | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-DAT-003 | Core MVP | UAT-002 | BENCH-002 | SEC-UPLOAD | Unit (Backend), Frontend/E2E | Planned coverage gap (no dedicated multi-sheet UAT ID; listed in additional tests) |
| FR-DAT-004 | Core MVP | UAT-003 | BENCH-008 | SEC-UPLOAD, SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-DAT-005 | Core MVP | UAT-003 | BENCH-009 | SEC-UPLOAD | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| FR-DAT-006 | Core MVP | UAT-002 | — | SEC-TENANT, SEC-PRIV | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-DAT-007 | Core MVP | UAT-002 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-DAT-008 | Core MVP | UAT-002 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-DAT-009 | Core MVP | UAT-002, UAT-008, UAT-029 | BENCH-002 | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-DAT-010 | Core MVP | UAT-008, UAT-029 | BENCH-002 | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-DAT-011 | Conditional V1 | — | — | — | Unit (Backend), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-DAT-012 | Core MVP | UAT-029 | BENCH-010 | SEC-AUTHZ, SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-DAT-013 | Conditional V1 | — | — | SEC-AUTHZ, SEC-TENANT | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-DAT-014 | Core MVP | UAT-028 | BENCH-008 | SEC-PRIV | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-DAT-015 | Later | — | — | SEC-UPLOAD | Unit (Backend), Integration (API/DB) | Planned coverage gap (deferred Later) |
| FR-DAT-016 | Later | — | — | SEC-AUTH, SEC-INJECT | Integration (API/DB) | Planned coverage gap (deferred Later) |

### AI planning (`FR-PLN-001`–`FR-PLN-012`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-PLN-001 | Core MVP | UAT-004 | — | SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-PLN-002 | Core MVP | UAT-004 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-PLN-003 | Core MVP | UAT-004, UAT-022 | — | SEC-AUTHZ | Unit (Backend), Governance/Gate | Planned (not implemented) |
| FR-PLN-004 | Core MVP | UAT-004 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-PLN-005 | Core MVP | UAT-004, UAT-005 | — | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-PLN-006 | Core MVP | UAT-004 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-PLN-007 | Core MVP | UAT-004 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-PLN-008 | Core MVP | UAT-027 | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-PLN-009 | Core MVP | UAT-005, UAT-027 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-PLN-010 | Core MVP | UAT-027 | — | — | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-PLN-011 | Conditional V1 | — | — | — | Unit (Backend), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-PLN-012 | Later | — | — | — | Integration (API/DB) | Planned coverage gap (deferred Later) |

### Preprocessing (`FR-PRE-001`–`FR-PRE-015`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-PRE-001 | Core MVP | UAT-002 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-002 | Core MVP | UAT-007 | BENCH-002 | — | Unit (Backend), Governance/Gate | Planned (not implemented) |
| FR-PRE-003 | Core MVP | UAT-008 | BENCH-002 | SEC-AUTHZ | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-004 | Core MVP | UAT-002 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-005 | Core MVP | UAT-008 | BENCH-002 | SEC-AUTHZ | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-006 | Core MVP | UAT-002 | BENCH-002 | — | Unit (Backend), Numerical Reference (IQR, Z-score) | Planned (not implemented) |
| FR-PRE-007 | Core MVP | UAT-007 | BENCH-002 | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-PRE-008 | Core MVP | UAT-008 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-009 | Core MVP | UAT-008 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-010 | Core MVP | UAT-008 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-011 | Conditional V1 | — | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned coverage gap (Conditional V1; mandatory when ML enabled) |
| FR-PRE-012 | Core MVP | UAT-007 | BENCH-002 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-PRE-013 | Core MVP | UAT-008, UAT-018 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-PRE-014 | Core MVP | UAT-029 | BENCH-010 | SEC-AUTHZ, SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-PRE-015 | Later | — | — | — | Unit (Backend), Numerical Reference | Planned coverage gap (deferred Later) |

### Analytics (`FR-ANA-001`–`FR-ANA-017`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-ANA-001 | Core MVP | UAT-009 | BENCH-001 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-ANA-002 | Core MVP | UAT-009 | BENCH-001, BENCH-003 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-ANA-003 | Core MVP | UAT-009 | BENCH-001 | — | Unit (Backend), Numerical Reference (Pearson, Spearman) | Planned (not implemented) |
| FR-ANA-004 | Conditional V1 | UAT-009 | BENCH-005 | — | Unit (Backend), Numerical Reference | Planned (not implemented; Conditional V1) |
| FR-ANA-005 | Conditional V1 | UAT-009 | BENCH-006 | — | Unit (Backend), Numerical Reference | Planned (not implemented; Conditional V1) |
| FR-ANA-006 | Conditional V1 | UAT-009 | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented; Conditional V1) |
| FR-ANA-007 | Conditional V1 | UAT-009 | BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented; Conditional V1) |
| FR-ANA-008 | Conditional V1 | UAT-009 | — | — | Unit (Backend), Numerical Reference | Planned coverage gap (Conditional V1; no dedicated BENCH fixture) |
| FR-ANA-009 | Conditional V1 | UAT-009 | — | — | Unit (Backend), Numerical Reference | Planned coverage gap (Conditional V1; no dedicated BENCH fixture) |
| FR-ANA-010 | Conditional V1 | UAT-009 | BENCH-004 | — | Unit (Backend), Numerical Reference | Planned (not implemented; Conditional V1) |
| FR-ANA-011 | Core MVP | UAT-009 | BENCH-003 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-ANA-012 | Conditional V1 | UAT-009 | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented; mandatory when ML enabled) |
| FR-ANA-013 | Core MVP | UAT-009, UAT-022 | BENCH-008 | SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-ANA-014 | Core MVP | UAT-009, UAT-014 | BENCH-001, BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-ANA-015 | Core MVP | UAT-009, UAT-018 | BENCH-010 | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-ANA-016 | Core MVP | UAT-018 | — | SEC-AUDIT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-ANA-017 | Conditional V1 | — | — | — | Unit (Backend), Integration (API/DB) | Planned coverage gap (Conditional V1) |

### Workflow (`FR-WFL-001`–`FR-WFL-016`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-WFL-001 | Core MVP | UAT-004, UAT-005 | — | SEC-AUTHZ | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| FR-WFL-002 | Core MVP | UAT-004 | — | — | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| FR-WFL-003 | Core MVP | UAT-013, UAT-029 | — | — | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| FR-WFL-004 | Core MVP | UAT-021, UAT-022 | BENCH-008 | SEC-AUTHZ, SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-WFL-005 | Core MVP | UAT-011 | BENCH-010 | — | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| FR-WFL-006 | Core MVP | UAT-005, UAT-011 | BENCH-010 | SEC-AUTHZ | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| FR-WFL-007 | Core MVP | UAT-005, UAT-006, UAT-016, UAT-026 | BENCH-010 | SEC-AUTHZ | Governance/Gate, Worker/Recovery | Planned (not implemented) |
| FR-WFL-008 | Core MVP | UAT-011 | BENCH-010 | — | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| FR-WFL-009 | Core MVP | UAT-024 | — | SEC-AUTHZ | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| FR-WFL-010 | Core MVP | UAT-011, UAT-012 | BENCH-010 | — | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| FR-WFL-011 | Core MVP | UAT-018 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-WFL-012 | Core MVP | UAT-020 | — | SEC-PRIV | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-WFL-013 | Core MVP | UAT-020 | — | — | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| FR-WFL-014 | Core MVP | UAT-013, UAT-029 | BENCH-010 | — | Integration (API/DB), Worker/Recovery, Governance/Gate | Planned (not implemented) |
| FR-WFL-015 | Later | — | — | — | Worker/Recovery | Planned coverage gap (deferred Later) |
| FR-WFL-016 | Later | — | — | — | Integration (API/DB) | Planned coverage gap (deferred Later) |

### Human review (`FR-HIT-001`–`FR-HIT-016`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-HIT-001 | Core MVP | UAT-005, UAT-007, UAT-016, UAT-026 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-002 | Core MVP | UAT-005, UAT-026 | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-HIT-003 | Core MVP | UAT-004, UAT-026 | — | — | Frontend/E2E, Governance/Gate | Planned (not implemented) |
| FR-HIT-004 | Core MVP | UAT-007, UAT-026 | — | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-HIT-005 | Core MVP | UAT-007, UAT-029 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-HIT-006 | Core MVP | UAT-005, UAT-008, UAT-017, UAT-026 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-007 | Core MVP | UAT-006 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-008 | Core MVP | UAT-027 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-009 | Core MVP | UAT-007, UAT-027 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-010 | Core MVP | UAT-005, UAT-027 | — | SEC-INJECT | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-HIT-011 | Core MVP | UAT-005, UAT-011, UAT-012 | BENCH-010 | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-012 | Core MVP | UAT-013, UAT-027, UAT-029 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-HIT-013 | Core MVP | UAT-018 | — | SEC-AUDIT | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-HIT-014 | Conditional V1 | — | — | — | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-HIT-015 | Later | — | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned coverage gap (deferred Later) |
| FR-HIT-016 | Later | — | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned coverage gap (deferred Later) |

### Validation (`FR-VAL-001`–`FR-VAL-013`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-VAL-001 | Core MVP | UAT-002, UAT-003 | BENCH-002, BENCH-008 | SEC-UPLOAD | Unit (Backend) | Planned (not implemented) |
| FR-VAL-002 | Core MVP | UAT-022 | BENCH-008 | — | Unit (Backend), Governance/Gate | Planned (not implemented) |
| FR-VAL-003 | Core MVP | UAT-010, UAT-026 | BENCH-001, BENCH-005, BENCH-006 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-VAL-004 | Core MVP | UAT-010 | BENCH-001 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| FR-VAL-005 | Conditional V1 | UAT-010 | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented; mandatory when ML enabled) |
| FR-VAL-006 | Conditional V1 | UAT-010 | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented; mandatory when ML enabled) |
| FR-VAL-007 | Core MVP | UAT-010, UAT-026, UAT-030 | BENCH-001, BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-VAL-008 | Core MVP | UAT-010, UAT-026 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-VAL-009 | Core MVP | UAT-010, UAT-016 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-VAL-010 | Core MVP | UAT-014, UAT-015 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-VAL-011 | Conditional V1 | — | BENCH-001..007 | — | Unit (Backend), Numerical Reference | Planned coverage gap (Conditional V1; benchmark reproducibility covered) |
| FR-VAL-012 | Later | — | — | — | Unit (Backend), Numerical Reference | Planned coverage gap (deferred Later) |
| FR-VAL-013 | Conditional V1 | — | — | — | Unit (Backend), Frontend/E2E | Planned coverage gap (Conditional V1) |

### Business intelligence (`FR-BI-001`–`FR-BI-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-BI-001 | Core MVP | UAT-014 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-BI-002 | Core MVP | UAT-014, UAT-015 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-BI-003 | Core MVP | UAT-014 | BENCH-003 | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-BI-004 | Core MVP | UAT-014 | BENCH-003 | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-BI-005 | Core MVP | UAT-014, UAT-026 | BENCH-003 | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-BI-006 | Core MVP | UAT-014 | BENCH-001 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-BI-007 | Conditional V1 | — | — | — | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-BI-008 | Conditional V1 | — | — | — | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-BI-009 | Conditional V1 | — | BENCH-003, BENCH-004 | — | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-BI-010 | Later | — | — | — | Unit (Backend) | Planned coverage gap (deferred Later) |

### Visualization (`FR-VIZ-001`–`FR-VIZ-011`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-VIZ-001 | Core MVP | UAT-015 | BENCH-003 | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-VIZ-002 | Core MVP | UAT-015 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-VIZ-003 | Core MVP | UAT-015 | BENCH-003 | SEC-INJECT | Frontend/E2E, Accessibility (WCAG) | Planned (not implemented) |
| FR-VIZ-004 | Core MVP | UAT-015 | BENCH-003 | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| FR-VIZ-005 | Core MVP | UAT-015 | BENCH-003 | — | Frontend/E2E, Accessibility (WCAG) | Planned (not implemented) |
| FR-VIZ-006 | Core MVP | UAT-014, UAT-015 | BENCH-003 | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-VIZ-007 | Conditional V1 | — | — | — | Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-VIZ-008 | Conditional V1 | — | — | — | Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-VIZ-009 | Conditional V1 | — | — | — | Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-VIZ-010 | Later | — | — | — | Frontend/E2E | Planned coverage gap (deferred Later) |
| FR-VIZ-011 | Conditional V1 | — | — | — | Frontend/E2E | Planned coverage gap (Conditional V1) |

### Reporting (`FR-RPT-001`–`FR-RPT-014`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-RPT-001 | Core MVP | UAT-015 | BENCH-003 | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-002 | Core MVP | UAT-015 | BENCH-003 | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-003 | Core MVP | UAT-015, UAT-030 | — | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-004 | Core MVP | UAT-015 | BENCH-003 | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-005 | Core MVP | UAT-015, UAT-026 | — | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-006 | Core MVP | UAT-015, UAT-026 | — | — | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-007 | Core MVP | UAT-017 | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| FR-RPT-008 | Conditional V1 | — | — | — | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-RPT-009 | Conditional V1 | — | — | — | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-RPT-010 | Core MVP | UAT-015, UAT-017 | — | SEC-TENANT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-RPT-011 | Later | — | — | — | Integration (API/DB) | Planned coverage gap (deferred Later) |
| FR-RPT-012 | Later | — | — | — | Integration (API/DB) | Planned coverage gap (deferred Later) |
| FR-RPT-013 | Core MVP | UAT-017 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-RPT-014 | Core MVP | UAT-016, UAT-017 | — | SEC-AUTHZ | Integration (API/DB), Frontend/E2E, Governance/Gate | Planned (not implemented) |

### Audit (`FR-AUD-001`–`FR-AUD-012`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-AUD-001 | Core MVP | UAT-018 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-002 | Core MVP | UAT-018, UAT-027 | — | SEC-AUDIT, SEC-PRIV | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-003 | Core MVP | UAT-005, UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| FR-AUD-004 | Core MVP | UAT-018, UAT-029, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-005 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-006 | Core MVP | UAT-018, UAT-020 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-007 | Core MVP | UAT-011, UAT-018 | BENCH-010 | SEC-AUDIT, SEC-PRIV | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| FR-AUD-008 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-009 | Core MVP | UAT-019 | — | SEC-AUTHZ, SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-AUD-010 | Conditional V1 | — | — | SEC-TENANT | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| FR-AUD-011 | Conditional V1 | — | — | SEC-AUTHZ, SEC-PRIV | Integration (API/DB) | Planned coverage gap (Conditional V1) |
| FR-AUD-012 | Conditional V1 | — | — | — | Unit (Backend), Frontend/E2E | Planned coverage gap (Conditional V1) |

### Passport (`FR-PAS-001`–`FR-PAS-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| FR-PAS-001 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-PAS-002 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-PAS-003 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-PAS-004 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-PAS-005 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-PAS-006 | Core MVP | UAT-018, UAT-030 | BENCH-001..003 | — | Integration (API/DB), Numerical Reference | Planned (not implemented) |
| FR-PAS-007 | Core MVP | UAT-017, UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| FR-PAS-008 | Core MVP | UAT-018, UAT-030 | — | SEC-TENANT | Unit (Backend), Integration (API/DB) | Planned (not implemented; JSON export Core MVP, advanced PDF deferred) |
| FR-PAS-009 | Core MVP | UAT-030 | — | SEC-AUDIT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| FR-PAS-010 | Core MVP | UAT-029, UAT-030 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate, Frontend/E2E | Planned (not implemented) |

---

## Non-functional & cross-cutting traceability (146 IDs)

### NFR-SEC (`NFR-SEC-001`–`NFR-SEC-017`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-SEC-001 | Core MVP | UAT-019 | — | SEC-AUTH | Integration (API/DB), Frontend/E2E | Planned (not implemented; includes local-dev auth rejection test) |
| NFR-SEC-002 | Core MVP | UAT-016, UAT-019 | — | SEC-AUTHZ | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-003 | Core MVP | UAT-019 | — | SEC-TENANT | Integration (API/DB) | Planned (not implemented; includes cross-tenant URL test) |
| NFR-SEC-004 | Core MVP | — | — | SEC-DEPS | Integration (API/DB) | Planned coverage gap (infrastructure TLS verification) |
| NFR-SEC-005 | Core MVP | — | — | SEC-DEPS | Integration (API/DB) | Planned coverage gap (hosted storage encryption verification) |
| NFR-SEC-006 | Core MVP | — | — | SEC-DEPS | CI/Static | Planned coverage gap (automated secret-scan CI gate) |
| NFR-SEC-007 | Core MVP | UAT-003 | BENCH-008 | SEC-UPLOAD | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-008 | Core MVP | — | BENCH-008 | SEC-INJECT | Unit (Backend), Integration (API/DB), CI/Static | Planned (not implemented) |
| NFR-SEC-009 | Core MVP | — | BENCH-008 | SEC-INJECT | Frontend/E2E | Planned (not implemented) |
| NFR-SEC-010 | Core MVP | UAT-021 | BENCH-008 | SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-011 | Core MVP | UAT-020 | — | SEC-AUTH | Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-012 | Core MVP | — | — | SEC-DEPS | CI/Static | Planned coverage gap (CI vulnerability scan) |
| NFR-SEC-013 | Core MVP | UAT-021, UAT-022 | BENCH-008 | SEC-AUTHZ, SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-014 | Core MVP | UAT-019 | — | SEC-AUTH | Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-015 | Core MVP | UAT-018, UAT-019 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| NFR-SEC-016 | Conditional V1 | — | — | SEC-AUTH | Integration (API/DB), Frontend/E2E | Planned coverage gap (Conditional V1) |
| NFR-SEC-017 | Core MVP | — | — | SEC-ASSESS | — | Planned coverage gap (pre-public-launch security assessment) |

### NFR-PRV (`NFR-PRV-001`–`NFR-PRV-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-PRV-001 | Core MVP | UAT-028 | — | SEC-PRIV | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-002 | Core MVP | UAT-023 | — | SEC-PRIV | Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-003 | Core MVP | UAT-023 | — | SEC-PRIV | Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-004 | Core MVP | UAT-018, UAT-028 | — | SEC-PRIV, SEC-AUDIT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-005 | Core MVP | UAT-028 | — | SEC-PRIV | Integration (API/DB) | Planned coverage gap (contractual/policy + provider config check) |
| NFR-PRV-006 | Core MVP | UAT-028 | — | SEC-PRIV, SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-007 | Core MVP | UAT-028 | — | SEC-PRIV | Frontend/E2E | Planned coverage gap (disclosure UI check) |
| NFR-PRV-008 | Core MVP | UAT-028 | — | SEC-PRIV | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-009 | Core MVP | UAT-019 | — | SEC-TENANT, SEC-PRIV | Integration (API/DB) | Planned (not implemented) |
| NFR-PRV-010 | Core MVP | — | — | SEC-PRIV, SEC-ASSESS | — | Planned coverage gap (legal/DPA review checklist) |

### NFR-SCL (`NFR-SCL-001`–`NFR-SCL-008`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-SCL-001 | Core MVP | UAT-011 | BENCH-009, BENCH-010 | — | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| NFR-SCL-002 | Core MVP | — | — | — | Integration (API/DB) | Planned coverage gap (migration test on SQLite & PostgreSQL) |
| NFR-SCL-003 | Core MVP | UAT-002, UAT-025 | — | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-SCL-004 | Core MVP | UAT-001, UAT-011 | BENCH-010 | — | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| NFR-SCL-005 | Core MVP | UAT-003 | BENCH-009 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-SCL-006 | Conditional V1 | — | — | — | Worker/Recovery | Planned coverage gap (Conditional V1) |
| NFR-SCL-007 | Conditional V1 | — | — | SEC-TENANT | Integration (API/DB), Worker/Recovery | Planned coverage gap (Conditional V1) |
| NFR-SCL-008 | Conditional V1 | — | — | — | Worker/Recovery | Planned coverage gap (Conditional V1) |

### NFR-ACC (`NFR-ACC-001`–`NFR-ACC-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-ACC-001 | Core MVP | UAT-009 | BENCH-001..007 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| NFR-ACC-002 | Core MVP | UAT-009 | BENCH-001..007 | — | Numerical Reference | Planned (not implemented) |
| NFR-ACC-003 | Core MVP | UAT-014, UAT-015 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-ACC-004 | Core MVP | UAT-009, UAT-010 | BENCH-001 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| NFR-ACC-005 | Core MVP | UAT-010, UAT-026 | — | SEC-AUDIT | Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| NFR-ACC-006 | Core MVP | UAT-004, UAT-026 | — | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-ACC-007 | Core MVP | UAT-018, UAT-030 | BENCH-010 | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| NFR-ACC-008 | Core MVP | UAT-018, UAT-030 | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| NFR-ACC-009 | Core MVP | UAT-010 | BENCH-001, BENCH-009 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| NFR-ACC-010 | Core MVP | UAT-010, UAT-016 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |

### NFR-MNT (`NFR-MNT-001`–`NFR-MNT-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-MNT-001 | Core MVP | — | — | — | CI/Static | Planned coverage gap (architecture/import boundary check) |
| NFR-MNT-002 | Core MVP | UAT-009, UAT-021 | — | SEC-AUTHZ | Unit (Backend), CI/Static | Planned (not implemented) |
| NFR-MNT-003 | Core MVP | — | — | — | CI/Static (Ruff, ESLint/TS) | Planned coverage gap (CI lint gate) |
| NFR-MNT-004 | Core MVP | — | — | — | Unit (Backend), CI/Static (mypy/tsc) | Planned coverage gap (CI type-check gate) |
| NFR-MNT-005 | Core MVP | — | — | — | Unit (Backend) | Planned coverage gap (config validation tests) |
| NFR-MNT-006 | Core MVP | — | — | — | Integration (API/DB), CI/Static | Planned coverage gap (OpenAPI schema tests) |
| NFR-MNT-007 | Core MVP | — | — | SEC-DEPS | CI/Static | Planned coverage gap (lockfile & dep audit) |
| NFR-MNT-008 | Core MVP | — | BENCH-001..010 | — | Unit (Backend), Integration (API/DB), Numerical Reference | Planned coverage gap (CI regression suite) |
| NFR-MNT-009 | Core MVP | — | — | — | CI/Static | Planned coverage gap (ADR documentation review) |
| NFR-MNT-010 | Core MVP | — | — | — | Integration (API/DB) | Planned coverage gap (Alembic up/down migration test) |

### NFR-UX (`NFR-UX-001`–`NFR-UX-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-UX-001 | Core MVP | UAT-001 | — | — | Frontend/E2E | Planned (not implemented) |
| NFR-UX-002 | Core MVP | — | — | — | Frontend/E2E | Planned coverage gap (viewport E2E test) |
| NFR-UX-003 | Core MVP | UAT-005, UAT-024 | — | — | Frontend/E2E | Planned (not implemented) |
| NFR-UX-004 | Core MVP | UAT-003, UAT-022 | — | — | Frontend/E2E | Planned (not implemented) |
| NFR-UX-005 | Core MVP | — | — | — | Frontend/E2E, Accessibility (WCAG) | Planned coverage gap (keyboard navigation E2E) |
| NFR-UX-006 | Core MVP | — | — | — | Accessibility (WCAG) | Planned coverage gap (axe/WCAG 2.2 AA check) |
| NFR-UX-007 | Core MVP | UAT-015 | — | — | Frontend/E2E, Accessibility (WCAG) | Planned (not implemented) |
| NFR-UX-008 | Core MVP | UAT-023, UAT-029 | — | — | Frontend/E2E | Planned (not implemented) |
| NFR-UX-009 | Core MVP | UAT-010, UAT-026 | — | — | Frontend/E2E | Planned (not implemented) |
| NFR-UX-010 | Core MVP | UAT-015 | — | — | Frontend/E2E, Accessibility (WCAG) | Planned coverage gap (inaccessible chart alternative check) |

### Additional quality requirements (`NFR-PER-*`, `NFR-REL-*`, `NFR-OBS-*`, `NFR-DR-*`, `NFR-CST-*`, `NFR-TST-*`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| NFR-PER-001 | Core MVP | — | BENCH-009 | — | Integration (API/DB), Frontend/E2E | Planned coverage gap (latency benchmark harness) |
| NFR-PER-002 | Core MVP | UAT-003 | BENCH-009 | SEC-UPLOAD | Integration (API/DB), Worker/Recovery | Planned (not implemented; includes 100k×100 cap check) |
| NFR-REL-001 | Core MVP | UAT-011, UAT-012, UAT-024 | BENCH-010 | — | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| NFR-REL-002 | Core MVP | — | — | — | Integration (API/DB) | Planned coverage gap (hosted SLA/error-rate monitoring) |
| NFR-OBS-001 | Core MVP | UAT-018 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| NFR-OBS-002 | Core MVP | UAT-020 | — | SEC-PRIV | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| NFR-DR-001 | Core MVP | UAT-025 | BENCH-010 | SEC-DEPS | Worker/Recovery | Planned (not implemented) |
| NFR-CST-001 | Core MVP | UAT-020 | BENCH-009 | — | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| NFR-TST-001 | Core MVP | UAT-001..030 | BENCH-001..010 | SEC-* | Unit (Backend), Integration (API/DB), Numerical Reference, Frontend/E2E | Planned (not implemented) |
| NFR-TST-002 | Core MVP | UAT-001..030 | BENCH-001..010 | SEC-ASSESS | CI/Static | Planned coverage gap (≥80% backend coverage CI gate) |

### AI cross-cutting rules (`AI-001`–`AI-012`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| AI-001 | Core MVP | UAT-014, UAT-015, UAT-022 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| AI-002 | Core MVP | UAT-006, UAT-016 | — | SEC-AUTHZ | Governance/Gate | Planned (not implemented) |
| AI-003 | Core MVP | UAT-002, UAT-008, UAT-029 | BENCH-002 | SEC-AUTHZ | Integration (API/DB) | Planned (not implemented) |
| AI-004 | Core MVP | UAT-004, UAT-007 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| AI-005 | Core MVP | UAT-021, UAT-022 | BENCH-008 | SEC-AUTHZ, SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| AI-006 | Core MVP | UAT-014, UAT-026 | BENCH-003 | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| AI-007 | Core MVP | UAT-010, UAT-015, UAT-026 | — | — | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| AI-008 | Core MVP | UAT-020 | — | — | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| AI-009 | Core MVP | UAT-014, UAT-015 | BENCH-003 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| AI-010 | Core MVP | UAT-021 | BENCH-008 | SEC-AUTHZ, SEC-INJECT | Governance/Gate | Planned (not implemented) |
| AI-011 | Core MVP | UAT-021 | BENCH-008 | SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| AI-012 | Core MVP | UAT-018, UAT-027 | — | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |

### HITL cross-cutting rules (`HITL-001`–`HITL-014`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| HITL-001 | Core MVP | UAT-005, UAT-006, UAT-016, UAT-026 | — | SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| HITL-002 | Core MVP | UAT-019 | — | SEC-AUTH, SEC-AUTHZ | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| HITL-003 | Core MVP | UAT-005, UAT-017, UAT-027 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| HITL-004 | Core MVP | UAT-006, UAT-016 | — | SEC-AUTHZ | Governance/Gate | Planned (not implemented) |
| HITL-005 | Core MVP | UAT-012 | BENCH-010 | — | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| HITL-006 | Core MVP | UAT-013, UAT-027, UAT-029 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| HITL-007 | Core MVP | UAT-018, UAT-030 | — | SEC-AUDIT | Integration (API/DB), Governance/Gate | Planned (not implemented) |
| HITL-008 | Core MVP | UAT-016, UAT-021 | BENCH-008 | SEC-AUTHZ | Governance/Gate | Planned (not implemented) |
| HITL-009 | Core MVP | UAT-011 | BENCH-010 | — | Integration (API/DB), Worker/Recovery | Planned (not implemented) |
| HITL-010 | Core MVP | UAT-006 | — | SEC-AUTHZ | Governance/Gate | Planned (not implemented; explicit timeout test) |
| HITL-011 | Core MVP | UAT-010, UAT-016 | — | SEC-AUTHZ | Governance/Gate | Planned (not implemented) |
| HITL-012 | Core MVP | UAT-002, UAT-008, UAT-029 | BENCH-002 | SEC-AUTHZ | Integration (API/DB) | Planned (not implemented) |
| HITL-013 | Core MVP | UAT-012 | BENCH-010 | — | Integration (API/DB), Governance/Gate | Planned (not implemented; simultaneous decision test) |
| HITL-014 | Core MVP | UAT-010, UAT-016, UAT-030 | — | SEC-AUDIT | Integration (API/DB), Frontend/E2E, Governance/Gate | Planned (not implemented) |

### ANA cross-cutting rules (`ANA-001`–`ANA-015`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| ANA-001 | Core MVP | UAT-009 | BENCH-001..007 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| ANA-002 | Core MVP | UAT-022 | BENCH-008 | — | Unit (Backend), Governance/Gate | Planned (not implemented) |
| ANA-003 | Core MVP | UAT-010, UAT-026 | BENCH-001, BENCH-005, BENCH-006 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| ANA-004 | Core MVP | UAT-010, UAT-026 | — | — | Unit (Backend), Frontend/E2E | Planned (not implemented) |
| ANA-005 | Core MVP | UAT-009, UAT-010 | BENCH-006, BENCH-007 | — | Unit (Backend), Numerical Reference | Planned (not implemented; active when ML enabled) |
| ANA-006 | Core MVP | UAT-009, UAT-018, UAT-030 | BENCH-010 | SEC-AUDIT | Integration (API/DB) | Planned (not implemented) |
| ANA-007 | Core MVP | UAT-018, UAT-030 | BENCH-006, BENCH-007 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented; active when stochastic methods run) |
| ANA-008 | Core MVP | UAT-014 | BENCH-001 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| ANA-009 | Core MVP | UAT-022 | — | — | Unit (Backend), Governance/Gate | Planned (not implemented) |
| ANA-010 | Core MVP | UAT-007, UAT-008 | BENCH-002 | SEC-AUTHZ | Governance/Gate | Planned (not implemented) |
| ANA-011 | Core MVP | UAT-009 | BENCH-001..007 | — | Numerical Reference | Planned (not implemented) |
| ANA-012 | Core MVP | UAT-009 | BENCH-001..008 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| ANA-013 | Core MVP | UAT-009, UAT-010 | BENCH-001 | — | Unit (Backend), Numerical Reference | Planned (not implemented) |
| ANA-014 | Core MVP | UAT-003 | BENCH-009 | SEC-UPLOAD | Unit (Backend), Worker/Recovery | Planned (not implemented) |
| ANA-015 | Core MVP | UAT-021 | BENCH-008 | SEC-INJECT | Unit (Backend), Integration (API/DB) | Planned (not implemented) |

### UI cross-cutting rules (`UI-001`–`UI-020`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| UI-001 | Core MVP | UAT-001 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-002 | Core MVP | — | — | — | Frontend/E2E | Planned coverage gap (desktop/tablet layout E2E) |
| UI-003 | Core MVP | — | — | — | Frontend/E2E, Accessibility (WCAG) | Planned coverage gap (dark theme Core MVP; light theme Later) |
| UI-004 | Core MVP | UAT-001 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-005 | Core MVP | UAT-005, UAT-024 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-006 | Core MVP | UAT-004, UAT-009 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-007 | Core MVP | UAT-005, UAT-026, UAT-027 | — | — | Frontend/E2E, Accessibility (WCAG) | Planned (not implemented) |
| UI-008 | Core MVP | UAT-002 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-009 | Core MVP | UAT-015, UAT-026 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-010 | Core MVP | UAT-015 | BENCH-003 | SEC-INJECT | Frontend/E2E | Planned (not implemented) |
| UI-011 | Core MVP | UAT-010, UAT-026 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-012 | Core MVP | UAT-001 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-013 | Core MVP | UAT-003, UAT-011 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-014 | Core MVP | — | — | — | Frontend/E2E, Accessibility (WCAG) | Planned coverage gap (keyboard interaction E2E) |
| UI-015 | Core MVP | UAT-016, UAT-017, UAT-030 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-016 | Core MVP | UAT-015 | BENCH-003 | — | Frontend/E2E | Planned (not implemented) |
| UI-017 | Core MVP | UAT-023, UAT-029 | — | — | Frontend/E2E | Planned (not implemented) |
| UI-018 | Core MVP | — | — | — | Frontend/E2E | Planned coverage gap (preference persistence E2E) |
| UI-019 | Core MVP | — | — | — | Frontend/E2E | Planned coverage gap (collapsible panel E2E) |
| UI-020 | Core MVP | UAT-015 | — | — | Frontend/E2E, Accessibility (WCAG) | Planned coverage gap (chart table/text alternative check) |

### DEV cross-cutting rules (`DEV-001`–`DEV-010`)
| ID | Release Scope | UAT Scenarios | Benchmark Cases | Security Tests | Unit & Integration Categories | Coverage Status |
|---|---|---|---|---|---|---|
| DEV-001 | Core MVP | — | — | — | CI/Static | Planned coverage gap (PR/task ID reference check) |
| DEV-002 | Core MVP | UAT-001..030 | BENCH-001..010 | SEC-* | Unit (Backend), Integration (API/DB), Frontend/E2E | Planned (not implemented) |
| DEV-003 | Core MVP | UAT-016, UAT-019 | — | SEC-AUTHZ | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| DEV-004 | Core MVP | — | — | SEC-DEPS | CI/Static | Planned coverage gap (dependency review checklist) |
| DEV-005 | Core MVP | — | — | SEC-DEPS | CI/Static | Planned coverage gap (secret-scanning CI check) |
| DEV-006 | Core MVP | — | BENCH-001..010 | — | Unit (Backend), Integration (API/DB) | Planned coverage gap (CI regression suite) |
| DEV-007 | Core MVP | UAT-001..030 | BENCH-001..010 | SEC-ASSESS | CI/Static | Planned (not implemented) |
| DEV-008 | Core MVP | — | — | SEC-ASSESS | CI/Static | Planned coverage gap (PR review & security gate) |
| DEV-009 | Core MVP | UAT-009, UAT-022 | BENCH-001..010 | — | Unit (Backend), Integration (API/DB) | Planned (not implemented) |
| DEV-010 | Core MVP | — | — | — | CI/Static | Planned coverage gap (documentation sync review) |

---

## Summary of planned coverage gaps
- **Total mapped requirements:** 329 (183 `FR-*` + 146 `NFR-*` / cross-cutting); **implemented tests:** 0.
- **Core MVP items without explicit UAT/BENCH IDs (to be given dedicated test cases in Phase 2+):**
  - `FR-USR-003` (identity recovery), `FR-DAT-003` (multi-sheet XLSX selection — noted in [acceptance criteria](ACCEPTANCE_CRITERIA.md) prose), `NFR-SEC-004`/`005`/`006`/`012`/`017`, `NFR-PRV-005`/`007`/`010`, `NFR-SCL-002`, `NFR-MNT-001`/`003`–`010`, `NFR-UX-002`/`005`/`006`/`010`, `NFR-PER-001`, `NFR-REL-002`, `NFR-TST-002`, `UI-002`/`003`/`014`/`018`/`019`/`020`, `DEV-001`/`004`/`005`/`006`/`008`/`010`.
- **Conditional V1 & Later items:** Mapped to planned test categories and marked as planned coverage gaps until their conditional/deferred increments are activated.
