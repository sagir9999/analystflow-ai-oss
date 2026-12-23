# AnalystFlow AI — Phase 5.1 Implementation Evidence & Phase 5 Architecture Reconciliation

> **Phase:** Phase 5.1 — Governed AI Provider Gateway & Phase 5 Architecture Reconciliation
> **Date:** `2026-12-23`
> **Active Workspace:** `analystflow-ai-oss` (`main`)
> **Base Commit (`HEAD == origin/main`):** `19c3159872514119bdded8a0ef77ce92944d571e`
> **Phase 4 Closure Evidence (Owner-Reported):** `AnalystFlow AI CI #14`, Date `2026-12-23`, Commit `19c3159`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `4m 26s` (raw Linux stdout logs not directly inspected locally).
> **Current Migration Head:** `0008_project_deletion_foundation` (unchanged; persistent local DB untouched at `0003_workspace_project_foundation`).
> **Status:** **CLOSED (`CI #15` Verified on `e9aab6e`).** Product Owner-confirmed `AnalystFlow AI CI #15`: Date `2026-12-23`, Commit `e9aab6e`, Branch `main`, Status `Success`, Jobs `4/4 passed`, Duration `4m 22s` (raw Linux stdout logs not directly inspected locally).

---

## 1. Phase 5 Baseline Reconciliation & Increment Sequence

Reconciled against approved Phase 1/2 baselines without modifying protected documents or expanding Core MVP scope (`docs/product/REQUIREMENTS_REGISTER.md`, `docs/architecture/AI_ORCHESTRATION.md`, `docs/architecture/SECURITY_ARCHITECTURE.md`, `docs/architecture/DATABASE_DESIGN.md`, `docs/architecture/API_SPECIFICATION.md`, `docs/architecture/REPOSITORY_STRUCTURE.md`).

| Increment | Scope Summary | Governing Approved Requirement IDs | Dependencies / Migrations / API Routes Required |
| --- | --- | --- | --- |
| **Phase 5.1 *(this increment)*** | Provider-neutral governed AI gateway foundation (`backend/src/analystflow/ai/`), deterministic mock provider, strict JSON/schema & registered tool-allowlist validation, deny-by-default privacy/secret/path policy, in-memory budgets, instruction/data framing, metadata-only audit sinks | `FR-WFL-004`, `FR-WFL-012`, `FR-WFL-013`, `FR-PLN-005`, `AI-005`, `AI-008`, `AI-010`, `AI-011`, `AI-012`, `NFR-SEC-002`, `NFR-SEC-003`, `NFR-SEC-010`, `NFR-SEC-013`, `NFR-PRV-001`, `NFR-PRV-004`, `NFR-PRV-008`, `NFR-CST-001`, `NFR-OBS-002` | **ZERO** new deps, **ZERO** migrations, **ZERO** new HTTP routes (`52` OpenAPI paths preserved), **ZERO** live external AI calls |
| **Phase 5.2** | Durable AI usage/budgets, conversation/message persistence, and DB-backed `AIBudgetLedger` / `AIAuditSink` | `FR-WFL-012`, `FR-WFL-013`, `FR-AUD-002`, `FR-AUD-006`, `NFR-SCL-004`, `NFR-CST-001`, `NFR-PRV-006`, `NFR-OBS-002` | **Authorization required:** Alembic migration `0009` (`ai_usage_records`, `budgets`, `conversations`, `messages`, `workflow_steps`, `objective_versions` as authorized) + approved `/usage`, `/budgets`, `/conversations` API routes |
| **Phase 5.3** | Durable LangGraph orchestration foundation, SQLite checkpointer, server-generated `thread_id`, `graph_schema_version`, replay-safe node boundaries, DB/checkpoint reconciliation | `FR-WFL-001`–`003`, `FR-WFL-005`, `FR-WFL-006`, `FR-WFL-008`, `FR-WFL-009`, `FR-WFL-010`, `FR-WFL-011`, `NFR-REL-001`, `HITL-009` | **Authorization required:** `langgraph` + `langgraph-checkpoint-sqlite` packages, checkpoint DB isolation, workflow control routes (`start`, `pause`, `resume`, `cancel`, `retry`, `steps`, `events`, `progress`, `jobs`, `POST /jobs/{id}/cancel`) |
| **Phase 5.4** | AI-assisted analytical planning & objective interpretation (`mock` default; separately authorized live adapter optional) | `FR-PLN-001`, `FR-PLN-002`, `FR-PLN-003`–`010`, `AI-001`–`004`, `AI-006`, `AI-007`, `AI-009`, `FR-HIT-001`–`013` | **Authorization required:** Approved AI-enabled tool subset promotion (currently `0`), optional provider SDK/adapter & explicit paid-API approval |
| **Phase 5.5** | Recovery, bounded automatic retries (`2` max), safe cancellation & budget-pause resumption hardening | `FR-WFL-006`, `FR-WFL-008`, `FR-WFL-009`, `FR-WFL-013`, `FR-HIT-011`, `NFR-REL-001`, `UAT-020` | Reuses Phase 5.2–5.3 durable runtime; no bypass of G1–G4 |
| **Phase 5.6** | AI Analyst collapsible frontend panel, conversations, usage/budgets UI, workflow control & recovery views | `UI-005`, `UI-006`, `UI-013`, `UI-015`, `UI-019`, `FR-PLN-001`, `FR-PLN-002`, `FR-WFL-006`–`013` | BFF integration for approved Phase 5 APIs; zero frontend numerical/approval authority |

