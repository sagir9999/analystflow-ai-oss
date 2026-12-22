/**
 * Approved Core MVP preprocessing tool metadata (12 enabled + 2 disabled Conditional V1).
 */

import type { PreprocessingToolId, TransformationStep } from "@/types/preprocessing";

export interface ToolCatalogEntry {
  readonly tool_id: PreprocessingToolId | "preprocessing:standard_scale" | "preprocessing:minmax_scale";
  readonly label: string;
  readonly category: "Missing Values" | "Duplicates" | "Outliers" | "Types & Dates" | "Categories" | "Scaling (Disabled)";
  readonly materialityHint: string;
  readonly description: string;
  readonly enabled: boolean;
  readonly requiresNumericColumn?: boolean;
  readonly flagOnly?: boolean;
}

export const PREPROCESSING_TOOL_CATALOG: readonly ToolCatalogEntry[] = [
  {
    tool_id: "preprocessing:impute_mean",
    label: "Impute Missing (Mean)",
    category: "Missing Values",
    materialityHint: "R3 · Requires G2",
    description: "Replace missing values in a numeric column with the non-null arithmetic mean.",
    enabled: true,
    requiresNumericColumn: true,
  },
  {
    tool_id: "preprocessing:impute_median",
    label: "Impute Missing (Median)",
    category: "Missing Values",
    materialityHint: "R3 · Requires G2",
    description: "Replace missing values in a numeric column with the non-null median.",
    enabled: true,
    requiresNumericColumn: true,
  },
  {
    tool_id: "preprocessing:impute_mode",
    label: "Impute Missing (Mode)",
    category: "Missing Values",
    materialityHint: "R3 · Requires G2",
    description: "Replace missing values with the most frequent non-null value (deterministic tie-break with warning).",
    enabled: true,
  },
  {
    tool_id: "preprocessing:drop_missing",
    label: "Drop Rows with Missing Values",
    category: "Missing Values",
    materialityHint: "R3 · Requires G2",
    description: "Remove rows containing null values in any of the selected columns.",
    enabled: true,
  },
  {
    tool_id: "preprocessing:drop_duplicates",
    label: "Drop Duplicate Rows",
    category: "Duplicates",
    materialityHint: "R3 · Requires G2",
    description: "Remove exact or key-subset duplicate rows while preserving the first or last occurrence.",
    enabled: true,
  },
  {
    tool_id: "preprocessing:outlier_iqr",
    label: "Flag Outliers (IQR)",
    category: "Outliers",
    materialityHint: "R0 · Flag-only",
    description: "Add a boolean indicator column flagging IQR candidate outliers without altering or removing observations.",
    enabled: true,
    requiresNumericColumn: true,
    flagOnly: true,
  },
  {
    tool_id: "preprocessing:outlier_zscore",
    label: "Flag Outliers (Z-Score)",
    category: "Outliers",
    materialityHint: "R0 · Flag-only",
    description: "Add a boolean indicator column flagging Z-score candidate outliers (handles zero SD safely; flag-only).",
    enabled: true,
    requiresNumericColumn: true,
    flagOnly: true,
  },
  {
    tool_id: "preprocessing:outlier_treatment",
    label: "Treat Outliers (IQR Clip / Drop)",
    category: "Outliers",
    materialityHint: "R3 · Requires G2",
    description: "Clip values to IQR bounds or drop outlier rows. Material modification requiring explicit G2 approval.",
    enabled: true,
    requiresNumericColumn: true,
  },
  {
    tool_id: "preprocessing:cast_type",
    label: "Cast Column Type",
    category: "Types & Dates",
    materialityHint: "R2/R3 · Requires G2",
    description: "Convert column values to integer, float, string, or boolean with lossy conversion warnings.",
    enabled: true,
  },
  {
    tool_id: "preprocessing:normalize_dates",
    label: "Normalize Dates / Timestamps",
    category: "Types & Dates",
    materialityHint: "R2/R3 · Requires G2",
    description: "Parse and standardize temporal strings into canonical UTC ISO date or timestamp strings.",
    enabled: true,
  },
  {
    tool_id: "preprocessing:normalize_categories",
    label: "Normalize Categories",
    category: "Categories",
    materialityHint: "R1 (lossless non-key trim) / R3",
    description: "Trim whitespace, lowercase, uppercase, or apply explicit synonym mappings. Merges or key columns escalate to G2.",
    enabled: true,
  },
  {
    tool_id: "preprocessing:encode_categorical",
    label: "Encode Categorical Column",
    category: "Categories",
    materialityHint: "R2 · Requires G2",
    description: "Add bounded one-hot boolean columns or deterministic ordinal integer encoding.",
    enabled: true,
  },
  {
    tool_id: "preprocessing:standard_scale",
    label: "Standard Scaling (Disabled)",
    category: "Scaling (Disabled)",
    materialityHint: "Conditional V1 · Disabled",
    description: "Z-score feature scaling is classified Conditional V1 and remains disabled in Core MVP.",
    enabled: false,
  },
  {
    tool_id: "preprocessing:minmax_scale",
    label: "Min-Max Scaling (Disabled)",
    category: "Scaling (Disabled)",
    materialityHint: "Conditional V1 · Disabled",
    description: "Min-Max feature scaling is classified Conditional V1 and remains disabled in Core MVP.",
    enabled: false,
  },
] as const;

