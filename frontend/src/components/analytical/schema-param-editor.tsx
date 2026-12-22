"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { analyticalApi } from "@/lib/api/analytical-client";
import { queryKeys } from "@/lib/query/keys";

interface JsonSchemaProperty {
  readonly type?: string | readonly string[];
  readonly enum?: readonly unknown[];
  readonly const?: unknown;
  readonly description?: string;
  readonly minimum?: number;
  readonly maximum?: number;
  readonly default?: unknown;
  readonly items?: { readonly type?: string };
  readonly anyOf?: readonly JsonSchemaProperty[];
}

interface JsonSchemaObject {
  readonly properties?: Record<string, JsonSchemaProperty>;
  readonly required?: readonly string[];
}

function resolvePropType(prop: JsonSchemaProperty): {
  kind: "enum" | "boolean" | "integer" | "number" | "array" | "string";
  enumValues?: readonly unknown[];
  nullable: boolean;
  itemType?: string;
} {
  if (prop.enum && prop.enum.length > 0) {
    return { kind: "enum", enumValues: prop.enum, nullable: false };
  }
  if (prop.const !== undefined) {
    return { kind: "enum", enumValues: [prop.const], nullable: false };
  }
  if (Array.isArray(prop.anyOf) && prop.anyOf.length > 0) {
    const nullable = prop.anyOf.some((branch) => branch.type === "null");
    const nonNull = prop.anyOf.find((branch) => branch.type !== "null");
    if (nonNull) {
      const inner = resolvePropType(nonNull);
      return { ...inner, nullable: nullable || inner.nullable };
    }
  }
  const t = Array.isArray(prop.type) ? prop.type.find((x) => x !== "null") : prop.type;
  const nullable = Array.isArray(prop.type) && prop.type.includes("null");
  if (t === "boolean") return { kind: "boolean", nullable };
  if (t === "integer") return { kind: "integer", nullable };
  if (t === "number") return { kind: "number", nullable };
  if (t === "array") return { kind: "array", nullable, itemType: prop.items?.type ?? "string" };
  return { kind: "string", nullable };
}