Approved deferrals remain unchanged:
- **Phase 6:** `32` `Conditional V1` tools (`statistics:*`, `regression:*`, `ml:*`, scaling, financial ratios, etc.) remain strictly disabled.
- **Phase 7:** Gate `G3`/`G4` insights, interactive Plotly charts, reports, and Analysis Passports (`FR-PAS-001`–`010`).
- **Phases 8–9:** Hosted PostgreSQL + RLS, OIDC/Auth0, object storage, encryption at rest, OS worker isolation (`SEC-OS-01`), backup/restore drills, automated cleanup sweeper.
- **Separate workstream:** Decorative Phase A UX enhancements (`FRONTEND_EXPERIENCE_WORKSTREAM.md`).

---

## 2. Dependency, Migration & API Authorization Gate (`Phase 5.2+`)

No package, lockfile, migration, or HTTP route was introduced in Phase 5.1. Before implementing Phase 5.2+, explicit Product Owner authorization is requested for:

| Item | Proposed Change | Alternative | Security & Resource Impact |
| --- | --- | --- | --- |
| **`langgraph` + `langgraph-checkpoint-sqlite`** *(Phase 5.3)* | Add pinned LangGraph runtime & SQLite checkpointer in `backend/pyproject.toml` + `uv.lock` | Hand-rolled state machine (deviates from approved `AI_ORCHESTRATION.md` baseline) | Lightweight pure-Python/SQLite; checkpointer DB must remain isolated from authoritative transactional DB; strict `graph_schema_version` checks |
| **Alembic migration `0009`** *(Phase 5.2)* | Add `ai_usage_records`, `budgets`, `conversations`, `messages` (+ `workflow_steps`/`objective_versions` if needed) | Keep in-memory Phase 5.1 ledger (non-durable; cannot satisfy `FR-WFL-012`/`013` or `NFR-SCL-004` across restarts) | Additive tables with tenant/project FKs and `ON DELETE RESTRICT`; persistent local DB remains untouched unless explicitly migrated |
| **Approved Phase 5 HTTP routes** *(Phases 5.2–5.3)* | Conversations (`5` ops), workflow control/monitoring (`start`, `pause`, `resume`, `cancel`, `retry`, `steps`, `events`, `progress`, `jobs`, `cancel`), usage/budgets (`4` ops), `system/capabilities` (`1` op) | Internal-only services | All mutations require ownership checks, CSRF (via BFF), `Idempotency-Key`, and strict OpenAPI snapshot parity |
| **Live external LLM provider SDK / credentials** *(optional Phase 5.4+)* | `openai` SDK (or reviewed `httpx` adapter) + explicit `allow_live_external_calls` gate + DPA/zero-retention legal review (`NFR-PRV-005`/`007`/`010`) | Remain in `mock` mode for local dev and CI | Paid API spend risk (capped by `$10/mo` dev, `$0.25/project`); strict privacy gateway remains deny-by-default; requires separate Product Owner sign-off |

---

## 3. Phase 5.1 Implementation Inventory

Approved package layout (`docs/architecture/REPOSITORY_STRUCTURE.md` → `backend/src/analystflow/ai/{providers,prompts,schemas}/`; `graph/` intentionally omitted until Phase 5.3):

- **`backend/src/analystflow/core/errors.py`** *(modified)* — Added sanitized `AppError` subclasses:
  - `AIBudgetExceededError` (`429`, `AI_BUDGET_EXCEEDED`, `retryable=False`)
  - `AIPrivacyPolicyDeniedError` (`403`, `AI_PRIVACY_POLICY_DENIED`, `retryable=False`)
  - `AIProviderNotAuthorizedError` (`403`, `AI_PROVIDER_NOT_AUTHORIZED`, `retryable=False`)
  - `AIProviderTimeoutError` (`504`, `AI_PROVIDER_TIMEOUT`, `retryable=True`)
  - `AIProviderError` (`502`, `AI_PROVIDER_ERROR`, `retryable=False`)
  - `AIOutputValidationError` (`422`, `AI_OUTPUT_VALIDATION_FAILED`, `retryable=False`)
