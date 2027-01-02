/**
 * Pure catalogue & JSON-schema utilities for all 56 manually enabled analytical tools.
 *
 * Governance invariants:
 * - Displays ONLY verified backend-supplied metadata (`release_scope`, `materiality_tier`,
 *   `available_for_manual_plans`, `enabled_for_ai_agents`, `description`).
 * - Does NOT infer exact per-tool `required_gates` solely from namespace or release_scope.
 * - Never fabricates valid defaults for required fields lacking a backend-defined `default`.
 * - Preserves explicit `null` versus omitted (`undefined`) parameter semantics.
 */

import type { AnalyticalToolRead } from "@/types/analytical";

export interface JsonSchemaProperty {
  readonly type?: string | readonly string[];
  readonly enum?: readonly unknown[];
  readonly const?: unknown;
  readonly description?: string;
  readonly title?: string;
  readonly minimum?: number;
  readonly maximum?: number;
  readonly exclusiveMinimum?: number;
  readonly exclusiveMaximum?: number;
  readonly minLength?: number;
  readonly maxLength?: number;
  readonly minItems?: number;
  readonly maxItems?: number;
  readonly default?: unknown;
  readonly items?: { readonly type?: string };
  readonly anyOf?: readonly JsonSchemaProperty[];
}

export interface JsonSchemaObject {
  readonly properties?: Record<string, JsonSchemaProperty>;
  readonly required?: readonly string[];
  readonly additionalProperties?: boolean;
}

export type ResolvedPropKind = "enum" | "boolean" | "integer" | "number" | "array" | "string";

export interface ResolvedPropMeta {
  readonly kind: ResolvedPropKind;
  readonly enumValues?: readonly unknown[];
  readonly nullable: boolean;
  readonly itemType?: string;
  readonly minimum?: number;
  readonly maximum?: number;
  readonly exclusiveMinimum?: number;
  readonly exclusiveMaximum?: number;
  readonly minLength?: number;
  readonly maxLength?: number;
  readonly minItems?: number;
  readonly maxItems?: number;
  readonly hasDefault: boolean;
  readonly defaultValue?: unknown;
}

const NAMESPACE_LABELS: Record<string, string> = {
  descriptive: "Descriptive Statistics",
  eda: "Exploratory Data Analysis",
  correlation: "Correlation",
  business: "Business & Financial Analytics",
  statistics: "Hypothesis Testing",
  regression: "Linear Regression",
  preprocessing: "Scaling (Read-Only Summary)",
  ml: "Machine Learning & Forecasting",
  ingestion: "Ingestion (Non-Plan)",
  profile: "Profiling (Non-Plan)",
  visualization: "Visualization (Non-Plan)",
};

export function formatNamespaceLabel(namespace: string): string {
  return NAMESPACE_LABELS[namespace] ?? `${namespace.charAt(0).toUpperCase()}${namespace.slice(1)}`;
}

export interface ToolCategorySummary {
  readonly namespace: string;
  readonly label: string;
  readonly count: number;
}

export function buildManualCategorySummaries(
  tools: readonly AnalyticalToolRead[],
): ToolCategorySummary[] {
  const counts = new Map<string, number>();
  for (const tool of tools) {
    if (!tool.available_for_manual_plans) continue;
    counts.set(tool.namespace, (counts.get(tool.namespace) ?? 0) + 1);
  }
  return Array.from(counts.entries())
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([namespace, count]) => ({
      namespace,
      label: formatNamespaceLabel(namespace),
      count,
    }));
}

export type ScopeFilter = "all" | "Core MVP" | "Conditional V1";

export function filterTools(
  tools: readonly AnalyticalToolRead[],
  options: {
    readonly search: string;
    readonly namespace: string;
    readonly scope: ScopeFilter;
  },
): AnalyticalToolRead[] {
  const q = options.search.trim().toLowerCase();
  return tools.filter((t) => {
    if (!t.available_for_manual_plans) return false;
    if (options.namespace !== "all" && t.namespace !== options.namespace) return false;
    if (options.scope !== "all" && t.release_scope !== options.scope) return false;
    if (q) {
      return (
        t.tool_id.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        t.namespace.toLowerCase().includes(q)
      );
    }
    return true;
  });
}

