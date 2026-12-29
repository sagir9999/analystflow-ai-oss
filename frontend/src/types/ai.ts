/**
 * Typed frontend contracts aligned strictly with Phase 5.2, Phase 5.3, and Phase 5.4
 * OpenAPI schemas (`contracts/openapi.foundation.json`).
 */

export type ConversationStatus = "active" | "closed";

export type MessageRole = "user" | "assistant" | "system";

export type MessageTrustLevel = "untrusted" | "system_notice";

export type DataClassification = "public" | "internal" | "confidential" | "restricted";

export type BudgetScopeType = "workspace_monthly" | "project";

export type BudgetStatus = "active" | "exhausted" | "suspended";

export type UsageScopeType = "workspace" | "project" | "workflow";

export type WorkflowLifecycleStatus =
  | "draft"
  | "queued"
  | "running"
  | "awaiting_approval"
  | "awaiting_clarification"
  | "revision_required"
  | "rejected"
  | "validation_failed"
  | "paused"
  | "failed"
  | "cancelling"
  | "cancelled"
  | "completed"
  | "published";

export type WorkflowLifecycleStage =
  | "ingestion_profiling"
  | "planning_g1"
  | "preparation_g2"
  | "execution_g3"
  | "reporting_g4"
  | "publication_passport";

export type WorkflowStepStatus =
  | "pending"
  | "queued"
  | "running"
  | "interrupted"
  | "succeeded"
  | "failed"
  | "skipped"
  | "cancelled";

export interface ConversationCreateRequest {
  readonly title: string;
  readonly workflow_id?: string | null;
}