export const ENABLED_PREPROCESSING_TOOLS = PREPROCESSING_TOOL_CATALOG.filter(
  (item): item is ToolCatalogEntry & { readonly tool_id: PreprocessingToolId } => item.enabled,
);

export function isNumericDtype(dtype: string): boolean {
  const upper = dtype.toUpperCase();
  if (upper.includes("BOOL")) return false;
  return (
    upper.includes("INT") ||
    upper.includes("FLOAT") ||
    upper.includes("DOUBLE") ||
    upper.includes("DECIMAL") ||
    upper.includes("NUMERIC") ||
    upper.includes("REAL")
  );
}

export function describeStep(step: TransformationStep): string {
  switch (step.tool_id) {
    case "preprocessing:impute_mean":
      return `Impute mean on "${step.column}"`;
    case "preprocessing:impute_median":
      return `Impute median on "${step.column}"`;
    case "preprocessing:impute_mode":
      return `Impute mode on "${step.column}"`;
    case "preprocessing:drop_missing":
      return `Drop missing rows in [${step.columns.join(", ")}]`;
    case "preprocessing:drop_duplicates":
      return step.subset && step.subset.length > 0
        ? `Drop duplicates on [${step.subset.join(", ")}] (keep ${step.keep ?? "first"})`
        : `Drop full-row duplicates (keep ${step.keep ?? "first"})`;
    case "preprocessing:outlier_iqr":
      return `Flag IQR outliers on "${step.column}" (×${step.multiplier ?? 1.5})`;
    case "preprocessing:outlier_zscore":
      return `Flag Z-score outliers on "${step.column}" (|z| > ${step.threshold ?? 3.0})`;
    case "preprocessing:outlier_treatment":
      return `${step.method === "drop_iqr" ? "Drop" : "Clip"} IQR outliers on "${step.column}" (×${step.multiplier ?? 1.5})`;
    case "preprocessing:cast_type":
      return `Cast "${step.column}" to ${step.target_type}`;
    case "preprocessing:normalize_dates":
      return `Normalize "${step.column}" dates (${step.output_format ?? "iso_date"})`;
    case "preprocessing:normalize_categories":
      return `Normalize "${step.column}" (${step.operation ?? "trim_whitespace"}${step.is_key_or_analytical_column ? ", key column" : ""})`;
    case "preprocessing:encode_categorical":
      return `Encode "${step.column}" (${step.method ?? "one_hot"}, max ${step.max_categories ?? 20})`;
  }
}

export function createDefaultStep(
  toolId: PreprocessingToolId,
  columns: readonly { readonly name: string; readonly dtype: string }[],
): TransformationStep {
  const numericCol = columns.find((c) => isNumericDtype(c.dtype))?.name ?? columns[0]?.name ?? "";
  const anyCol = columns[0]?.name ?? "";
  switch (toolId) {
    case "preprocessing:impute_mean":
      return { tool_id: toolId, column: numericCol };
    case "preprocessing:impute_median":
      return { tool_id: toolId, column: numericCol };
    case "preprocessing:impute_mode":
      return { tool_id: toolId, column: anyCol };
    case "preprocessing:drop_missing":
      return { tool_id: toolId, columns: anyCol ? [anyCol] : [] };
    case "preprocessing:drop_duplicates":
      return { tool_id: toolId, subset: null, keep: "first" };
    case "preprocessing:outlier_iqr":
      return { tool_id: toolId, column: numericCol, multiplier: 1.5 };
    case "preprocessing:outlier_zscore":
      return { tool_id: toolId, column: numericCol, threshold: 3.0 };
    case "preprocessing:outlier_treatment":
      return { tool_id: toolId, column: numericCol, method: "clip_iqr", multiplier: 1.5 };
    case "preprocessing:cast_type":
      return { tool_id: toolId, column: anyCol, target_type: "string" };
    case "preprocessing:normalize_dates":
      return { tool_id: toolId, column: anyCol, output_format: "iso_date" };
    case "preprocessing:normalize_categories":
      return {
        tool_id: toolId,
        column: anyCol,
        operation: "trim_whitespace",
        is_key_or_analytical_column: false,
      };
    case "preprocessing:encode_categorical":
      return { tool_id: toolId, column: anyCol, method: "one_hot", max_categories: 20 };
  }
}
