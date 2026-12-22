/**
 * Typed frontend contracts and runtime validators for dataset ingestion, worksheet selection,
 * immutable version lineage, profiling, data quality reports, and durable jobs.
 *
 * Derived directly from `contracts/openapi.foundation.json` (zero extra dependencies).
 */

import { isPlainObject, type CursorPaginatedResponse } from "@/types/api";

export const MAX_DATASET_UPLOAD_BYTES = 25 * 1024 * 1024;
export const MAX_MULTIPART_BODY_BYTES = MAX_DATASET_UPLOAD_BYTES + 1024 * 1024;
export const SUPPORTED_DATASET_EXTENSIONS = [".csv", ".xlsx"] as const;
export const PREVIEW_DEFAULT_LIMIT = 50;
export const PREVIEW_MAX_LIMIT = 200;
export const PREVIEW_PAGE_SIZES = [25, 50, 100, 200] as const;

export type PreviewCellValue = string | number | boolean | null;

export interface PreviewColumnRecord {
  readonly name: string;
  readonly dtype: string;
  readonly nullable: boolean;
  readonly logical_type: LogicalColumnType | null;
  readonly potential_pii: boolean | null;
}

export interface PreviewRowRecord {
  readonly row_index: number;
  readonly values: readonly PreviewCellValue[];
}

export interface DatasetUpdateRequest {
  readonly original_filename: string;
  readonly expected_row_version: number;
}

export interface DatasetRestorationRequest {
  readonly target_version_id: string;
  readonly expected_row_version: number;
  readonly rationale?: string | null;
}

export interface DatasetRestorationResponse {
  readonly dataset: DatasetRecord;
  readonly restored_version: DatasetVersionRecord;
  readonly source_version_id: string;
  readonly source_version_number: number;
  readonly artifact_sha256: string;
  readonly invalidated_transformation_proposals: readonly string[];
  readonly invalidated_plan_versions: readonly string[];
  readonly invalidated_approval_requests: readonly string[];
  readonly retained_historical_results_count: number;
  readonly rationale: string | null;
}

export interface DatasetDeleteResponse {
  readonly dataset_id: string;
  readonly status: DatasetStatus;
  readonly already_deleted: boolean;
  readonly deleted_artifacts_count: number;
  readonly preserved_shared_artifacts_count: number;
  readonly released_quota_bytes: number;
  readonly pending_cleanup_count: number;
  readonly cleanup_status: string;
}

export interface DatasetVersionPreviewResponse {
  readonly dataset_version_id: string;
  readonly dataset_id: string;
  readonly version_number: number;
  readonly columns: readonly PreviewColumnRecord[];
  readonly items: readonly PreviewRowRecord[];
  readonly offset: number;
  readonly limit: number;
  readonly returned_rows: number;
  readonly total_rows: number;
  readonly cursor: string | null;
  readonly previous_cursor: string | null;
  readonly has_more: boolean;
  readonly truncated_cells_count: number;
  readonly sensitivity_disclaimer: string;
}

export type DatasetSourceFormat = "csv" | "xlsx";
export type DatasetStatus = "pending" | "active" | "error" | "deleted";
export type LogicalColumnType =
  | "integer"
  | "float"
  | "boolean"
  | "temporal"
  | "categorical"
  | "text"
  | "empty";
export type QualityStatus = "good" | "warnings" | "issues_detected";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type JobType = "profile_dataset_version" | "execute_transformation";
export type QualitySeverity = "info" | "warning" | "high";
export type PiiDetectionBasis = "none" | "column_name" | "value_pattern" | "both";

export interface ColumnSchema {
  readonly name: string;
  readonly dtype: string;
  readonly nullable: boolean;
}

