# Database and entity relationships

> **Approved — Phase 2 technical architecture baseline** · Architecture version: `1.0` *(distinct from application release `V1.0`)* · Approved by: Product Owner · Approval date: 8 December 2026 · Referenced Phase 1 baseline commit: *Phase 1 Product Baseline v1.0* ([PRD](../product/PRD.md), [MVP scope](../product/MVP_SCOPE.md), [requirements register](../product/REQUIREMENTS_REGISTER.md), [acceptance criteria](../product/ACCEPTANCE_CRITERIA.md), [traceability matrix](../product/TRACEABILITY_MATRIX.md)). Implementation and test statuses remain `Not implemented` / `No evidence yet`; provisional decisions and conditional/deferred scopes remain unchanged. See [approval-readiness summary](SYSTEM_ARCHITECTURE.md#approval-readiness-summary).

## Persistence
SQLite locally, PostgreSQL hosted, SQLAlchemy + Alembic. DuckDB is an analytical compute engine, not the system-of-record database. UUID application IDs, UTC timestamps, explicit foreign keys, uniqueness constraints, bounded indexed queries, tenant ownership and versioned migrations. Enforce SQLite foreign keys (`PRAGMA foreign_keys = ON`); test transactions and concurrent claims on both databases. Do not rely on SQLite row-level locks or assume PostgreSQL behaviour matches SQLite. No physical SQL migrations or DDL tables are created during Phase 2.

## Reconciled logical entity inventory
Earlier documentation stated a total of `36` logical entities, whereas the preliminary table listed `35` (`4+2+6+3+5+3+4+3+2+3`). Inspection against architectural responsibilities confirmed one genuinely missing core entity: **`worksheet_selections`** (distinct representation of the selected XLSX sheet metadata between the uploaded original workbook and the parsed working dataset, already required by `FR-DAT-003`, [API specification](API_SPECIFICATION.md), and [storage architecture](STORAGE_ARCHITECTURE.md)). Including `worksheet_selections` reconciles the core logical domain inventory to **36 entities**, kept strictly separate from auxiliary persistence and framework-managed tables below.

| Domain | Logical domain entities (36) | Count | Key relationships and invariants |
|---|---|---:|---|
| Identity | `users`, `workspaces`, `workspace_memberships`, `user_preferences` | 4 | Unique `(issuer, subject)` identity; owner membership; server-scoped preferences; organizational RBAC deferred (`Later`) |
| Projects | `projects`, `objective_versions` | 2 | Workspace owner (`workspace_id` FK); immutable objective versions |
| Data | `datasets`, `worksheet_selections`, `dataset_versions`, `artifacts`, `dataset_profiles`, `transformation_proposals`, `transformation_executions` | 7 | Original workbook artifact (`V0`) distinct from selected sheet (`worksheet_selections`) and parsed dataset (`dataset_versions` `V1+`); parent lineage; immutable bytes; restoration creates revision referencing prior immutable artifact |
| Plans | `analytical_plans`, `plan_versions`, `plan_steps` | 3 | Exact immutable plan version and step dependency DAG; registered tool versions |
| Execution | `workflows`, `workflow_steps`, `jobs`, `job_attempts`, `tool_executions` | 5 | `jobs` and `tool_executions` carry `NOT NULL project_id` and **nullable `workflow_id`** so ingestion, profiling and planning run before a workflow starts; durable lease, fencing token, heartbeat, attempt count and terminal commit checks |
| Governance | `approval_requests`, `approval_decisions`, `approval_invalidations` | 3 | Bind gate, `proposal_version`, canonical SHA-256 hash, dependency refs, `policy_version_id`, authenticated actor and UTC server timestamp; at most one effective terminal decision |
| Evidence | `analytical_results`, `validation_reports`, `validation_checks`, `insights` | 4 | Exact input/execution/output refs; non-waivable critical failures and visible warnings; evidence-linked claims |
| Deliverables | `reports`, `report_versions`, `analysis_passports` | 3 | Immutable report versions; current/superseded/revoked passport referencing exact datasets, plans, executions, results, validations, approvals and SHA-256 hashes |
| Communication | `conversations`, `messages` | 2 | Project-scoped; all message/dataset content treated as untrusted data |
| Operations | `audit_events`, `ai_usage_records`, `budgets` | 3 | Append-oriented audit; reserve/reconcile AI usage transactionally |

### Auxiliary persistence and framework-managed tables (separated from the 36 domain entities)
- **Auxiliary persistence entities (5 proposed):** `creation_intents`, `artifact_references`, `idempotency_records`, `session_revocations`, `approval_policy_versions`.
- **Framework-managed tables:** LangGraph checkpoint storage (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes` or library-managed schema), managed by the checkpointer adapter rather than counted as domain entities.

## Required persistence relationships and invariants
1. **Original workbook artifact:** `datasets` references the immutable `V0` `artifacts` record holding exact uploaded CSV/XLSX bytes and SHA-256 checksum; never overwritten.
2. **Worksheet selection:** `worksheet_selections` links `dataset_id` to selected worksheet name/index, header row rules and parser summary prior to creating parsed tabular `dataset_versions`.
3. **Parsed tabular dataset:** `dataset_versions` (`V1`) stores parsed Parquet artifact reference, schema, row/column counts and link to `worksheet_selection_id` (XLSX) or `V0` `artifact_id` (CSV).
4. **Dataset versions and transformations:** `transformation_proposals` and `transformation_executions` link `parent_dataset_version_id` -> `output_dataset_version_id` (`V2+`) with exact parameters and impact preview; dataset restoration creates a new active `dataset_version` pointing to the prior immutable artifact without mutating history.
5. **Artifact references and creation intents:** `creation_intents` records pending storage writes (`staging` -> `verified` -> `committed` -> `reconciled`) for crash recovery; `artifact_references` tracks active logical owners within a workspace (no cross-tenant deduplication) to prevent premature physical deletion.
6. **Idempotency records:** `idempotency_records` persists `(actor_id, operation, target_id, idempotency_key)` with `request_fingerprint` (canonical SHA-256), HTTP status/response payload and expiration; identical replay returns stored outcome, whereas differing payload returns `409 Conflict`.
7. **Session revocation records:** `session_revocations` stores revoked `session_id` / token `jti` / user-wide `revoked_before` timestamps with expiry so FastAPI rejects revoked tokens immediately regardless of remaining JWT lifetime.
8. **Approval policy versions:** `approval_policy_versions` records versioned materiality and risk classification rules referenced by `approval_requests` and `approval_decisions` for historical auditability.
9. **LangGraph checkpoints:** Checkpointer tables bind `thread_id` to `(workspace_id, project_id, workflow_id)` and `graph_schema_version`; backend authorizes workspace ownership before loading or resuming any thread.
10. **Analysis Passport references:** `analysis_passports` binds `passport_id` to exact `report_version_id`, original and working `dataset_version_id`s, **`plan_version_id`s**, `tool_execution_id`s, `validation_report_id`s, `approval_decision_id`s, input/deliverable SHA-256 hashes and `status` (`current` | `superseded` | `revoked`).

## Pre-workflow job ownership
Ingestion (`FR-DAT-001`–`005`), dataset profiling (`FR-DAT-006`–`008`, `014`) and AI objective/plan generation (`FR-PLN-001`–`007`) execute as durable `jobs` before a `workflow` record exists. Therefore `jobs`, `job_attempts`, and `tool_executions` require non-null `(workspace_id, project_id)` foreign keys and **nullable `workflow_id`**, enforcing strict project/tenant isolation from initial upload onward.

## Transactions and integrity
Approval decisions authorize actor and session revocation status, verify `pending` state, `canonical_hash`, `approval_policy_version_id` and dependency revisions, compare-and-set row version, and atomically record `approval_decisions` + `audit_events` + `idempotency_records` + continuation `jobs` in one DB transaction. Workers claim durable jobs transactionally with fencing tokens and revalidate governance/dependencies at commit. On restoration, preserve prior versions and atomically invalidate affected downstream approvals and current report/passport pointers. Tenant-scoped foreign keys and queries apply everywhere; evaluate PostgreSQL RLS as defense in depth. See [human governance](HUMAN_GOVERNANCE.md), [storage architecture](STORAGE_ARCHITECTURE.md), and [security architecture](SECURITY_ARCHITECTURE.md).
