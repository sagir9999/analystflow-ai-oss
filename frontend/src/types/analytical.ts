/**
 * Typed frontend contracts aligned strictly with Phase 4.11 backend
 * `domain/analytical_plans.py` and `contracts/openapi.foundation.json`.
 */

export type AnalyticalPlanStatus =
  | "draft"
  | "pending_review"
  | "approved"
  | "rejected"
  | "revision_required"
  | "executing"
  | "completed"
  | "failed"
  | "cancelled";

export type PlanVersionStatus =
  | "draft"
  | "pending_review"
  | "approved"
  | "rejected"
  | "revision_required"
  | "superseded"
  | "invalidated"
  | "executing"
  | "completed"
  | "failed";

export type ToolExecutionStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";

export type ResultGovernanceStatus = "pending_gate" | "blocked";

export interface AnalyticalToolRead {
  readonly tool_id: string;
  readonly namespace: string;
  readonly version: string;
  readonly release_scope: string;
  readonly materiality_tier: string;
  readonly available_for_manual_plans: boolean;
  readonly enabled_for_ai_agents: boolean;
  readonly description: string;
}

export interface AnalyticalToolListResponse {
  readonly items: readonly AnalyticalToolRead[];
  readonly core_mvp_manual_count: number;
  readonly conditional_v1_disabled_count: number;
  readonly ai_enabled_count: number;
}

export interface AnalyticalToolSchemaRead {
  readonly tool_id: string;
  readonly version: string;
  readonly available_for_manual_plans: boolean;
  readonly enabled_for_ai_agents: boolean;
  readonly parameters_schema: Record<string, unknown> | null;
}

export interface PlanStepInput {
  readonly step_key: string;
  readonly tool_id: string;
  readonly parameters: Record<string, unknown>;
  readonly depends_on_step_keys: readonly string[];
  readonly rationale?: string | null;
}

export type PlanSourceMode = "manual" | "ai_assisted";

export type PlanCreationOutcome = "draft_created" | "clarification_required";

export type ObjectiveVersionStatus = "confirmed" | "needs_clarification";

export interface ObjectiveVersionRead {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly created_by_user_id: string;
  readonly version_number: number;
  readonly objective_text: string;
  readonly status: ObjectiveVersionStatus;
  readonly missing_information: readonly string[];
  readonly source_mode: PlanSourceMode;
  readonly ai_usage_record_id: string | null;
  readonly canonical_hash: string;
  readonly created_at: string;
}

export interface AnalyticalPlanCreateRequest {
  readonly workflow_id: string;
  readonly dataset_version_id: string;
  readonly title: string;
  readonly objective?: string | null;
  readonly assumptions: readonly string[];
  readonly expected_outputs: readonly string[];
  readonly rationale?: string | null;
  readonly mode?: PlanSourceMode;
  readonly steps: readonly PlanStepInput[];
}

export interface AnalyticalPlanRevisionRequest {
  readonly expected_row_version: number;
  readonly dataset_version_id: string;
  readonly assumptions: readonly string[];
  readonly expected_outputs: readonly string[];
  readonly rationale?: string | null;
  readonly objective?: string | null;
  readonly feedback?: string | null;
  readonly mode?: PlanSourceMode;
  readonly steps: readonly PlanStepInput[];
}

export interface PlanStepRead {
  readonly id: string;
  readonly plan_version_id: string;
  readonly step_key: string;
  readonly step_order: number;
  readonly tool_id: string;
  readonly tool_version: string;
  readonly parameters: Record<string, unknown>;
  readonly depends_on_step_keys: readonly string[];
  readonly rationale: string | null;
  readonly created_at: string;
}