export interface DatasetRecord {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly original_artifact_id: string;
  readonly source_format: DatasetSourceFormat;
  readonly original_filename: string;
  readonly status: DatasetStatus;
  readonly active_version_id: string | null;
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export type DatasetListResponse = CursorPaginatedResponse<DatasetRecord>;

export interface WorksheetInfo {
  readonly sheet_name: string;
  readonly sheet_index: number;
  readonly estimated_rows: number | null;
  readonly estimated_columns: number | null;
}

export interface WorksheetListResponse {
  readonly dataset_id: string;
  readonly source_format: DatasetSourceFormat;
  readonly items: readonly WorksheetInfo[];
}

export interface WorksheetSelectionRequest {
  readonly sheet_index?: number;
  readonly sheet_name?: string;
  readonly header_row_index?: number;
}

export interface WorksheetSelectionRecord {
  readonly id: string;
  readonly dataset_id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly sheet_name: string;
  readonly sheet_index: number;
  readonly header_row_index: number;
  readonly parser_summary_json: string | null;
  readonly created_at: string;
}

export interface DatasetVersionRecord {
  readonly id: string;
  readonly dataset_id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly version_number: number;
  readonly parent_version_id: string | null;
  readonly worksheet_selection_id: string | null;
  readonly artifact_id: string;
  readonly columns: readonly ColumnSchema[];
  readonly row_count: number;
  readonly column_count: number;
  readonly is_restoration: boolean;
  readonly created_at: string;
}

export interface DatasetVersionListResponse {
  readonly dataset_id: string;
  readonly items: readonly DatasetVersionRecord[];
}

export interface WorksheetSelectionResult {
  readonly selection: WorksheetSelectionRecord;
  readonly dataset: DatasetRecord;
  readonly version: DatasetVersionRecord;
}

export interface SchemaColumnDetail {
  readonly name: string;
  readonly dtype: string;
  readonly nullable: boolean;
  readonly logical_type: LogicalColumnType | null;
  readonly type_ambiguity_flag: boolean | null;
  readonly potential_pii: boolean | null;
}

export interface DatasetVersionSchemaResponse {
  readonly dataset_version_id: string;
  readonly dataset_id: string;
  readonly version_number: number;
  readonly row_count: number;
  readonly column_count: number;
  readonly profiled: boolean;
  readonly columns: readonly SchemaColumnDetail[];
}

export interface NumericHistogramBin {
  readonly lower: number;
  readonly upper: number;
  readonly count: number;
}

export interface CategoryFrequency {
  readonly value: string;
  readonly count: number;
  readonly share: number;
}

export interface ColumnProfile {
  readonly name: string;
  readonly duckdb_dtype: string;
  readonly logical_type: LogicalColumnType;
  readonly nullable: boolean;
  readonly non_null_count: number;
  readonly missing_count: number;
  readonly missing_rate: number;
  readonly distinct_count: number;
  readonly distinct_ratio: number | null;
  readonly is_empty: boolean;
  readonly is_constant: boolean;
  readonly is_all_unique: boolean;
  readonly is_high_cardinality: boolean;
  readonly type_ambiguity_flag: boolean;
  readonly potential_pii: boolean;
  readonly pii_categories: readonly string[];
  readonly pii_detection_basis: PiiDetectionBasis;
  readonly count: number;
  readonly sum: number | null;
  readonly mean: number | null;
  readonly median: number | null;
  readonly min_value: number | null;
  readonly max_value: number | null;
  readonly range: number | null;
  readonly q25: number | null;
  readonly q75: number | null;
  readonly iqr: number | null;
  readonly population_variance: number | null;
  readonly sample_variance: number | null;
  readonly population_std_dev: number | null;
  readonly sample_std_dev: number | null;
  readonly skewness: number | null;
  readonly outlier_count_iqr: number | null;
  readonly outlier_count_zscore: number | null;
  readonly histogram: readonly NumericHistogramBin[];
  readonly top_values: readonly CategoryFrequency[];
  readonly top_values_redacted: boolean;
  readonly min_timestamp: string | null;
  readonly max_timestamp: string | null;
  readonly undefined_explanations: Readonly<Record<string, string>>;
}

export interface DatasetProfile {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly dataset_id: string;
  readonly dataset_version_id: string;
  readonly job_id: string;
  readonly row_count: number;
  readonly column_count: number;
  readonly exact_duplicate_rows: number;
  readonly duplicate_row_rate: number;
  readonly rows_with_missing_count: number;
  readonly total_missing_cells: number;
  readonly constant_column_count: number;
  readonly empty_column_count: number;
  readonly potential_pii_column_count: number;
  readonly quality_status: QualityStatus;
  readonly columns: readonly ColumnProfile[];
  readonly sensitivity_disclaimer: string;
  readonly computed_at: string;
}

export interface QualityFlag {
  readonly code: string;
  readonly severity: QualitySeverity;
  readonly column: string | null;
  readonly detail: string;
}

export interface DatasetQualityReport {
  readonly dataset_version_id: string;
  readonly dataset_id: string;
  readonly job_id: string;
  readonly quality_status: QualityStatus;
  readonly row_count: number;
  readonly column_count: number;
  readonly exact_duplicate_rows: number;
  readonly duplicate_row_rate: number;
  readonly rows_with_missing_count: number;
  readonly total_missing_cells: number;
  readonly empty_columns: readonly string[];
  readonly constant_columns: readonly string[];
  readonly high_missingness_columns: readonly string[];
  readonly any_missingness_columns: readonly string[];
  readonly outlier_iqr_columns: readonly string[];
  readonly outlier_zscore_columns: readonly string[];
  readonly type_ambiguity_columns: readonly string[];
  readonly potential_pii_columns: readonly string[];
  readonly flags: readonly QualityFlag[];
  readonly sensitivity_disclaimer: string;
  readonly computed_at: string;
}

export interface JobRecord {
  readonly id: string;
  readonly workspace_id: string;
  readonly project_id: string;
  readonly workflow_id: string | null;
  readonly dataset_version_id: string | null;
  readonly job_type: JobType;
  readonly status: JobStatus;
  readonly fencing_token: number;
  readonly attempt_count: number;
  readonly max_attempts: number;
  readonly error_code: string | null;
  readonly error_detail: string | null;
  readonly status_url: string;
  readonly created_at: string;
  readonly started_at: string | null;
  readonly completed_at: string | null;
  readonly updated_at: string;
}

export interface JobAttempt {
  readonly id: string;
  readonly job_id: string;
  readonly attempt_number: number;
  readonly fencing_token: number;
  readonly status: "running" | "succeeded" | "failed";
  readonly error_code: string | null;
  readonly error_detail: string | null;
  readonly started_at: string;
  readonly completed_at: string | null;
}

export interface JobAttemptsResponse {
  readonly job_id: string;
  readonly items: readonly JobAttempt[];
}

export interface ProfileJobAcceptedResponse {
  readonly job: JobRecord;
  readonly profile_url: string;
  readonly quality_url: string;
}

const SOURCE_FORMATS = new Set<string>(["csv", "xlsx"]);
const DATASET_STATUSES = new Set<string>(["pending", "active", "error", "deleted"]);
const LOGICAL_TYPES = new Set<string>([
  "integer",
  "float",
  "boolean",
  "temporal",
  "categorical",
  "text",
  "empty",
]);
const QUALITY_STATUSES = new Set<string>(["good", "warnings", "issues_detected"]);
const JOB_STATUSES = new Set<string>(["queued", "running", "succeeded", "failed", "cancelled"]);
const JOB_ATTEMPT_STATUSES = new Set<string>(["running", "succeeded", "failed"]);
const QUALITY_SEVERITIES = new Set<string>(["info", "warning", "high"]);
const PII_BASES = new Set<string>(["none", "column_name", "value_pattern", "both"]);

function reqStr(obj: Record<string, unknown>, key: string): string {
  const val = obj[key];
  if (typeof val !== "string") throw new Error(`Invalid field '${key}': expected string.`);
  return val;
}

function optStr(obj: Record<string, unknown>, key: string): string | null {
  const val = obj[key];
  if (val === undefined || val === null) return null;
  if (typeof val !== "string") throw new Error(`Invalid field '${key}': expected string or null.`);
  return val;
}

function reqNum(obj: Record<string, unknown>, key: string): number {
  const val = obj[key];
  if (typeof val !== "number" || !Number.isFinite(val)) {
    throw new Error(`Invalid field '${key}': expected finite number.`);
  }
  return val;
}

function optNum(obj: Record<string, unknown>, key: string): number | null {
  const val = obj[key];
  if (val === undefined || val === null) return null;
  if (typeof val !== "number" || !Number.isFinite(val)) {
    throw new Error(`Invalid field '${key}': expected finite number or null.`);
  }
  return val;
}

function reqBool(obj: Record<string, unknown>, key: string): boolean {
  const val = obj[key];
  if (typeof val !== "boolean") throw new Error(`Invalid field '${key}': expected boolean.`);
  return val;
}

function optBool(obj: Record<string, unknown>, key: string): boolean | null {
  const val = obj[key];
  if (val === undefined || val === null) return null;
  if (typeof val !== "boolean") throw new Error(`Invalid field '${key}': expected boolean or null.`);
  return val;
}

function reqStrArray(obj: Record<string, unknown>, key: string): string[] {
  const val = obj[key];
  if (!Array.isArray(val) || !val.every((item) => typeof item === "string")) {
    throw new Error(`Invalid field '${key}': expected string array.`);
  }
  return val;
}

function optStrRecord(obj: Record<string, unknown>, key: string): Record<string, string> {
  const val = obj[key];
  if (val === undefined || val === null) return {};
  if (!isPlainObject(val)) {
    throw new Error(`Invalid field '${key}': expected string map.`);
  }
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(val)) {
    if (typeof v !== "string") {
      throw new Error(`Invalid field '${key}.${k}': expected string.`);
    }
    out[k] = v;
  }
  return out;
}