export function SchemaParameterEditor({
  userId,
  workspaceId,
  toolId,
  stepLabel,
  paramsJson,
  onChangeParamsJson,
  columnSuggestions = [],
}: {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly toolId: string;
  readonly stepLabel: string;
  readonly paramsJson: string;
  readonly onChangeParamsJson: (nextJson: string) => void;
  readonly columnSuggestions?: readonly string[];
}) {
  const [rawMode, setRawMode] = useState(false);

  const schemaQuery = useQuery({
    queryKey: queryKeys.analyticalTools.schema(userId, workspaceId, toolId),
    queryFn: ({ signal }) => analyticalApi.getToolSchema(toolId, signal),
    enabled: Boolean(userId && workspaceId && toolId),
  });

  let parsedObj: Record<string, unknown> = {};
  let parseError: string | null = null;
  try {
    const raw = JSON.parse(paramsJson);
    if (typeof raw === "object" && raw !== null && !Array.isArray(raw)) {
      parsedObj = raw as Record<string, unknown>;
    } else {
      parseError = "Parameters must be a JSON object.";
    }
  } catch {
    parseError = "Invalid JSON syntax.";
  }

  const schema = schemaQuery.data?.parameters_schema as JsonSchemaObject | null | undefined;
  const properties = schema?.properties ?? null;
  const requiredSet = new Set(schema?.required ?? []);
  const datalistId = `cols-${stepLabel.replace(/[^a-zA-Z0-9_-]/g, "_")}`;

  const updateField = (key: string, value: unknown) => {
    const next: Record<string, unknown> = { ...parsedObj };
    if (value === undefined) {
      delete next[key];
    } else {
      next[key] = value;
    }
    onChangeParamsJson(JSON.stringify(next, null, 2));
  };

  if (rawMode || !properties || parseError) {
    return (
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-[11px]">
          <span className="text-[var(--color-text-muted)]">
            {parseError ? `JSON error: ${parseError}` : "Raw JSON parameters"}
          </span>
          {properties && !parseError ? (
            <button
              type="button"
              onClick={() => setRawMode(false)}
              className="underline text-[var(--color-accent-primary)]"
            >
              Use Schema Controls
            </button>
          ) : null}
        </div>
        <textarea
          aria-label={`${stepLabel} parameters JSON`}
          rows={3}
          value={paramsJson}
          onChange={(e) => onChangeParamsJson(e.target.value)}
          className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-[11px]"
        />
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-[11px]">
        <span className="text-[var(--color-text-muted)]">
          Schema-driven parameters ({Object.keys(properties).length} fields)
        </span>
        <button
          type="button"
          onClick={() => setRawMode(true)}
          className="underline text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)]"
        >
          Edit Raw JSON
        </button>
      </div>
      {columnSuggestions.length > 0 ? (
        <datalist id={datalistId}>
          {columnSuggestions.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      ) : null}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {Object.entries(properties).map(([key, prop]) => {
          const meta = resolvePropType(prop);
          const isReq = requiredSet.has(key);
          const curVal = parsedObj[key];
          const fieldId = `${stepLabel}-${key}`.replace(/[^a-zA-Z0-9_-]/g, "_");
          const isColField = key.includes("column");

          if (meta.kind === "boolean") {
            return (
              <label key={key} htmlFor={fieldId} className="inline-flex items-center gap-2 text-xs">
                <input
                  id={fieldId}
                  type="checkbox"
                  checked={typeof curVal === "boolean" ? curVal : Boolean(prop.default)}
                  onChange={(e) => updateField(key, e.target.checked)}
                />
                <span className="font-mono text-[var(--color-text-primary)]">{key}</span>
              </label>
            );
          }

          if (meta.kind === "enum" && meta.enumValues) {
            const valStr = curVal === undefined ? "" : String(curVal);
            return (
              <label key={key} htmlFor={fieldId} className="space-y-1">
                <span className="font-mono text-[11px] text-[var(--color-text-secondary)]">
                  {key}
                  {isReq ? " *" : ""}
                </span>
                <select
                  id={fieldId}
                  value={valStr}
                  onChange={(e) => {
                    const raw = e.target.value;
                    if (raw === "") {
                      updateField(key, undefined);
                      return;
                    }
                    const matched = meta.enumValues?.find((v) => String(v) === raw);
                    updateField(key, matched !== undefined ? matched : raw);
                  }}
                  className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs"
                >
                  {!isReq ? <option value="">(default)</option> : null}
                  {meta.enumValues.map((opt) => (
                    <option key={String(opt)} value={String(opt)}>
                      {String(opt)}
                    </option>
                  ))}
                </select>
              </label>
            );
          }

          if (meta.kind === "integer" || meta.kind === "number") {
            return (
              <label key={key} htmlFor={fieldId} className="space-y-1">
                <span className="font-mono text-[11px] text-[var(--color-text-secondary)]">
                  {key}
                  {isReq ? " *" : ""}
                </span>
                <input
                  id={fieldId}
                  type="number"
                  step={meta.kind === "integer" ? "1" : "any"}
                  min={prop.minimum}
                  max={prop.maximum}
                  value={typeof curVal === "number" ? String(curVal) : ""}
                  placeholder={prop.default !== undefined ? String(prop.default) : ""}
                  onChange={(e) => {
                    const raw = e.target.value;
                    if (raw === "") {
                      updateField(key, undefined);
                      return;
                    }
                    const n = meta.kind === "integer" ? Number.parseInt(raw, 10) : Number(raw);
                    if (Number.isFinite(n)) updateField(key, n);
                  }}
                  className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs"
                />
              </label>
            );
          }

          if (meta.kind === "array") {
            const arrText = Array.isArray(curVal) ? curVal.join(", ") : "";
            return (
              <label key={key} htmlFor={fieldId} className="space-y-1 sm:col-span-2">
                <span className="font-mono text-[11px] text-[var(--color-text-secondary)]">
                  {key} (comma-separated){isReq ? " *" : ""}
                </span>
                <input
                  id={fieldId}
                  type="text"
                  value={arrText}
                  onChange={(e) => {
                    const parts = e.target.value
                      .split(",")
                      .map((p) => p.trim())
                      .filter(Boolean);
                    if (meta.itemType === "number" || meta.itemType === "integer") {
                      const nums = parts.map((p) => Number(p)).filter((n) => Number.isFinite(n));
                      updateField(key, nums);
                    } else {
                      updateField(key, parts);
                    }
                  }}
                  className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs"
                />
              </label>
            );
          }

          return (
            <label key={key} htmlFor={fieldId} className="space-y-1">
              <span className="font-mono text-[11px] text-[var(--color-text-secondary)]">
                {key}
                {isReq ? " *" : ""}
              </span>
              <input
                id={fieldId}
                type="text"
                list={isColField && columnSuggestions.length > 0 ? datalistId : undefined}
                value={typeof curVal === "string" ? curVal : ""}
                onChange={(e) => {
                  const raw = e.target.value;
                  if (raw === "" && meta.nullable) {
                    updateField(key, null);
                  } else if (raw === "" && !isReq) {
                    updateField(key, undefined);
                  } else {
                    updateField(key, raw);
                  }
                }}
                className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs"
              />
            </label>
          );
        })}
      </div>
    </div>
  );
}
