# AnalystFlow AI — Formal Phase 5 Closure Audit Report

> **Audit Date:** `2026-12-29`
> **Evaluated Repository State:** `analystflow-ai-oss` (`main`) at `6618208ea2d390d16311396b0006e69c4f63482c` (+ uncommitted Phase 5.6 acceptance test & closure docs)
> **Baselines Audited:** `REQUIREMENTS_REGISTER.md`, `ACCEPTANCE_CRITERIA.md`, `TRACEABILITY_MATRIX.md`, `MVP_SCOPE.md`, `AI_ORCHESTRATION.md`, `HUMAN_GOVERNANCE.md`, `SECURITY_ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `API_SPECIFICATION.md`
> **Hosted CI Evidence (Owner-Reported — raw Linux stdout logs NOT inspected locally):**
> - Phase 5.1 (`e9aab6e`): `CI #15`, `Success`, `4/4` jobs, `4m 22s` (`2026-12-23`)
> - Phase 5.2 (`367e044`): `CI #16`, `Success`, `4/4` jobs, `5m 12s` (`2026-12-23`)
> - Phase 5.3 (`8a17a2c`): `CI #17`, `Success`, `4/4` jobs, `5m 21s` (`2026-12-28`)
> - Phase 5.4 (`7f9adf4`): `CI #18`, `Success`, `4/4` jobs, `6m 00s` (`2026-12-29`)
> - Phase 5.5 (`6618208`): `CI #19`, `Success`, `4/4` jobs, **`10m 44s`** (`2026-12-29`; hosted Playwright job duration **`6m 32s`** — *longer than prior local `1.4m` run; no retries or failures inferred without inspecting raw logs*).

---

## 1. Executive Closure Verdict

**Verdict: Phase 5 Mock-Validated Core MVP Orchestration & AI Planning Scope Ready for Conditional Closure Sign-Off (Pending Live-Provider & Deferred Workstream Decisions).**

Across Phases `5.1` through `5.6`, the complete governed offline AI & LangGraph orchestration architecture is implemented, integrated end-to-end across FastAPI, Next.js BFF, SQLite migrations `0009`–`0011`, isolated LangGraph SQLite checkpoints, and the `AiAnalystWorkspace` frontend:
- **`269 passed, 1 skipped`** backend tests (**`89.28%`** coverage, `0` SQLite `ResourceWarning`s), **`169/169`** regression tests (`5.0s` profiling SLA intact)
- **`21/21`** Vitest suites (**`98/98`** tests), **`22/22`** live Playwright E2E scenarios (`1.4m` local, `1` worker)
- **`69` OpenAPI paths**, migration head **`0011`**, `pip-audit` & full `npm audit` **`0` vulnerabilities**, `SECRET_SCAN_STATUS=clean`, Ruff & Pyright (`0/0/0`) clean
- **`24`** draft-only AI planning tools, **`0`** default AI execution-enabled tools, **`32`** `Conditional V1` tools strictly disabled, **`\$0.00`** live API spend (`DeterministicMockAIProvider` only).

> **Important Honest Classification:** No Core MVP Phase 5 defect blocks closure under the **offline mock-provider authorization**. However, **live external LLM integration**, **automated crash-restart worker scheduling**, **standalone `GET /objective-versions` historical browsing**, and **OS-level worker isolation** are explicitly NOT implemented yet (detailed honestly in Sections 2 and 3 below — none are reclassified as completed!).

---

## 2. Phase 5 Requirement-by-Requirement Audit Matrix

Classification strictly follows the four authorized categories:
- **Implemented and verified**
- **Partially implemented** *(explicitly notes mock-only or partial scope)*
- **Not implemented**
- **Explicitly deferred by approved scope**