export function groupToolsByNamespace(
  tools: readonly AnalyticalToolRead[],
): Array<{ readonly namespace: string; readonly label: string; readonly tools: AnalyticalToolRead[] }> {
  const map = new Map<string, AnalyticalToolRead[]>();
  for (const t of tools) {
    const arr = map.get(t.namespace) ?? [];
    arr.push(t);
    map.set(t.namespace, arr);
  }
  return Array.from(map.entries())
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([namespace, items]) => ({
      namespace,
      label: formatNamespaceLabel(namespace),
      tools: [...items].sort((a, b) => a.tool_id.localeCompare(b.tool_id)),
    }));
}

export function resolvePropMeta(prop: JsonSchemaProperty): ResolvedPropMeta {
  const inheritedBounds = {
    minimum: prop.minimum,
    maximum: prop.maximum,
    exclusiveMinimum: prop.exclusiveMinimum,
    exclusiveMaximum: prop.exclusiveMaximum,
    minLength: prop.minLength,
    maxLength: prop.maxLength,
    minItems: prop.minItems,
    maxItems: prop.maxItems,
    hasDefault: Object.prototype.hasOwnProperty.call(prop, "default"),
    defaultValue: prop.default,
  };

  if (prop.enum && prop.enum.length > 0) {
    return { kind: "enum", enumValues: prop.enum, nullable: false, ...inheritedBounds };
  }
  if (prop.const !== undefined) {
    return { kind: "enum", enumValues: [prop.const], nullable: false, ...inheritedBounds };
  }
  if (Array.isArray(prop.anyOf) && prop.anyOf.length > 0) {
    const nullable = prop.anyOf.some((branch) => branch.type === "null");
    const nonNull = prop.anyOf.find((branch) => branch.type !== "null");
    if (nonNull) {
      const inner = resolvePropMeta(nonNull);
      return {
        ...inner,
        nullable: nullable || inner.nullable,
        minimum: inner.minimum ?? inheritedBounds.minimum,
        maximum: inner.maximum ?? inheritedBounds.maximum,
        exclusiveMinimum: inner.exclusiveMinimum ?? inheritedBounds.exclusiveMinimum,
        exclusiveMaximum: inner.exclusiveMaximum ?? inheritedBounds.exclusiveMaximum,
        minLength: inner.minLength ?? inheritedBounds.minLength,
        maxLength: inner.maxLength ?? inheritedBounds.maxLength,
        minItems: inner.minItems ?? inheritedBounds.minItems,
        maxItems: inner.maxItems ?? inheritedBounds.maxItems,
        hasDefault: inheritedBounds.hasDefault,
        defaultValue: inheritedBounds.defaultValue,
      };
    }
  }
  const t = Array.isArray(prop.type) ? prop.type.find((x) => x !== "null") : prop.type;
  const nullable = Array.isArray(prop.type) && prop.type.includes("null");
  if (t === "boolean") return { kind: "boolean", nullable, ...inheritedBounds };
  if (t === "integer") return { kind: "integer", nullable, ...inheritedBounds };
  if (t === "number") return { kind: "number", nullable, ...inheritedBounds };
  if (t === "array") {
    return {
      kind: "array",
      nullable,
      itemType: prop.items?.type ?? "string",
      ...inheritedBounds,
    };
  }
  return { kind: "string", nullable, ...inheritedBounds };
}

/**
 * Seed initial parameters strictly from backend-defined defaults only.
 * Required fields without defaults are intentionally omitted — never fabricated.
 */
export function buildInitialParamsFromSchema(schema: JsonSchemaObject | null | undefined): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const properties = schema?.properties;
  if (!properties) return out;
  for (const [key, prop] of Object.entries(properties)) {
    if (Object.prototype.hasOwnProperty.call(prop, "default")) {
      out[key] = prop.default;
    }
  }
  return out;
}