function reqEnum<T extends string>(
  obj: Record<string, unknown>,
  key: string,
  allowed: Set<string>,
): T {
  const val = reqStr(obj, key);
  if (!allowed.has(val)) throw new Error(`Invalid enum value '${val}' for field '${key}'.`);
  return val as T;
}

function optEnum<T extends string>(
  obj: Record<string, unknown>,
  key: string,
  allowed: Set<string>,
): T | null {
  const val = optStr(obj, key);
  if (val === null) return null;
  if (!allowed.has(val)) throw new Error(`Invalid enum value '${val}' for field '${key}'.`);
  return val as T;
}

function parseColumnSchema(raw: unknown): ColumnSchema {
  if (!isPlainObject(raw)) throw new Error("Invalid column schema object.");
  return {
    name: reqStr(raw, "name"),
    dtype: reqStr(raw, "dtype"),
    nullable: reqBool(raw, "nullable"),
  };
}

export function parseDatasetRecord(raw: unknown): DatasetRecord {
  if (!isPlainObject(raw)) throw new Error("Invalid dataset response object.");
  return {
    id: reqStr(raw, "id"),
    workspace_id: reqStr(raw, "workspace_id"),
    project_id: reqStr(raw, "project_id"),
    original_artifact_id: reqStr(raw, "original_artifact_id"),
    source_format: reqEnum<DatasetSourceFormat>(raw, "source_format", SOURCE_FORMATS),
    original_filename: reqStr(raw, "original_filename"),
    status: reqEnum<DatasetStatus>(raw, "status", DATASET_STATUSES),
    active_version_id: optStr(raw, "active_version_id"),
    row_version: reqNum(raw, "row_version"),
    created_at: reqStr(raw, "created_at"),
    updated_at: reqStr(raw, "updated_at"),
  };
}