| Requirement ID | Scope | Classification | Evidence & Honest Caveats |
| :--- | :--- | :--- | :--- |
| `FR-PLN-001` | Core MVP (`P0`) | **Partially implemented (mock-validated)** | `ai/planning.py`, `services/ai_planning_service.py`, `AiPlanGenerator`, `test_phase56_integrated_acceptance.py`, `E2E-AI-02`. Deterministic rule-based mock interpreter only; live LLM semantic interpretation not yet authorized/connected. |
| `FR-PLN-002` | Core MVP (`P0`) | **Implemented and verified (mock-validated)** | Ambiguous objectives return `outcome="clarification_required"` with `objective_versions` (`needs_clarification`), zero fabricated plans (`test_ai_planning_phase54.py`, `test_phase56_integrated_acceptance.py`, `E2E-AI-02`). *Caveat: standalone `GET /objective-versions` history endpoint is not implemented.* |
| `FR-PLN-003` | Core MVP (`P0`) | **Implemented and verified** | Dedicated `24`-tool draft-only planning registry (`ai/planning_registry.py`); default execution registry frozen at `0`; `32` `Conditional V1` tools rejected. |
| `FR-PLN-004` | Core MVP (`P0`) | **Implemented and verified (mock-validated)** | Each plan/step carries rationale and assumptions (`AiPlanGenerator`, `test_ai_planning_phase54.py`). Real LLM narrative quality unverified until live provider authorized. |
| `FR-PLN-005` | Core MVP (`P0`) | **Implemented and verified** | Typed versioned plans with DAG cycle rejection, parameter Pydantic validation (`extra="forbid"`), and Gate `G1` binding (`test_analytical_execution_phase411.py`, `test_ai_planning_phase54.py`). |
| `FR-PLN-006` | Core MVP (`P0`) | **Implemented and verified** | Explicit `assumptions` array persisted and rendered inside expandable methodology (`UI-009`). |
| `FR-PLN-007` | Core MVP (`P0`) | **Implemented and verified** | `expected_outputs` array persisted on plan versions and surfaced in UI. |
| `FR-PLN-008` | Core MVP (`P0`) | **Implemented and verified** | Human modification of plan steps/methods/parameters supported via `AnalyticalWorkspace` & manual revision path (`E2E-ANA-03`). |
| `FR-PLN-009` | Core MVP (`P0`) | **Implemented and verified** | Immutable numbered `plan_versions` with RFC 8785 JCS `canonical_hash` binding (`0007`/`0011`, `test_phase56_integrated_acceptance.py`). |
| `FR-PLN-010` | Core MVP (`P0`) | **Implemented and verified** | Feedback revision creates immutable `v2`, supersedes `v1`, requires fresh Gate `G1` approval (`test_phase56_integrated_acceptance.py`, `E2E-AI-02`). |
| `FR-PLN-011` | Conditional V1 (`P1`) | **Explicitly deferred by approved scope** | Ranked alternative methods deferred to Phase 6+. |
| `FR-PLN-012` | Later (`P2`) | **Explicitly deferred by approved scope** | Reusable templates deferred beyond MVP. |
| `FR-WFL-001` | Core MVP (`P0`) | **Implemented and verified** | Durable backend-owned `workflows` instances (`draft` initial state, unique IDs, `thread_id`, `row_version`). |
| `FR-WFL-002` | Core MVP (`P0`) | **Implemented and verified** | Approved plans map into ordered typed `plan_steps` / `workflow_steps` (`0007`, `0010`). |
| `FR-WFL-003` | Core MVP (`P0`) | **Implemented and verified** | Step DAG, immutable `dataset_version_id`, and Gate approval dependencies enforced (`test_analytical_execution_phase411.py`, `test_workflow_orchestration_phase53.py`). |
| `FR-WFL-004` | Core MVP (`P0`) | **Implemented and verified** | Strict registered tool allowlists; zero arbitrary Python/SQL/shell execution (`test_ai_gateway_phase51.py`, `test_ai_planning_phase54.py`). |
| `FR-WFL-005` | Core MVP (`P0`) | **Implemented and verified** | Transactional DB state + isolated `IsolatedSqliteCheckpointer` (`pickle_fallback=False`, strict primitive allowlist; `test_workflow_orchestration_phase53.py`). |
| `FR-WFL-006` | Core MVP (`P0`) | **Partially implemented** | Manual `POST /workflows/{id}/resume` recovers cleanly from persisted checkpoints without duplicate side effects (`test_workflow_orchestration_phase53.py`). **Not implemented:** autonomous background crash-restart daemon/rescheduler (requires worker runtime in Phase 8+). |
| `FR-WFL-007` | Core MVP (`P0`) | **Partially implemented (G1 & G2 verified)** | Deterministic backend pauses enforced for Gates `G1` & `G2` (`test_workflow_orchestration_phase53.py`, `E2E-PRE-01`, `E2E-ANA-01`). Gates **`G3` & `G4`** assigned to **Phase 7**. |
| `FR-WFL-008` | Core MVP (`P0`) | **Implemented and verified** | Bounded `max_retries = 2` enforced on `retry_workflow`, rejecting non-retryable error codes (`test_workflow_orchestration_phase53.py`). |
| `FR-WFL-009` | Core MVP (`P0`) | **Implemented and verified** | Safe workflow & job cancellation (`fencing_token += 1`), honest `cancelling` / `termination_confirmed=false` when running (`test_workflow_orchestration_phase53.py`, `test_phase56_integrated_acceptance.py`, `ai-analyst-ui.test.tsx`). |
| `FR-WFL-010` | Core MVP (`P0`) | **Implemented and verified** | `Idempotency-Key` + `request_fingerprint` + pre-invocation durable `202` claim + optimistic `expected_row_version` CAS (`test_ai_persistence_phase52.py`, `test_ai_planning_phase54.py`, `test_phase56_integrated_acceptance.py`). |
| `FR-WFL-011` | Core MVP (`P0`) | **Implemented and verified** | Structured chronological `audit_events` surfaced via `GET /workflows/{id}/events` and `WorkflowControlPanel` (`E2E-AI-02`). |
| `FR-WFL-012` | Core MVP (`P0`) | **Implemented and verified** | `ai_usage_records` tracks provider/model, call counts, tokens, `BIGINT` micro-USD costs & overruns (`0009`, `AiUsageBudgetCard`). |
| `FR-WFL-013` | Core MVP (`P0`) | **Implemented and verified** | Atomic multi-process budget reservation, unreleased slot gating across all outcomes, safe pause on `AI_BUDGET_EXCEEDED` (`429`; `test_ai_persistence_phase52.py`, `test_workflow_orchestration_phase53.py`). |
| `FR-WFL-014` | Core MVP (`P1`) | **Implemented and verified** | Upstream dataset restoration & plan revision invalidate affected downstream approvals (`E2E-LIF-02`, `E2E-ANA-03`). |
| `FR-WFL-015` / `016` | Later (`P2`) | **Explicitly deferred by approved scope** | Parallel multi-worker execution and dynamic multi-provider routing deferred beyond MVP. |
| `FR-HIT-001`–`013` (G1 & G2) | Core MVP (`P0`) | **Partially implemented (G1 & G2 complete; G3 & G4 Phase 7)** | Full backend + UI lifecycle for Gates `G1` & `G2` verified; Gates `G3` & `G4` remain assigned to Phase 7. |
| `AI-001`–`012` | Core MVP | **Implemented and verified (mock-validated)** | Zero fabricated numbers (results from registered tools only), zero approval bypass, originals immutable, strict schemas, metadata-only audits, defense-in-depth prompt framing. *(AI narratives/uncertainty explanations `AI-006`/`AI-009` awaiting Phase 7 Insights & live LLM review.)* |
| `HITL-001`–`014` | Core MVP | **Implemented and verified** | Backend-enforced gates, exact hash/version binding, idempotent decisions, invalidation on change, zero AI self-approval, zero timeout auto-approval, restart persistence, `pending_gate`/`blocked` badges. |
| `UI-005`–`007`, `009`, `011`–`015`, `017`, `019` | Core MVP | **Implemented and verified** | Verified across `ai-analyst-ui.test.tsx`, `app-shell.test.tsx`, `E2E-AI-01/02`, `E2E-ACC-02`, desktop & `375px` mobile screenshots. |
| Standalone `GET /projects/{id}/objective-versions` | Enhancement / Gap | **Not implemented** | Backend does not expose an independent list endpoint for historical `objective_versions` (returned inline only from `POST` plan/revision). Disclosed honestly in UI & evidence. |
| Live external LLM provider SDK/API | Production requirement | **Not implemented (mock-only authorized)** | `GovernedAIGateway` fails closed for any provider other than `DeterministicMockAIProvider`. Requires separate authorization, DPA/retention review, and API key provisioning. |