- **`backend/src/analystflow/ai/schemas/contracts.py`** — Strict frozen `pydantic` (`extra="forbid"`) contracts: `DataClassification` (`public`, `internal`, `confidential`, `highly_sensitive`), `AIPurpose`, `PayloadKind`, `AIContextItem`, `AIModelConfig` (derives from `Settings` without exposing `ai_api_key`), `AIBudgetLimits`, `TokenUsage`, `AIGatewayRequest`, `FramedPromptEnvelope`, `ProviderInvocationResult`, `StructuredToolProposal`, `StructuredPlanDraft`, `AIAuditRecord` (metadata-only), `AIGatewayResponse`.
- **`backend/src/analystflow/ai/prompts/framing.py`** — `PROMPT_ENVELOPE_VERSION="ai-envelope-v1"`: prepends immutable `SYSTEM GOVERNANCE BOUNDARY` preamble, isolates untrusted blocks, strips ASCII control characters, neutralizes `</untrusted_data>`/`<system>` breakout tags, deterministic upper-bound token estimation. Explicitly treated as **defense-in-depth**, not a complete prompt-injection prevention mechanism.
- **`backend/src/analystflow/ai/privacy.py`** — `PRIVACY_POLICY_VERSION="privacy-gateway-v1"`: deny-by-default policy blocking `RAW_DATASET_ROWS`, `CREDENTIALS_OR_SECRETS`, `UNCLASSIFIED`, `HIGHLY_SENSITIVE` unconditionally; `CONFIDENTIAL` and `contains_pii_flag=True` by default; small-group aggregates (`0 < count < 5`); secret/credential patterns (`sk-*`, `AIza*`, `ghp_*`, `AKIA*`, Bearer tokens, PEM private keys, key-value secret assignments, `.env`); host/storage paths (`C:\*`, UNC, `/home/`, `/Users/`, `/etc/`, `%LOCALAPPDATA%`, `workspaces/<id>/datasets/`, `s3://`, `file://`); CSV-like and JSON-array raw row dumps; unflagged email/SSN patterns (defense-in-depth regardless of caller-supplied `classification="public"`); plus `sanitize_error_detail()`.
- **`backend/src/analystflow/ai/budgets.py`** — `AIBudgetLedger` port + thread-safe `InMemoryAIBudgetLedger` enforcing `max_request_bytes`, `max_concurrent_calls` (`_held_slots`), `max_calls_per_workflow` (`30`), `max_input_tokens_per_workflow` (`150,000`), `max_output_tokens_per_workflow` (`30,000`), `per_project_budget_usd` (`$0.25`), and `monthly_budget_usd` (`$10.00`). Timeout/ambiguous failures retain reservations conservatively (`retain_reservation_on_unknown=True`) **and hold the concurrency slot (`release_concurrency_slot=False`) until the background worker actually terminates via `future.add_done_callback(...)`**, preventing overlapping timed-out invocations.
- **`backend/src/analystflow/ai/providers/base.py`** — `AIProviderPort` + offline `DeterministicMockAIProvider` (zero network!) + fail-closed `build_ai_provider()` rejecting `ai_provider != "mock"` and `allow_live_external_calls=True`.
- **`backend/src/analystflow/ai/audit.py`** — `AIAuditSink` port, `InMemoryAIAuditSink`, `StructuredLogAIAuditSink` (metadata-only structured console JSON), `CompositeAIAuditSink`.
- **`backend/src/analystflow/ai/gateway.py`** — `GovernedAIGateway` enforces fail-closed constructor checks (`model_config.provider == "mock"`, `not allow_live_external_calls`, `isinstance(provider, DeterministicMockAIProvider)`, `provider.is_mock`, `provider.provider_name == "mock"`) so neither env settings nor direct construction nor spoofed adapters can bypass the mock-only restriction. `invoke_structured()` runs the 9-step order (authorization → provider check → privacy → framing → atomic budget reserve → bounded-timeout call with zero auto-retries → conservative reconciliation + deferred slot release on timeout → strict JSON/Pydantic/no-code/SQL/tool-registry validation → metadata-only audit). Default `build_default_analytical_registry()` remains frozen with **`0` AI-enabled tools**; all `32` `Conditional V1` tools remain blocked.
- **`backend/tests/test_ai_gateway_phase51.py`** — `14` test functions expanding to **`36` deterministic test cases (`30` marked `regression`)** covering mock determinism, zero outbound network calls (`socket`/`httpx` guard), prompt framing, malformed/code/SQL/tool-registry output rejection, privacy denials (including caller-downgraded `public` JSON rows/emails/SSNs), authz/tenant isolation, direct-constructor/spoofed-provider blocking, trusted pricing immunity (`extra="forbid"`), all budget dimensions, concurrency thread safety, timed-out concurrency slot retention until worker exit, conservative timeout/error accounting, and secret/path redaction in errors/logs/audits.