export function parseDatasetListResponse(raw: unknown): DatasetListResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.items)) {
    throw new Error("Invalid dataset list envelope.");
  }
  return {
    items: raw.items.map(parseDatasetRecord),
    cursor: optStr(raw, "cursor"),
    limit: reqNum(raw, "limit"),
    has_more: reqBool(raw, "has_more"),
  };
}

function parseWorksheetInfo(raw: unknown): WorksheetInfo {
  if (!isPlainObject(raw)) throw new Error("Invalid worksheet info object.");
  return {
    sheet_name: reqStr(raw, "sheet_name"),
    sheet_index: reqNum(raw, "sheet_index"),
    estimated_rows: optNum(raw, "estimated_rows"),
    estimated_columns: optNum(raw, "estimated_columns"),
  };
}

export function parseWorksheetListResponse(raw: unknown): WorksheetListResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.items)) {
    throw new Error("Invalid worksheet list response.");
  }
  return {
    dataset_id: reqStr(raw, "dataset_id"),
    source_format: reqEnum<DatasetSourceFormat>(raw, "source_format", SOURCE_FORMATS),
    items: raw.items.map(parseWorksheetInfo),
  };
}

function parseWorksheetSelectionRecord(raw: unknown): WorksheetSelectionRecord {
  if (!isPlainObject(raw)) throw new Error("Invalid worksheet selection object.");
  return {
    id: reqStr(raw, "id"),
    dataset_id: reqStr(raw, "dataset_id"),
    workspace_id: reqStr(raw, "workspace_id"),
    project_id: reqStr(raw, "project_id"),
    sheet_name: reqStr(raw, "sheet_name"),
    sheet_index: reqNum(raw, "sheet_index"),
    header_row_index: reqNum(raw, "header_row_index"),
    parser_summary_json: optStr(raw, "parser_summary_json"),
    created_at: reqStr(raw, "created_at"),
  };
}