---

## 3. Mock-Validated vs. Real-World LLM Capabilities (Honest Distinction)

- **Validated offline (`mock` provider):** Gateway authorization, deny-by-default privacy/PII/secret/path rejection, strict JSON/schema/DAG/tool validation, multi-process micro-USD budget ledger & overrun handling, LangGraph checkpoint persistence & resume, idempotent 3-phase non-locking persistence, G1/G2 approval handoff, deterministic execution, and frontend UX/BFF security.
- **Not yet validated against a live LLM:** Semantic accuracy of arbitrary natural-language objectives, real-world prompt-injection resistance under adversarial model completions, token/latency variance & cost calibration under live pricing, and provider outage/rate-limit behavior.

---

## 4. Phase 5 Architecture Summary

- **Database migrations:** `0008 → 0009` (`budgets`, `ai_usage_records`, `conversations`, `messages`), `0009 → 0010` (`workflow_steps` + `8` additive `workflows` columns; `jobs` unchanged), `0010 → 0011` (`objective_versions` + `3` additive `plan_versions` columns). Persistent local app DB untouched at `0003`.
- **API surface:** `69` OpenAPI paths (`52 → 59 → 69`), all backed by same-origin Next.js BFF routes (`17` new files in Phase 5.5 + `optionalIdempotencyKey` fix).
- **Dependencies:** `langgraph==1.3.6`, `langgraph-checkpoint==4.4.2`, `langgraph-checkpoint-sqlite==3.2.0`, `meteorjson==3.13.0`, unused transitive `sqlite-vec==0.1.9`. Zero frontend deps added in Phase 5.
- **Runtime security:** Isolated SQLite checkpointer (`pickle_fallback=False`), strict canonical JSON middleware, CSRF/origin/no-store BFF, zero raw dataset rows or secrets in prompts/logs/audits.

