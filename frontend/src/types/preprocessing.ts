/**
 * Typed frontend contracts and strict runtime validators for Phase 4.8/4.9
 * workflows, preprocessing recipes, exact previews, Gate G2 approvals, and execution lineage.
 */

import {
  parseJobRecord,
  type ColumnSchema,
  type JobRecord,
  type PreviewCellValue,
} from "@/types/dataset";

export type WorkflowStatus =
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

export type WorkflowStage =
  | "ingestion_profiling"
  | "planning_g1"
  | "preparation_g2"
  | "execution_g3"
  | "reporting_g4"
  | "publication_passport";

export type MaterialityTier = "R0" | "R1" | "R2" | "R3" | "R4";

export type ProposalStatus =
  | "draft"
  | "pending_review"
  | "approved"
  | "rejected"
  | "revision_required"
  | "superseded"
  | "executed"
  | "failed";

export type ApprovalRequestStatus =
  | "created"
  | "pending"
  | "approved"
  | "rejected"
  | "revision_required"
  | "cancelled"
  | "superseded"
  | "invalidated";

export type ApprovalDecisionOutcome =
  | "approve"
  | "reject"
  | "revision_required"
  | "modify_proposal"
  | "request_explanation"
  | "defer"
  | "cancel";

export type PreprocessingToolId =
  | "preprocessing:impute_mean"
  | "preprocessing:impute_median"
  | "preprocessing:impute_mode"
  | "preprocessing:drop_missing"
  | "preprocessing:drop_duplicates"
  | "preprocessing:outlier_iqr"
  | "preprocessing:outlier_zscore"
  | "preprocessing:outlier_treatment"
  | "preprocessing:cast_type"
  | "preprocessing:normalize_dates"
  | "preprocessing:normalize_categories"
  | "preprocessing:encode_categorical";

export type TransformationStep =
  | { readonly tool_id: "preprocessing:impute_mean"; readonly column: string }
  | { readonly tool_id: "preprocessing:impute_median"; readonly column: string }
  | { readonly tool_id: "preprocessing:impute_mode"; readonly column: string }
  | { readonly tool_id: "preprocessing:drop_missing"; readonly columns: readonly string[] }
  | {
      readonly tool_id: "preprocessing:drop_duplicates";
      readonly subset?: readonly string[] | null;
      readonly keep?: "first" | "last";
    }
  | {
      readonly tool_id: "preprocessing:outlier_iqr";
      readonly column: string;
      readonly multiplier?: number;
    }
  | {
      readonly tool_id: "preprocessing:outlier_zscore";
      readonly column: string;
      readonly threshold?: number;
    }
  | {
      readonly tool_id: "preprocessing:outlier_treatment";
      readonly column: string;
      readonly method?: "clip_iqr" | "drop_iqr";
      readonly multiplier?: number;
    }
  | {
      readonly tool_id: "preprocessing:cast_type";
      readonly column: string;
      readonly target_type: "integer" | "float" | "string" | "boolean";
    }
  | {
      readonly tool_id: "preprocessing:normalize_dates";
      readonly column: string;
      readonly output_format?: "iso_date" | "iso_timestamp";
    }
  | {
      readonly tool_id: "preprocessing:normalize_categories";
      readonly column: string;
      readonly operation?: "trim_whitespace" | "lowercase" | "uppercase" | "synonym_map";
      readonly synonym_map?: Readonly<Record<string, string>>;
      readonly is_key_or_analytical_column?: boolean;
    }
  | {
      readonly tool_id: "preprocessing:encode_categorical";
      readonly column: string;
      readonly method?: "one_hot" | "ordinal";
      readonly max_categories?: number;
    };