export function parseDatasetVersionRecord(raw: unknown): DatasetVersionRecord {
  if (!isPlainObject(raw) || !Array.isArray(raw.columns)) {
    throw new Error("Invalid dataset version response object.");
  }
  return {
    id: reqStr(raw, "id"),
    dataset_id: reqStr(raw, "dataset_id"),
    workspace_id: reqStr(raw, "workspace_id"),
    project_id: reqStr(raw, "project_id"),
    version_number: reqNum(raw, "version_number"),
    parent_version_id: optStr(raw, "parent_version_id"),
    worksheet_selection_id: optStr(raw, "worksheet_selection_id"),
    artifact_id: reqStr(raw, "artifact_id"),
    columns: raw.columns.map(parseColumnSchema),
    row_count: reqNum(raw, "row_count"),
    column_count: reqNum(raw, "column_count"),
    is_restoration: reqBool(raw, "is_restoration"),
    created_at: reqStr(raw, "created_at"),
  };
}

export function parseDatasetVersionListResponse(raw: unknown): DatasetVersionListResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.items)) {
    throw new Error("Invalid dataset version list response.");
  }
  return {
    dataset_id: reqStr(raw, "dataset_id"),
    items: raw.items.map(parseDatasetVersionRecord),
  };
}

export function parseWorksheetSelectionResult(raw: unknown): WorksheetSelectionResult {
  if (!isPlainObject(raw)) throw new Error("Invalid worksheet selection result object.");
  return {
    selection: parseWorksheetSelectionRecord(raw.selection),
    dataset: parseDatasetRecord(raw.dataset),
    version: parseDatasetVersionRecord(raw.version),
  };
}

function parseSchemaColumnDetail(raw: unknown): SchemaColumnDetail {
  if (!isPlainObject(raw)) throw new Error("Invalid schema column detail object.");
  return {
    name: reqStr(raw, "name"),
    dtype: reqStr(raw, "dtype"),
    nullable: reqBool(raw, "nullable"),
    logical_type: optEnum<LogicalColumnType>(raw, "logical_type", LOGICAL_TYPES),
    type_ambiguity_flag: optBool(raw, "type_ambiguity_flag"),
    potential_pii: optBool(raw, "potential_pii"),
  };
}

export function parseDatasetVersionSchemaResponse(raw: unknown): DatasetVersionSchemaResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.columns)) {
    throw new Error("Invalid dataset version schema response.");
  }
  return {
    dataset_version_id: reqStr(raw, "dataset_version_id"),
    dataset_id: reqStr(raw, "dataset_id"),
    version_number: reqNum(raw, "version_number"),
    row_count: reqNum(raw, "row_count"),
    column_count: reqNum(raw, "column_count"),
    profiled: reqBool(raw, "profiled"),
    columns: raw.columns.map(parseSchemaColumnDetail),
  };
}

function parseHistogramBin(raw: unknown): NumericHistogramBin {
  if (!isPlainObject(raw)) throw new Error("Invalid histogram bin object.");
  return {
    lower: reqNum(raw, "lower"),
    upper: reqNum(raw, "upper"),
    count: reqNum(raw, "count"),
  };
}

function parseCategoryFrequency(raw: unknown): CategoryFrequency {
  if (!isPlainObject(raw)) throw new Error("Invalid category frequency object.");
  return {
    value: reqStr(raw, "value"),
    count: reqNum(raw, "count"),
    share: reqNum(raw, "share"),
  };
}