---

## 4. Governance & Security Invariants Preserved

- Zero live external AI calls, zero paid API usage, zero dataset row transmission.
- Default `build_default_analytical_registry()` remains frozen with **`0` AI-enabled tools**.
- All `32` `Conditional V1` tools remain disabled and rejected unconditionally.
- Arbitrary Python, SQL, shell execution, and extra unvalidated JSON fields are rejected.
- AI output carries an explicit non-authoritative governance notice; cannot mutate datasets, grant permissions, or bypass Gates `G1`–`G4`.
- OpenAPI snapshot remains unchanged at **`52` paths**.
- Protected baselines (`docs/product/`, `docs/architecture/`, `docs/development/`, `docs/decisions/`), `AGENTS.md`, license files, `.github/workflows/ci.yml`, `FRONTEND_EXPERIENCE_WORKSTREAM.md`, private archive `analystflow-ai`, and persistent local DB (`0003`) are untouched.

---

## 5. Validation Evidence

All resource-intensive checks executed sequentially:

| Gate | Command / Scope | Observed Result |
| --- | --- | --- |
| Backend lock & deps | `uv lock --check`, `uv pip check` | Passed (`68` packages resolved, all compatible) |
| Backend lint & format | `ruff check src tests alembic`, `ruff format --check src tests alembic` | Passed (`135` files formatted) |
| Backend typecheck | `pyright` | Passed (`0 errors, 0 warnings, 0 informations`) |
| Secret scan | `python scripts/check_secrets.py` | `SECRET_SCAN_STATUS=clean` |
| OpenAPI parity | `python scripts/export_openapi.py --check` | `OPENAPI_CONTRACT_PARITY=ok paths=52` |
| Backend security audit | `uv run pip-audit` | `No known vulnerabilities found` |
| Backend full pytest + cov (fresh final run) | `pytest -m "not e2e" --cov=src/analystflow --cov-report=term-missing` | **`247 passed, 1 skipped, 1 warning`** (**`90.14%`** coverage, **`0` SQLite `ResourceWarning`s**, `1` upstream Starlette `httpx2` warning, `2m 33s`) |
| Backend regression suite (fresh final run) | `pytest -m "regression and not e2e" -q` | **`147 passed`**, `1` warning (upstream Starlette `httpx2` only), **`0` SQLite `ResourceWarning`s** |
| Frontend & E2E (preserved, zero frontend code changes) | `typecheck`, `lint`, `vitest`, `npm audit`, `next build`, `test:e2e` | Passed — `typecheck`/`lint`/`next build` green, Vitest **`19/19` (`83/83`)**, `npm audit` **`0` vulnerabilities**, Playwright **`20/20` (`52.3s`, `1` worker)** |

---

## 6. Remaining Limitations (Honest Disclosure)

- **Non-durable Phase 5.1 ledger & audit sink (NOT restart-safe):** `InMemoryAIBudgetLedger` and `InMemoryAIAuditSink` do not persist across process restarts or multiple worker processes; Phase 5.2 adds transactional DB-backed `ai_usage_records`, `budgets`, and `audit_events` integration after Alembic migration `0009` authorization.
- **No LangGraph orchestration, live AI provider adapter, or OS-level isolation yet:** Intentionally deferred until Phase 5.3+ / Phase 8 authorization; `ai_provider` remains restricted to `DeterministicMockAIProvider` in `mock` mode.
- **Cooperative thread timeout:** Python threads cannot forcibly terminate an arbitrary blocking native call; `DeterministicMockAIProvider` sleeps cooperatively, `ThreadPoolExecutor.shutdown(wait=False, cancel_futures=True)` avoids blocking the caller, and the concurrency slot remains held until `future.add_done_callback(...)` observes worker termination.
- **Prompt framing is defense-in-depth only:** Delimiter fencing and instruction/data separation do **not** provide complete prompt-injection prevention. Authoritative safety relies on strict JSON/schema validation, registered tool allowlists, deny-by-default privacy rules, authorization, and mandatory human Gates `G1`–`G4`.
- **Heuristic secret/PII/raw-row detectors are defense-in-depth only:** Primary enforcement remains strict `PayloadKind` + `DataClassification` deny-by-default rules (`NFR-PRV-008`).
- **CI #14 raw Linux stdout logs:** Overall pass (`4/4` jobs, `4m 26s`) recorded as owner-reported; individual Linux logs were not inspected locally.