export interface PlanVersionRead {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string;
  readonly analytical_plan_id: string;
  readonly dataset_version_id: string;
  readonly dataset_sha256: string;
  readonly policy_version_id: string;
  readonly created_by_user_id: string;
  readonly version_number: number;
  readonly supersedes_plan_version_id: string | null;
  readonly assumptions: readonly string[];
  readonly expected_outputs: readonly string[];
  readonly rationale: string | null;
  readonly canonical_schema_version: string;
  readonly canonical_hash: string;
  readonly status: PlanVersionStatus;
  readonly source_mode?: PlanSourceMode;
  readonly objective_version_id?: string | null;
  readonly ai_usage_record_id?: string | null;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface AnalyticalPlanRead {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string;
  readonly created_by_user_id: string;
  readonly title: string;
  readonly objective: string | null;
  readonly active_plan_version_id: string | null;
  readonly status: AnalyticalPlanStatus;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface AnalyticalPlanDetailRead {
  readonly plan: AnalyticalPlanRead;
  readonly active_version: PlanVersionRead | null;
  readonly steps: readonly PlanStepRead[];
  readonly outcome?: PlanCreationOutcome;
  readonly objective_version?: ObjectiveVersionRead | null;
  readonly ai_usage_record_id?: string | null;
  readonly governance_notice?: string | null;
  readonly missing_information?: readonly string[];
}

export interface AnalyticalPlanClarificationResponse {
  readonly outcome: "clarification_required";
  readonly workflow_id: string;
  readonly workflow_status: string;
  readonly dataset_version_id: string;
  readonly objective_version: ObjectiveVersionRead;
  readonly missing_information: readonly string[];
  readonly summary: string;
  readonly ai_usage_record_id: string;
  readonly is_mock?: boolean;
  readonly governance_notice?: string;
}

export type AnalyticalPlanCreateResponse =
  | AnalyticalPlanDetailRead
  | AnalyticalPlanClarificationResponse;

export type AnalyticalPlanRevisionResponse =
  | PlanVersionRead
  | AnalyticalPlanClarificationResponse;

export interface AnalyticalPlanListResponse {
  readonly items: readonly AnalyticalPlanRead[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface PlanVersionListResponse {
  readonly items: readonly PlanVersionRead[];
}

export interface PlanStepListResponse {
  readonly items: readonly PlanStepRead[];
}

export interface ToolExecutionRead {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly job_id: string;
  readonly plan_version_id: string;
  readonly plan_step_id: string;
  readonly dataset_version_id: string;
  readonly approval_request_id: string;
  readonly created_by_user_id: string;
  readonly tool_id: string;
  readonly tool_version: string;
  readonly parameters: Record<string, unknown>;
  readonly status: ToolExecutionStatus;
  readonly fencing_token: number;
  readonly error_code: string | null;
  readonly error_detail: string | null;
  readonly created_at: string;
  readonly started_at: string | null;
  readonly completed_at: string | null;
}

export interface ToolExecutionListResponse {
  readonly items: readonly ToolExecutionRead[];
}

export interface AnalyticalResultWarning {
  readonly code?: string;
  readonly message?: string;
  readonly non_dismissible?: boolean;
}

export interface AnalyticalUndefinedExplanation {
  readonly metric_name?: string;
  readonly reason?: string;
}

export interface AnalyticalResultRead {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly tool_execution_id: string;
  readonly plan_version_id: string;
  readonly dataset_version_id: string;
  readonly dataset_sha256: string;
  readonly tool_id: string;
  readonly tool_version: string;
  readonly method_name: string;
  readonly valid_sample_count: number;
  readonly values: Record<string, unknown>;
  readonly units: Record<string, string>;
  readonly undefined_explanations: readonly AnalyticalUndefinedExplanation[];
  readonly warnings: readonly AnalyticalResultWarning[];
  readonly reproducibility: Record<string, unknown>;
  readonly governance_status: ResultGovernanceStatus;
  readonly result_sha256: string;
  readonly interpretation_disclaimer: string;
  readonly created_at: string;
}

export interface AnalyticalResultListResponse {
  readonly items: readonly AnalyticalResultRead[];
}

export interface AnalyticalResultMethodologyRead {
  readonly result_id: string;
  readonly tool_id: string;
  readonly tool_version: string;
  readonly method_name: string;
  readonly governance_status: ResultGovernanceStatus;
  readonly dataset_version_id: string;
  readonly dataset_sha256: string;
  readonly plan_version_id: string;
  readonly assumptions: readonly string[];
  readonly warnings: readonly AnalyticalResultWarning[];
  readonly undefined_explanations: readonly AnalyticalUndefinedExplanation[];
  readonly reproducibility: Record<string, unknown>;
  readonly interpretation_disclaimer: string;
  readonly limitations: readonly string[];
}

export interface ValidationReportRead {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly tool_execution_id: string;
  readonly analytical_result_id: string;
  readonly has_critical_failure: boolean;
  readonly summary: Record<string, unknown>;
  readonly created_at: string;
}

export interface ValidationReportListResponse {
  readonly items: readonly ValidationReportRead[];
}

export interface ValidationCheckRead {
  readonly id: string;
  readonly validation_report_id: string;
  readonly check_code: string;
  readonly level: string;
  readonly severity: string;
  readonly passed: boolean;
  readonly message: string;
  readonly created_at: string;
}

export interface ValidationCheckListResponse {
  readonly items: readonly ValidationCheckRead[];
}