function parseColumnProfile(raw: unknown): ColumnProfile {
  if (!isPlainObject(raw)) throw new Error("Invalid column profile object.");
  const histogramRaw = raw.histogram === undefined ? [] : raw.histogram;
  const topRaw = raw.top_values === undefined ? [] : raw.top_values;
  if (!Array.isArray(histogramRaw) || !Array.isArray(topRaw)) {
    throw new Error("Invalid column profile distribution arrays.");
  }
  return {
    name: reqStr(raw, "name"),
    duckdb_dtype: reqStr(raw, "duckdb_dtype"),
    logical_type: reqEnum<LogicalColumnType>(raw, "logical_type", LOGICAL_TYPES),
    nullable: reqBool(raw, "nullable"),
    non_null_count: reqNum(raw, "non_null_count"),
    missing_count: reqNum(raw, "missing_count"),
    missing_rate: reqNum(raw, "missing_rate"),
    distinct_count: reqNum(raw, "distinct_count"),
    distinct_ratio: optNum(raw, "distinct_ratio"),
    is_empty: reqBool(raw, "is_empty"),
    is_constant: reqBool(raw, "is_constant"),
    is_all_unique: reqBool(raw, "is_all_unique"),
    is_high_cardinality: reqBool(raw, "is_high_cardinality"),
    type_ambiguity_flag: raw.type_ambiguity_flag === undefined ? false : reqBool(raw, "type_ambiguity_flag"),
    potential_pii: raw.potential_pii === undefined ? false : reqBool(raw, "potential_pii"),
    pii_categories: raw.pii_categories === undefined ? [] : reqStrArray(raw, "pii_categories"),
    pii_detection_basis:
      raw.pii_detection_basis === undefined
        ? "none"
        : reqEnum<PiiDetectionBasis>(raw, "pii_detection_basis", PII_BASES),
    count: reqNum(raw, "count"),
    sum: optNum(raw, "sum"),
    mean: optNum(raw, "mean"),
    median: optNum(raw, "median"),
    min_value: optNum(raw, "min_value"),
    max_value: optNum(raw, "max_value"),
    range: optNum(raw, "range"),
    q25: optNum(raw, "q25"),
    q75: optNum(raw, "q75"),
    iqr: optNum(raw, "iqr"),
    population_variance: optNum(raw, "population_variance"),
    sample_variance: optNum(raw, "sample_variance"),
    population_std_dev: optNum(raw, "population_std_dev"),
    sample_std_dev: optNum(raw, "sample_std_dev"),
    skewness: optNum(raw, "skewness"),
    outlier_count_iqr: optNum(raw, "outlier_count_iqr"),
    outlier_count_zscore: optNum(raw, "outlier_count_zscore"),
    histogram: histogramRaw.map(parseHistogramBin),
    top_values: topRaw.map(parseCategoryFrequency),
    top_values_redacted:
      raw.top_values_redacted === undefined ? false : reqBool(raw, "top_values_redacted"),
    min_timestamp: optStr(raw, "min_timestamp"),
    max_timestamp: optStr(raw, "max_timestamp"),
    undefined_explanations: optStrRecord(raw, "undefined_explanations"),
  };
}

export function parseDatasetProfile(raw: unknown): DatasetProfile {
  if (!isPlainObject(raw) || !Array.isArray(raw.columns)) {
    throw new Error("Invalid dataset profile response.");
  }
  return {
    id: reqStr(raw, "id"),
    workspace_id: reqStr(raw, "workspace_id"),
    project_id: reqStr(raw, "project_id"),
    dataset_id: reqStr(raw, "dataset_id"),
    dataset_version_id: reqStr(raw, "dataset_version_id"),
    job_id: reqStr(raw, "job_id"),
    row_count: reqNum(raw, "row_count"),
    column_count: reqNum(raw, "column_count"),
    exact_duplicate_rows: reqNum(raw, "exact_duplicate_rows"),
    duplicate_row_rate: reqNum(raw, "duplicate_row_rate"),
    rows_with_missing_count: reqNum(raw, "rows_with_missing_count"),
    total_missing_cells: reqNum(raw, "total_missing_cells"),
    constant_column_count: reqNum(raw, "constant_column_count"),
    empty_column_count: reqNum(raw, "empty_column_count"),
    potential_pii_column_count: reqNum(raw, "potential_pii_column_count"),
    quality_status: reqEnum<QualityStatus>(raw, "quality_status", QUALITY_STATUSES),
    columns: raw.columns.map(parseColumnProfile),
    sensitivity_disclaimer: reqStr(raw, "sensitivity_disclaimer"),
    computed_at: reqStr(raw, "computed_at"),
  };
}