---

## 5. Deferred Capabilities & Phase 6 Readiness Assessment

| Item | Current State | Assigned Phase |
| :--- | :--- | :--- |
| **`32` `Conditional V1` analytical tools** (`statistics:*`, `regression:*`, `ml:*`, scaling, financial ratios) | Cataloged and disabled | **Phase 6** (requires explicit authorization per tool/library) |
| **Gate `G3`/`G4`, AI insights/narratives, Plotly charts, reports & Analysis Passports** | Results remain `pending_gate`/`blocked` | **Phase 7** |
| **Hosted PostgreSQL + RLS, OIDC/Auth0, object storage, encryption at rest** | Local SQLite + loopback dev auth | **Phases 8–9** |
| **Autonomous background crash-restart rescheduler & OS worker isolation (`SEC-OS-01`)** | Manual checkpoint resume + logical containment | **Phase 8** |
| **Automated cleanup sweeper for `pending_reconciliation` unlinks** | Audit records preserved | **Phase 8** |
| **Live external LLM adapter (DPA, zero-retention, paid API budget)** | Mock provider only | Separate authorization |
| **Standalone `GET /api/v1/projects/{id}/objective-versions` endpoint** | Inline responses only | Future authorized backend increment |
| **Phase A decorative UX enhancements** | Approved in principle; unstarted | Separate workstream (`FRONTEND_EXPERIENCE_WORKSTREAM.md`) |

**Phase 6 Readiness Verdict:** **READY** (pending explicit Product Owner sign-off on Phase 5 closure, manual hosted `CI #20` check if Phase 5.6 is committed, and explicit authorization of which `Conditional V1` tools/dependencies — e.g., `scipy`/`statsmodels`/`scikit-learn` — are enabled for Phase 6). No backend, frontend, migration, or dependency blockers exist inside the approved mock-validated Phase 5 boundary.

*Note on `CI #19` duration:* Total duration `10m 44s` with hosted Playwright job `6m 32s` (vs. local `1.4m`). No failure or retry is inferred because raw Linux stdout logs were not inspected locally; worth monitoring on future hosted runs.

*Note on `CI #20` remediation (`b5b0110`, `2026-12-29`, Option 2):* Owner-inspected hosted logs (`logs_141942838546.zip`) caught a real TOCTOU race in `preprocessing_service.py:create_transformation_proposal` allowing concurrent `DELETE /datasets/{id}` (`200`) and `POST /workflows/{id}/transformations` (`201`). Under Option 2 authorization, **both** confirmed TOCTOU races are now fixed:
1. `preprocessing_service.py` (`create_transformation_proposal`) revalidates authoritative dataset/version/artifact/SHA-256 and `prior.proposal_version` inside `immediate_write_session_scope`.
2. `ai_planning_service.py` (`Tx2b` create & revise) revalidates authoritative dataset/version/artifact/SHA-256, project, and workflow binding via `_revalidate_dataset_version_tx()` inside `immediate_write_session_scope`; on conflict, `Tx2b` rolls back with no plan/version rows and no checkpoint advance while preserving committed `Tx2a` usage accounting and durable `202` idempotency duplicate-invocation blocking.
Verified with `60/60` preprocessing + `60/60` AI planning concurrency runs (`120/120`), **`274 passed, 1 skipped`** (`89.24%` cov), **`174/174` regression** (`5.0s` SLA intact), **`98/98` Vitest**, and **`22/22` Playwright**.