const ROLE_COLUMN_KEYS = new Set([
  "target_column",
  "split_column",
  "cluster_column",
  "row_id_column",
  "group_column",
  "time_column",
  "order_column",
  "period_column",
]);

export function isColumnParameterName(key: string): boolean {
  return key.includes("column") || key === "columns" || key === "exclude_columns";
}

export function isMultiColumnParameterName(key: string): boolean {
  return key === "columns" || key === "feature_columns" || key === "exclude_columns";
}

export function getParameterSection(key: string): string {
  if (
    key === "feature_columns" ||
    key === "exclude_columns" ||
    key === "target_column" ||
    key === "cluster_column" ||
    key === "columns" ||
    key.includes("column")
  ) {
    if (
      key === "split_column" ||
      key === "row_id_column" ||
      key === "group_column" ||
      key === "time_column" ||
      key === "order_column"
    ) {
      return "Split & Leakage Guards";
    }
    return "Columns & Roles";
  }
  if (
    key === "split_mode" ||
    key === "test_fraction" ||
    key === "train_label" ||
    key === "eval_label" ||
    key === "stratify" ||
    key === "forecast_mode" ||
    key === "expected_frequency" ||
    key === "seasonal_period"
  ) {
    return "Split & Leakage Guards";
  }
  if (
    key === "alpha" ||
    key === "alternative" ||
    key === "yates_correction" ||
    key === "ddof" ||
    key === "seed" ||
    key === "scale_features" ||
    key === "n_clusters" ||
    key === "n_estimators" ||
    key === "max_depth" ||
    key === "min_samples_leaf" ||
    key === "max_iter" ||
    key === "n_init" ||
    key === "c_regularization" ||
    key === "fit_intercept" ||
    key === "window" ||
    key === "horizon" ||
    key === "population_mean" ||
    key === "positive_class" ||
    key === "balance_basis" ||
    key === "favorable_direction" ||
    key === "period_days" ||
    key === "pareto_threshold" ||
    key === "silhouette_sample_size"
  ) {
    return "Statistical & Model Configuration";
  }
  return "Options & Output Limits";
}

export function formatConstraintHint(meta: ResolvedPropMeta): string {
  const parts: string[] = [];
  if (meta.kind === "integer") parts.push("integer");
  else if (meta.kind === "number") parts.push("number");
  else if (meta.kind === "array") parts.push(`array<${meta.itemType ?? "string"}>`);
  if (meta.minimum !== undefined) parts.push(`>= ${meta.minimum}`);
  if (meta.exclusiveMinimum !== undefined) parts.push(`> ${meta.exclusiveMinimum}`);
  if (meta.maximum !== undefined) parts.push(`<= ${meta.maximum}`);
  if (meta.exclusiveMaximum !== undefined) parts.push(`< ${meta.exclusiveMaximum}`);
  if (meta.minLength !== undefined) parts.push(`len >= ${meta.minLength}`);
  if (meta.maxLength !== undefined) parts.push(`len <= ${meta.maxLength}`);
  if (meta.minItems !== undefined) parts.push(`items >= ${meta.minItems}`);
  if (meta.maxItems !== undefined) parts.push(`items <= ${meta.maxItems}`);
  if (meta.nullable) parts.push("nullable");
  if (meta.hasDefault) parts.push(`default: ${JSON.stringify(meta.defaultValue)}`);
  return parts.join(" · ");
}

export interface SchemaValidationResult {
  readonly fieldErrors: Record<string, string>;
  readonly warnings: readonly string[];
  readonly valid: boolean;
}