function parseQualityFlag(raw: unknown): QualityFlag {
  if (!isPlainObject(raw)) throw new Error("Invalid quality flag object.");
  return {
    code: reqStr(raw, "code"),
    severity: reqEnum<QualitySeverity>(raw, "severity", QUALITY_SEVERITIES),
    column: optStr(raw, "column"),
    detail: reqStr(raw, "detail"),
  };
}

export function parseDatasetQualityReport(raw: unknown): DatasetQualityReport {
  if (!isPlainObject(raw) || !Array.isArray(raw.flags)) {
    throw new Error("Invalid dataset quality report response.");
  }
  return {
    dataset_version_id: reqStr(raw, "dataset_version_id"),
    dataset_id: reqStr(raw, "dataset_id"),
    job_id: reqStr(raw, "job_id"),
    quality_status: reqEnum<QualityStatus>(raw, "quality_status", QUALITY_STATUSES),
    row_count: reqNum(raw, "row_count"),
    column_count: reqNum(raw, "column_count"),
    exact_duplicate_rows: reqNum(raw, "exact_duplicate_rows"),
    duplicate_row_rate: reqNum(raw, "duplicate_row_rate"),
    rows_with_missing_count: reqNum(raw, "rows_with_missing_count"),
    total_missing_cells: reqNum(raw, "total_missing_cells"),
    empty_columns: reqStrArray(raw, "empty_columns"),
    constant_columns: reqStrArray(raw, "constant_columns"),
    high_missingness_columns: reqStrArray(raw, "high_missingness_columns"),
    any_missingness_columns: reqStrArray(raw, "any_missingness_columns"),
    outlier_iqr_columns: reqStrArray(raw, "outlier_iqr_columns"),
    outlier_zscore_columns: reqStrArray(raw, "outlier_zscore_columns"),
    type_ambiguity_columns: reqStrArray(raw, "type_ambiguity_columns"),
    potential_pii_columns: reqStrArray(raw, "potential_pii_columns"),
    flags: raw.flags.map(parseQualityFlag),
    sensitivity_disclaimer: reqStr(raw, "sensitivity_disclaimer"),
    computed_at: reqStr(raw, "computed_at"),
  };
}

export function parseJobRecord(raw: unknown): JobRecord {
  if (!isPlainObject(raw)) throw new Error("Invalid job response object.");
  const jobType = reqStr(raw, "job_type");
  if (jobType !== "profile_dataset_version" && jobType !== "execute_transformation") {
    throw new Error(`Unsupported job_type '${jobType}'.`);
  }
  return {
    id: reqStr(raw, "id"),
    workspace_id: reqStr(raw, "workspace_id"),
    project_id: reqStr(raw, "project_id"),
    workflow_id: optStr(raw, "workflow_id"),
    dataset_version_id: optStr(raw, "dataset_version_id"),
    job_type: jobType,
    status: reqEnum<JobStatus>(raw, "status", JOB_STATUSES),
    fencing_token: reqNum(raw, "fencing_token"),
    attempt_count: reqNum(raw, "attempt_count"),
    max_attempts: reqNum(raw, "max_attempts"),
    error_code: optStr(raw, "error_code"),
    error_detail: optStr(raw, "error_detail"),
    status_url: reqStr(raw, "status_url"),
    created_at: reqStr(raw, "created_at"),
    started_at: optStr(raw, "started_at"),
    completed_at: optStr(raw, "completed_at"),
    updated_at: reqStr(raw, "updated_at"),
  };
}

function parseJobAttempt(raw: unknown): JobAttempt {
  if (!isPlainObject(raw)) throw new Error("Invalid job attempt object.");
  return {
    id: reqStr(raw, "id"),
    job_id: reqStr(raw, "job_id"),
    attempt_number: reqNum(raw, "attempt_number"),
    fencing_token: reqNum(raw, "fencing_token"),
    status: reqEnum<"running" | "succeeded" | "failed">(raw, "status", JOB_ATTEMPT_STATUSES),
    error_code: optStr(raw, "error_code"),
    error_detail: optStr(raw, "error_detail"),
    started_at: reqStr(raw, "started_at"),
    completed_at: optStr(raw, "completed_at"),
  };
}

export function parseJobAttemptsResponse(raw: unknown): JobAttemptsResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.items)) {
    throw new Error("Invalid job attempts response.");
  }
  return {
    job_id: reqStr(raw, "job_id"),
    items: raw.items.map(parseJobAttempt),
  };
}