export interface ConversationResponse {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly created_by_user_id: string;
  readonly title: string;
  readonly status: ConversationStatus;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface ConversationListResponse {
  readonly items: readonly ConversationResponse[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface MessageCreateRequest {
  readonly content: string;
  readonly expected_row_version: number;
  readonly classification?: DataClassification;
  readonly contains_pii_flag?: boolean;
}

export interface MessageResponse {
  readonly id: string;
  readonly conversation_id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly actor_user_id: string | null;
  readonly ai_usage_record_id: string | null;
  readonly role: MessageRole;
  readonly sequence_number: number;
  readonly content: string;
  readonly classification: string;
  readonly contains_pii_flag: boolean;
  readonly trust_level: MessageTrustLevel;
  readonly provider?: string | null;
  readonly model?: string | null;
  readonly is_mock?: boolean;
  readonly governance_notice?: string | null;
  readonly created_at: string;
}

export interface MessageListResponse {
  readonly items: readonly MessageResponse[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface MessageUsageRead {
  readonly usage_record_id: string;
  readonly outcome: string;
  readonly provider: string;
  readonly model: string;
  readonly is_mock: boolean;
  readonly input_tokens: number;
  readonly output_tokens: number;
  readonly reserved_usd: string;
  readonly actual_usd: string;
  readonly overrun_usd: string;
  readonly usage_estimated: boolean;
  readonly slot_released: boolean;
  readonly workspace_budget_status: string;
  readonly project_budget_status: string;
}

export interface MessageSubmissionResponse {
  readonly conversation: ConversationResponse;
  readonly user_message: MessageResponse;
  readonly assistant_message: MessageResponse | null;
  readonly reply_persistence_error?: string | null;
  readonly usage: MessageUsageRead;
}

export interface BudgetResponse {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string | null;
  readonly scope_type: BudgetScopeType;
  readonly period_key: string;
  readonly limit_usd: string;
  readonly spent_usd: string;
  readonly reserved_usd: string;
  readonly remaining_usd: string;
  readonly max_calls_per_workflow: number;
  readonly max_input_tokens_per_workflow: number;
  readonly max_output_tokens_per_workflow: number;
  readonly max_concurrent_calls: number;
  readonly status: BudgetStatus;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface BudgetListResponse {
  readonly items: readonly BudgetResponse[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface UsageBreakdownItem {
  readonly key: string;
  readonly calls: number;
  readonly input_tokens: number;
  readonly output_tokens: number;
  readonly actual_usd: string;
  readonly overrun_usd: string;
}

export interface UsageSummaryResponse {
  readonly scope_type: UsageScopeType;
  readonly scope_id: string;
  readonly period_key: string | null;
  readonly total_calls: number;
  readonly allowed_calls: number;
  readonly denied_calls: number;
  readonly unreleased_slots: number;
  readonly reserved_usd: string;
  readonly spent_usd: string;
  readonly overrun_usd: string;
  readonly total_input_tokens: number;
  readonly total_output_tokens: number;
  readonly by_outcome: readonly UsageBreakdownItem[];
  readonly by_purpose: readonly UsageBreakdownItem[];
  readonly by_model: readonly UsageBreakdownItem[];
}

export interface WorkflowStartRequest {
  readonly expected_row_version: number;
  readonly dataset_version_id?: string | null;
  readonly plan_version_id?: string | null;
  readonly transformation_proposal_id?: string | null;
}

export interface WorkflowPauseRequest {
  readonly expected_row_version: number;
  readonly reason?: string;
}

export interface WorkflowResumeRequest {
  readonly expected_row_version: number;
  readonly approval_decision_id?: string | null;
  readonly expected_canonical_hash?: string | null;
}

export interface WorkflowCancelRequest {
  readonly expected_row_version: number;
  readonly reason?: string;
}

export interface WorkflowRetryRequest {
  readonly expected_row_version: number;
}

export interface WorkflowControlResponse {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly created_by_user_id: string;
  readonly status: WorkflowLifecycleStatus;
  readonly stage: WorkflowLifecycleStage;
  readonly thread_id: string | null;
  readonly lineage_id: string | null;
  readonly graph_schema_version: string | null;
  readonly retry_count: number;
  readonly max_retries: number;
  readonly pause_reason: string | null;
  readonly last_error_code: string | null;
  readonly cancel_requested_at: string | null;
  readonly active_job_id?: string | null;
  readonly running_jobs_remaining?: number;
  readonly note?: string | null;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface WorkflowStepResponse {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string;
  readonly step_key: string;
  readonly node_name: string;
  readonly sequence_number: number;
  readonly status: WorkflowStepStatus;
  readonly job_id: string | null;
  readonly approval_request_id: string | null;
  readonly attempt_count: number;
  readonly error_code: string | null;
  readonly error_detail: string | null;
  readonly started_at: string | null;
  readonly completed_at: string | null;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface WorkflowStepListResponse {
  readonly items: readonly WorkflowStepResponse[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface WorkflowEventResponse {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly actor_user_id: string;
  readonly event_type: string;
  readonly entity_type: string;
  readonly entity_id: string;
  readonly summary: string;
  readonly details: Record<string, unknown>;
  readonly created_at: string;
}

export interface WorkflowEventListResponse {
  readonly items: readonly WorkflowEventResponse[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface WorkflowProgressResponse {
  readonly workflow_id: string;
  readonly status: WorkflowLifecycleStatus;
  readonly stage: WorkflowLifecycleStage;
  readonly graph_schema_version: string | null;
  readonly total_steps: number;
  readonly pending_steps: number;
  readonly interrupted_steps: number;
  readonly running_steps: number;
  readonly succeeded_steps: number;
  readonly failed_steps: number;
  readonly cancelled_steps: number;
  readonly queued_jobs: number;
  readonly running_jobs: number;
  readonly succeeded_jobs: number;
  readonly failed_jobs: number;
  readonly cancelled_jobs: number;
  readonly retry_count: number;
  readonly max_retries: number;
  readonly updated_at: string;
}

export interface WorkflowJobItemResponse {
  readonly id: string;
  readonly job_type: string;
  readonly status: string;
  readonly fencing_token: number;
  readonly attempt_count: number;
  readonly max_attempts: number;
  readonly dataset_version_id: string | null;
  readonly error_code: string | null;
  readonly error_detail: string | null;
  readonly row_version: number;
  readonly created_at: string;
  readonly started_at: string | null;
  readonly completed_at: string | null;
  readonly updated_at: string;
}

export interface WorkflowJobListResponse {
  readonly items: readonly WorkflowJobItemResponse[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface JobCancelRequest {
  readonly expected_row_version: number;
  readonly reason?: string;
}

export interface JobCancelResponse {
  readonly job_id: string;
  readonly workflow_id: string | null;
  readonly status: string;
  readonly fencing_token: number;
  readonly row_version: number;
  readonly termination_confirmed: boolean;
  readonly detail: string;
}