export function validateParametersAgainstSchema(
  params: Record<string, unknown>,
  schema: JsonSchemaObject | null | undefined,
): SchemaValidationResult {
  const fieldErrors: Record<string, string> = {};
  const warnings: string[] = [];
  const properties = schema?.properties;
  if (!properties) return { fieldErrors, warnings, valid: true };
  const requiredSet = new Set(schema?.required ?? []);

  for (const [key, prop] of Object.entries(properties)) {
    const meta = resolvePropMeta(prop);
    const hasKey = Object.prototype.hasOwnProperty.call(params, key);
    const val = params[key];

    if (!hasKey || val === undefined) {
      if (requiredSet.has(key)) {
        fieldErrors[key] = "Required field is missing.";
      }
      continue;
    }

    if (val === null) {
      if (!meta.nullable) {
        fieldErrors[key] = "Field cannot be null.";
      }
      continue;
    }

    if (meta.kind === "string") {
      if (typeof val !== "string") {
        fieldErrors[key] = "Must be a string.";
        continue;
      }
      if (meta.minLength !== undefined && val.length < meta.minLength) {
        fieldErrors[key] = `Minimum length is ${meta.minLength}.`;
      } else if (meta.maxLength !== undefined && val.length > meta.maxLength) {
        fieldErrors[key] = `Maximum length is ${meta.maxLength}.`;
      }
    } else if (meta.kind === "integer" || meta.kind === "number") {
      if (typeof val !== "number" || !Number.isFinite(val)) {
        fieldErrors[key] = "Must be a finite number.";
        continue;
      }
      if (meta.kind === "integer" && !Number.isInteger(val)) {
        fieldErrors[key] = "Must be an integer.";
        continue;
      }
      if (meta.minimum !== undefined && val < meta.minimum) {
        fieldErrors[key] = `Must be >= ${meta.minimum}.`;
      } else if (meta.exclusiveMinimum !== undefined && val <= meta.exclusiveMinimum) {
        fieldErrors[key] = `Must be > ${meta.exclusiveMinimum}.`;
      } else if (meta.maximum !== undefined && val > meta.maximum) {
        fieldErrors[key] = `Must be <= ${meta.maximum}.`;
      } else if (meta.exclusiveMaximum !== undefined && val >= meta.exclusiveMaximum) {
        fieldErrors[key] = `Must be < ${meta.exclusiveMaximum}.`;
      }
    } else if (meta.kind === "boolean") {
      if (typeof val !== "boolean") {
        fieldErrors[key] = "Must be true or false.";
      }
    } else if (meta.kind === "enum") {
      if (meta.enumValues && !meta.enumValues.includes(val)) {
        fieldErrors[key] = `Must be one of: ${meta.enumValues.map(String).join(", ")}.`;
      }
    } else if (meta.kind === "array") {
      if (!Array.isArray(val)) {
        fieldErrors[key] = "Must be an array.";
        continue;
      }
      if (meta.minItems !== undefined && val.length < meta.minItems) {
        fieldErrors[key] = `Requires at least ${meta.minItems} item(s).`;
      } else if (meta.maxItems !== undefined && val.length > meta.maxItems) {
        fieldErrors[key] = `Allows at most ${meta.maxItems} item(s).`;
      } else if (meta.itemType === "string" && val.some((item) => typeof item !== "string" || item.length === 0)) {
        fieldErrors[key] = "All items must be non-empty strings.";
      } else if (
        (meta.itemType === "number" || meta.itemType === "integer") &&
        val.some((item) => typeof item !== "number" || !Number.isFinite(item))
      ) {
        fieldErrors[key] = "All items must be finite numbers.";
      }
    }
  }

  // Client-side overlap advisory for predictor vs role/excluded columns (backend stays sole authority).
  if (Array.isArray(params.feature_columns)) {
    const feats = params.feature_columns.filter((x): x is string => typeof x === "string");
    const featSet = new Set(feats);
    for (const roleKey of ROLE_COLUMN_KEYS) {
      const rv = params[roleKey];
      if (typeof rv === "string" && rv && featSet.has(rv)) {
        warnings.push(`Column '${rv}' appears in both ${roleKey} and feature_columns.`);
      }
    }
    if (Array.isArray(params.exclude_columns)) {
      for (const ex of params.exclude_columns) {
        if (typeof ex === "string" && ex && featSet.has(ex)) {
          warnings.push(`Column '${ex}' appears in both exclude_columns and feature_columns.`);
        }
      }
    }
  }

  return {
    fieldErrors,
    warnings,
    valid: Object.keys(fieldErrors).length === 0,
  };
}