export function parseProfileJobAcceptedResponse(raw: unknown): ProfileJobAcceptedResponse {
  if (!isPlainObject(raw)) throw new Error("Invalid profile job accepted response.");
  return {
    job: parseJobRecord(raw.job),
    profile_url: reqStr(raw, "profile_url"),
    quality_url: reqStr(raw, "quality_url"),
  };
}

function parsePreviewCellValue(raw: unknown): PreviewCellValue {
  if (raw === null) return null;
  if (typeof raw === "string" || typeof raw === "boolean") return raw;
  if (typeof raw === "number" && Number.isFinite(raw)) return raw;
  throw new Error("Invalid preview cell value type.");
}

function parsePreviewColumn(raw: unknown): PreviewColumnRecord {
  if (!isPlainObject(raw)) throw new Error("Invalid preview column object.");
  return {
    name: reqStr(raw, "name"),
    dtype: reqStr(raw, "dtype"),
    nullable: reqBool(raw, "nullable"),
    logical_type: optEnum<LogicalColumnType>(raw, "logical_type", LOGICAL_TYPES),
    potential_pii: optBool(raw, "potential_pii"),
  };
}

function parsePreviewRow(raw: unknown): PreviewRowRecord {
  if (!isPlainObject(raw) || !Array.isArray(raw.values)) {
    throw new Error("Invalid preview row object.");
  }
  return {
    row_index: reqNum(raw, "row_index"),
    values: raw.values.map(parsePreviewCellValue),
  };
}

export function parseDatasetVersionPreviewResponse(raw: unknown): DatasetVersionPreviewResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.columns) || !Array.isArray(raw.items)) {
    throw new Error("Invalid dataset version preview response.");
  }
  return {
    dataset_version_id: reqStr(raw, "dataset_version_id"),
    dataset_id: reqStr(raw, "dataset_id"),
    version_number: reqNum(raw, "version_number"),
    columns: raw.columns.map(parsePreviewColumn),
    items: raw.items.map(parsePreviewRow),
    offset: reqNum(raw, "offset"),
    limit: reqNum(raw, "limit"),
    returned_rows: reqNum(raw, "returned_rows"),
    total_rows: reqNum(raw, "total_rows"),
    cursor: optStr(raw, "cursor"),
    previous_cursor: optStr(raw, "previous_cursor"),
    has_more: reqBool(raw, "has_more"),
    truncated_cells_count: reqNum(raw, "truncated_cells_count"),
    sensitivity_disclaimer: reqStr(raw, "sensitivity_disclaimer"),
  };
}

export function parseDatasetRestorationResponse(raw: unknown): DatasetRestorationResponse {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid dataset restoration response object.");
  }
  return {
    dataset: parseDatasetRecord(raw.dataset),
    restored_version: parseDatasetVersionRecord(raw.restored_version),
    source_version_id: reqStr(raw, "source_version_id"),
    source_version_number: reqNum(raw, "source_version_number"),
    artifact_sha256: reqStr(raw, "artifact_sha256"),
    invalidated_transformation_proposals: reqStrArray(raw, "invalidated_transformation_proposals"),
    invalidated_plan_versions: reqStrArray(raw, "invalidated_plan_versions"),
    invalidated_approval_requests: reqStrArray(raw, "invalidated_approval_requests"),
    retained_historical_results_count: reqNum(raw, "retained_historical_results_count"),
    rationale: optStr(raw, "rationale"),
  };
}

export function parseDatasetDeleteResponse(raw: unknown): DatasetDeleteResponse {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid dataset delete response object.");
  }
  return {
    dataset_id: reqStr(raw, "dataset_id"),
    status: reqEnum<DatasetStatus>(raw, "status", DATASET_STATUSES),
    already_deleted: reqBool(raw, "already_deleted"),
    deleted_artifacts_count: reqNum(raw, "deleted_artifacts_count"),
    preserved_shared_artifacts_count: reqNum(raw, "preserved_shared_artifacts_count"),
    released_quota_bytes: reqNum(raw, "released_quota_bytes"),
    pending_cleanup_count: reqNum(raw, "pending_cleanup_count"),
    cleanup_status: reqStr(raw, "cleanup_status"),
  };
}