export interface WorkflowRecord {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly status: WorkflowStatus;
  readonly stage: WorkflowStage;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface WorkflowListResponse {
  readonly items: readonly WorkflowRecord[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export interface TransformationImpactStep {
  readonly step_index: number;
  readonly tool_id: string;
  readonly rows_before: number;
  readonly rows_after: number;
  readonly rows_removed: number;
  readonly cells_changed: number;
  readonly nulls_before: number;
  readonly nulls_after: number;
  readonly materiality_tier: MaterialityTier;
  readonly requires_g2: boolean;
  readonly warnings: readonly string[];
  readonly data_loss_detected: boolean;
  readonly is_exact_full_dataset: true;
}

export interface TransformationPreview {
  readonly proposal_id: string;
  readonly source_dataset_version_id: string;
  readonly ordered_recipe: readonly Record<string, unknown>[];
  readonly schema_before: readonly ColumnSchema[];
  readonly schema_after: readonly ColumnSchema[];
  readonly rows_before: number;
  readonly rows_after: number;
  readonly rows_removed: number;
  readonly total_cells_changed: number;
  readonly total_nulls_before: number;
  readonly total_nulls_after: number;
  readonly is_exact_full_dataset: true;
  readonly representative_before: readonly (readonly PreviewCellValue[])[];
  readonly representative_after: readonly (readonly PreviewCellValue[])[];
  readonly sample_row_count: number;
  readonly is_sample_representative_only: true;
  readonly step_impacts: readonly TransformationImpactStep[];
  readonly warnings: readonly string[];
  readonly potential_data_loss: boolean;
  readonly materiality_tier: MaterialityTier;
  readonly requires_g2: boolean;
  readonly g2_skip_justification: string | null;
  readonly source_modified: false;
}

export interface TransformationProposal {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string;
  readonly dataset_id: string;
  readonly parent_dataset_version_id: string;
  readonly proposal_version: number;
  readonly supersedes_proposal_id: string | null;
  readonly recipe: readonly Record<string, unknown>[];
  readonly materiality_tier: MaterialityTier;
  readonly requires_g2: boolean;
  readonly g2_skip_justification: string | null;
  readonly canonical_schema_version: string;
  readonly canonical_hash: string;
  readonly policy_version_id: string;
  readonly status: ProposalStatus;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface TransformationProposalListResponse {
  readonly workflow_id: string;
  readonly items: readonly TransformationProposal[];
}

export interface ApprovalRequestRecord {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly gate: "G1" | "G2" | "G3" | "G4";
  readonly target_type: string;
  readonly target_id: string;
  readonly proposal_version: number;
  readonly canonical_hash: string;
  readonly dependency_refs: Readonly<Record<string, unknown>>;
  readonly policy_version_id: string;
  readonly status: ApprovalRequestStatus;
  readonly rationale: string | null;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface ApprovalRequestListResponse {
  readonly items: readonly ApprovalRequestRecord[];
}

export interface ApprovalDecisionRecord {
  readonly id: string;
  readonly approval_request_id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly actor_user_id: string;
  readonly decision: ApprovalDecisionOutcome;
  readonly comments: string | null;
  readonly canonical_hash: string;
  readonly policy_version_id: string;
  readonly created_at: string;
}

export interface ApprovalDecisionListResponse {
  readonly approval_request_id: string;
  readonly items: readonly ApprovalDecisionRecord[];
}

export interface ApprovalInvalidationRecord {
  readonly id: string;
  readonly approval_request_id: string;
  readonly reason_code: string;
  readonly reason_detail: string;
  readonly triggered_by_user_id: string | null;
  readonly created_at: string;
}

export interface ApprovalInvalidationListResponse {
  readonly approval_request_id: string;
  readonly items: readonly ApprovalInvalidationRecord[];
}

export interface TransformationExecutionRecord {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string;
  readonly proposal_id: string;
  readonly approval_request_id: string | null;
  readonly approval_decision_id: string | null;
  readonly job_id: string;
  readonly parent_dataset_version_id: string;
  readonly output_dataset_version_id: string | null;
  readonly output_artifact_id: string | null;
  readonly output_sha256: string | null;
  readonly materiality_tier: MaterialityTier;
  readonly g2_skipped: boolean;
  readonly g2_skip_justification: string | null;
  readonly status: "queued" | "running" | "succeeded" | "failed";
  readonly error_code: string | null;
  readonly error_detail: string | null;
  readonly created_at: string;
  readonly completed_at: string | null;
}

export interface TransformationExecutionAccepted {
  readonly execution: TransformationExecutionRecord;
  readonly job: JobRecord;
  readonly result_url: string;
}

const MATERIALITY_TIERS = new Set<string>(["R0", "R1", "R2", "R3", "R4"]);
const PROPOSAL_STATUSES = new Set<string>([
  "draft",
  "pending_review",
  "approved",
  "rejected",
  "revision_required",
  "superseded",
  "executed",
  "failed",
]);
const APPROVAL_STATUSES = new Set<string>([
  "created",
  "pending",
  "approved",
  "rejected",
  "revision_required",
  "cancelled",
  "superseded",
  "invalidated",
]);
const DECISION_OUTCOMES = new Set<string>([
  "approve",
  "reject",
  "revision_required",
  "modify_proposal",
  "request_explanation",
  "defer",
  "cancel",
]);
const EXECUTION_STATUSES = new Set<string>(["queued", "running", "succeeded", "failed"]);
const GATES = new Set<string>(["G1", "G2", "G3", "G4"]);

function asRecord(raw: unknown, label: string): Record<string, unknown> {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
    throw new Error(`Expected ${label} object.`);
  }
  return raw as Record<string, unknown>;
}

function asString(obj: Record<string, unknown>, key: string): string {
  const val = obj[key];
  if (typeof val !== "string") {
    throw new Error(`Expected string field '${key}'.`);
  }
  return val;
}

function asNullableString(obj: Record<string, unknown>, key: string): string | null {
  const val = obj[key];
  if (val === undefined || val === null) return null;
  if (typeof val !== "string") {
    throw new Error(`Expected nullable string field '${key}'.`);
  }
  return val;
}

function asNumber(obj: Record<string, unknown>, key: string): number {
  const val = obj[key];
  if (typeof val !== "number" || !Number.isFinite(val)) {
    throw new Error(`Expected finite number field '${key}'.`);
  }
  return val;
}

function asBoolean(obj: Record<string, unknown>, key: string): boolean {
  const val = obj[key];
  if (typeof val !== "boolean") {
    throw new Error(`Expected boolean field '${key}'.`);
  }
  return val;
}

function asArray(obj: Record<string, unknown>, key: string): unknown[] {
  const val = obj[key];
  if (!Array.isArray(val)) {
    throw new Error(`Expected array field '${key}'.`);
  }
  return val;
}

function parseSchemaColumn(raw: unknown): ColumnSchema {
  const o = asRecord(raw, "ColumnSchemaRead");
  return {
    name: asString(o, "name"),
    dtype: asString(o, "dtype"),
    nullable: asBoolean(o, "nullable"),
  };
}

function parsePreviewCell(raw: unknown): PreviewCellValue {
  if (raw === null || typeof raw === "string" || typeof raw === "number" || typeof raw === "boolean") {
    return raw;
  }
  throw new Error("Invalid preview cell value.");
}

function parsePreviewMatrix(obj: Record<string, unknown>, key: string): PreviewCellValue[][] {
  return asArray(obj, key).map((row) => {
    if (!Array.isArray(row)) {
      throw new Error(`Expected row array in '${key}'.`);
    }
    return row.map(parsePreviewCell);
  });
}

function parseImpactStep(raw: unknown): TransformationImpactStep {
  const o = asRecord(raw, "TransformationImpactStep");
  const tier = asString(o, "materiality_tier");
  if (!MATERIALITY_TIERS.has(tier)) throw new Error("Invalid materiality_tier.");
  const exact = asBoolean(o, "is_exact_full_dataset");
  if (!exact) throw new Error("Expected exact full dataset flag.");
  return {
    step_index: asNumber(o, "step_index"),
    tool_id: asString(o, "tool_id"),
    rows_before: asNumber(o, "rows_before"),
    rows_after: asNumber(o, "rows_after"),
    rows_removed: asNumber(o, "rows_removed"),
    cells_changed: asNumber(o, "cells_changed"),
    nulls_before: asNumber(o, "nulls_before"),
    nulls_after: asNumber(o, "nulls_after"),
    materiality_tier: tier as MaterialityTier,
    requires_g2: asBoolean(o, "requires_g2"),
    warnings: asArray(o, "warnings").map((w) => {
      if (typeof w !== "string") throw new Error("Expected warning string.");
      return w;
    }),
    data_loss_detected: asBoolean(o, "data_loss_detected"),
    is_exact_full_dataset: true,
  };
}

export function parseWorkflowRecord(raw: unknown): WorkflowRecord {
  const o = asRecord(raw, "WorkflowRead");
  return {
    id: asString(o, "id"),
    workspace_id: asString(o, "workspace_id"),
    project_id: asString(o, "project_id"),
    status: asString(o, "status") as WorkflowStatus,
    stage: asString(o, "stage") as WorkflowStage,
    row_version: asNumber(o, "row_version"),
    created_at: asString(o, "created_at"),
    updated_at: asString(o, "updated_at"),
  };
}

export function parseWorkflowListResponse(raw: unknown): WorkflowListResponse {
  const o = asRecord(raw, "WorkflowListResponse");
  return {
    items: asArray(o, "items").map(parseWorkflowRecord),
    cursor: asNullableString(o, "cursor"),
    limit: asNumber(o, "limit"),
    has_more: asBoolean(o, "has_more"),
  };
}

export function parseTransformationProposal(raw: unknown): TransformationProposal {
  const o = asRecord(raw, "TransformationProposalRead");
  const tier = asString(o, "materiality_tier");
  if (!MATERIALITY_TIERS.has(tier)) throw new Error("Invalid proposal materiality_tier.");
  const status = asString(o, "status");
  if (!PROPOSAL_STATUSES.has(status)) throw new Error("Invalid proposal status.");
  return {
    id: asString(o, "id"),
    workspace_id: asString(o, "workspace_id"),
    project_id: asString(o, "project_id"),
    workflow_id: asString(o, "workflow_id"),
    dataset_id: asString(o, "dataset_id"),
    parent_dataset_version_id: asString(o, "parent_dataset_version_id"),
    proposal_version: asNumber(o, "proposal_version"),
    supersedes_proposal_id: asNullableString(o, "supersedes_proposal_id"),
    recipe: asArray(o, "recipe").map((r) => asRecord(r, "recipe step")),
    materiality_tier: tier as MaterialityTier,
    requires_g2: asBoolean(o, "requires_g2"),
    g2_skip_justification: asNullableString(o, "g2_skip_justification"),
    canonical_schema_version: asString(o, "canonical_schema_version"),
    canonical_hash: asString(o, "canonical_hash"),
    policy_version_id: asString(o, "policy_version_id"),
    status: status as ProposalStatus,
    row_version: asNumber(o, "row_version"),
    created_at: asString(o, "created_at"),
    updated_at: asString(o, "updated_at"),
  };
}

export function parseTransformationProposalListResponse(
  raw: unknown,
): TransformationProposalListResponse {
  const o = asRecord(raw, "TransformationProposalListResponse");
  return {
    workflow_id: asString(o, "workflow_id"),
    items: asArray(o, "items").map(parseTransformationProposal),
  };
}

export function parseTransformationPreview(raw: unknown): TransformationPreview {
  const o = asRecord(raw, "TransformationPreviewRead");
  const tier = asString(o, "materiality_tier");
  if (!MATERIALITY_TIERS.has(tier)) throw new Error("Invalid preview materiality_tier.");
  if (asBoolean(o, "source_modified") !== false) {
    throw new Error("Preview must report source_modified=false.");
  }
  if (asBoolean(o, "is_exact_full_dataset") !== true) {
    throw new Error("Preview must report is_exact_full_dataset=true.");
  }
  if (asBoolean(o, "is_sample_representative_only") !== true) {
    throw new Error("Preview must report is_sample_representative_only=true.");
  }
  return {
    proposal_id: asString(o, "proposal_id"),
    source_dataset_version_id: asString(o, "source_dataset_version_id"),
    ordered_recipe: asArray(o, "ordered_recipe").map((r) => asRecord(r, "recipe step")),
    schema_before: asArray(o, "schema_before").map(parseSchemaColumn),
    schema_after: asArray(o, "schema_after").map(parseSchemaColumn),
    rows_before: asNumber(o, "rows_before"),
    rows_after: asNumber(o, "rows_after"),
    rows_removed: asNumber(o, "rows_removed"),
    total_cells_changed: asNumber(o, "total_cells_changed"),
    total_nulls_before: asNumber(o, "total_nulls_before"),
    total_nulls_after: asNumber(o, "total_nulls_after"),
    is_exact_full_dataset: true,
    representative_before: parsePreviewMatrix(o, "representative_before"),
    representative_after: parsePreviewMatrix(o, "representative_after"),
    sample_row_count: asNumber(o, "sample_row_count"),
    is_sample_representative_only: true,
    step_impacts: asArray(o, "step_impacts").map(parseImpactStep),
    warnings: asArray(o, "warnings").map((w) => {
      if (typeof w !== "string") throw new Error("Expected warning string.");
      return w;
    }),
    potential_data_loss: asBoolean(o, "potential_data_loss"),
    materiality_tier: tier as MaterialityTier,
    requires_g2: asBoolean(o, "requires_g2"),
    g2_skip_justification: asNullableString(o, "g2_skip_justification"),
    source_modified: false,
  };
}

export function parseApprovalRequestRecord(raw: unknown): ApprovalRequestRecord {
  const o = asRecord(raw, "ApprovalRequestRead");
  const gate = asString(o, "gate");
  if (!GATES.has(gate)) throw new Error("Invalid gate identifier.");
  const status = asString(o, "status");
  if (!APPROVAL_STATUSES.has(status)) throw new Error("Invalid approval request status.");
  return {
    id: asString(o, "id"),
    workspace_id: asString(o, "workspace_id"),
    project_id: asString(o, "project_id"),
    workflow_id: asNullableString(o, "workflow_id"),
    gate: gate as "G1" | "G2" | "G3" | "G4",
    target_type: asString(o, "target_type"),
    target_id: asString(o, "target_id"),
    proposal_version: asNumber(o, "proposal_version"),
    canonical_hash: asString(o, "canonical_hash"),
    dependency_refs: asRecord(o["dependency_refs"], "dependency_refs"),
    policy_version_id: asString(o, "policy_version_id"),
    status: status as ApprovalRequestStatus,
    rationale: asNullableString(o, "rationale"),
    row_version: asNumber(o, "row_version"),
    created_at: asString(o, "created_at"),
    updated_at: asString(o, "updated_at"),
  };
}

export function parseApprovalRequestListResponse(raw: unknown): ApprovalRequestListResponse {
  const o = asRecord(raw, "ApprovalRequestListResponse");
  return {
    items: asArray(o, "items").map(parseApprovalRequestRecord),
  };
}

export function parseApprovalDecisionRecord(raw: unknown): ApprovalDecisionRecord {
  const o = asRecord(raw, "ApprovalDecisionRead");
  const decision = asString(o, "decision");
  if (!DECISION_OUTCOMES.has(decision)) throw new Error("Invalid approval decision outcome.");
  return {
    id: asString(o, "id"),
    approval_request_id: asString(o, "approval_request_id"),
    workspace_id: asString(o, "workspace_id"),
    project_id: asString(o, "project_id"),
    actor_user_id: asString(o, "actor_user_id"),
    decision: decision as ApprovalDecisionOutcome,
    comments: asNullableString(o, "comments"),
    canonical_hash: asString(o, "canonical_hash"),
    policy_version_id: asString(o, "policy_version_id"),
    created_at: asString(o, "created_at"),
  };
}

export function parseApprovalDecisionListResponse(raw: unknown): ApprovalDecisionListResponse {
  const o = asRecord(raw, "ApprovalDecisionListResponse");
  return {
    approval_request_id: asString(o, "approval_request_id"),
    items: asArray(o, "items").map(parseApprovalDecisionRecord),
  };
}

export function parseApprovalInvalidationRecord(raw: unknown): ApprovalInvalidationRecord {
  const o = asRecord(raw, "ApprovalInvalidationRead");
  return {
    id: asString(o, "id"),
    approval_request_id: asString(o, "approval_request_id"),
    reason_code: asString(o, "reason_code"),
    reason_detail: asString(o, "reason_detail"),
    triggered_by_user_id: asNullableString(o, "triggered_by_user_id"),
    created_at: asString(o, "created_at"),
  };
}

export function parseApprovalInvalidationListResponse(
  raw: unknown,
): ApprovalInvalidationListResponse {
  const o = asRecord(raw, "ApprovalInvalidationListResponse");
  return {
    approval_request_id: asString(o, "approval_request_id"),
    items: asArray(o, "items").map(parseApprovalInvalidationRecord),
  };
}

export function parseTransformationExecutionRecord(raw: unknown): TransformationExecutionRecord {
  const o = asRecord(raw, "TransformationExecutionRead");
  const tier = asString(o, "materiality_tier");
  if (!MATERIALITY_TIERS.has(tier)) throw new Error("Invalid execution materiality_tier.");
  const status = asString(o, "status");
  if (!EXECUTION_STATUSES.has(status)) throw new Error("Invalid execution status.");
  return {
    id: asString(o, "id"),
    workspace_id: asString(o, "workspace_id"),
    project_id: asString(o, "project_id"),
    workflow_id: asString(o, "workflow_id"),
    proposal_id: asString(o, "proposal_id"),
    approval_request_id: asNullableString(o, "approval_request_id"),
    approval_decision_id: asNullableString(o, "approval_decision_id"),
    job_id: asString(o, "job_id"),
    parent_dataset_version_id: asString(o, "parent_dataset_version_id"),
    output_dataset_version_id: asNullableString(o, "output_dataset_version_id"),
    output_artifact_id: asNullableString(o, "output_artifact_id"),
    output_sha256: asNullableString(o, "output_sha256"),
    materiality_tier: tier as MaterialityTier,
    g2_skipped: asBoolean(o, "g2_skipped"),
    g2_skip_justification: asNullableString(o, "g2_skip_justification"),
    status: status as "queued" | "running" | "succeeded" | "failed",
    error_code: asNullableString(o, "error_code"),
    error_detail: asNullableString(o, "error_detail"),
    created_at: asString(o, "created_at"),
    completed_at: asNullableString(o, "completed_at"),
  };
}

export function parseTransformationExecutionAccepted(
  raw: unknown,
): TransformationExecutionAccepted {
  const o = asRecord(raw, "TransformationExecutionAcceptedResponse");
  return {
    execution: parseTransformationExecutionRecord(o["execution"]),
    job: parseJobRecord(o["job"]),
    result_url: asString(o, "result_url"),
  };
}
