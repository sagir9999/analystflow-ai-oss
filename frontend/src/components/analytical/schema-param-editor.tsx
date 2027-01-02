"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  buildInitialParamsFromSchema,
  formatConstraintHint,
  getParameterSection,
  isColumnParameterName,
  isMultiColumnParameterName,
  resolvePropMeta,
  validateParametersAgainstSchema,
  type JsonSchemaObject,
} from "@/lib/analytical/tool-catalog";
import { analyticalApi } from "@/lib/api/analytical-client";
import { queryKeys } from "@/lib/query/keys";

export interface DatasetColumnMeta {
  readonly name: string;
  readonly dtype?: string;
  readonly logicalType?: string | null;
}

const SECTION_ORDER = [
  "Columns & Roles",
  "Split & Leakage Guards",
  "Statistical & Model Configuration",
  "Options & Output Limits",
] as const;

export function SchemaParameterEditor({
  userId,
  workspaceId,
  toolId,
  stepLabel,
  paramsJson,
  onChangeParamsJson,
  columnSuggestions = [],
  columnMetadata,
  seedToken,
}: {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly toolId: string;
  readonly stepLabel: string;
  readonly paramsJson: string;
  readonly onChangeParamsJson: (nextJson: string) => void;
  readonly columnSuggestions?: readonly string[];
  readonly columnMetadata?: readonly DatasetColumnMeta[];
  /**
   * When set to a non-null string on a fresh tool selection, backend-defined defaults
   * are applied ONCE to an empty `{}` object without fabricating required fields.
   * Never overwrites saved plan revisions or stale tool responses.
   */
  readonly seedToken?: string | null;
}) {
  const [rawMode, setRawMode] = useState(false);
  const latestToolRef = useRef(toolId);
  const appliedSeedRef = useRef<string | null>(null);

  useEffect(() => {
    latestToolRef.current = toolId;
  }, [toolId]);

  const schemaQuery = useQuery({
    queryKey: queryKeys.analyticalTools.schema(userId, workspaceId, toolId),
    queryFn: ({ signal }) => analyticalApi.getToolSchema(toolId, signal),
    enabled: Boolean(userId && workspaceId && toolId),
  });

  const resolvedSchema =
    schemaQuery.data && schemaQuery.data.tool_id === toolId
      ? (schemaQuery.data.parameters_schema as JsonSchemaObject | null | undefined)
      : null;

  // Apply backend-defined defaults ONLY when explicitly requested by a fresh tool switch
  // AND only if the schema response still matches the active tool AND paramsJson is empty `{}`.
  useEffect(() => {
    if (!seedToken || !resolvedSchema || appliedSeedRef.current === seedToken) {
      return;
    }
    if (latestToolRef.current !== toolId) {
      return;
    }
    let isEmpty = false;
    try {
      const cur = JSON.parse(paramsJson);
      isEmpty =
        typeof cur === "object" &&
        cur !== null &&
        !Array.isArray(cur) &&
        Object.keys(cur).length === 0;
    } catch {
      isEmpty = false;
    }
    appliedSeedRef.current = seedToken;
    if (!isEmpty) {
      return;
    }
    const defaultsOnly = buildInitialParamsFromSchema(resolvedSchema);
    if (Object.keys(defaultsOnly).length > 0) {
      onChangeParamsJson(JSON.stringify(defaultsOnly, null, 2));
    }
  }, [onChangeParamsJson, paramsJson, resolvedSchema, seedToken, toolId]);

  const columns: readonly DatasetColumnMeta[] = useMemo(() => {
    if (columnMetadata && columnMetadata.length > 0) return columnMetadata;
    return columnSuggestions.map((name) => ({ name }));
  }, [columnMetadata, columnSuggestions]);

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

  const properties = resolvedSchema?.properties ?? null;
  const requiredSet = new Set(resolvedSchema?.required ?? []);
  const datalistId = `cols-${stepLabel.replace(/[^a-zA-Z0-9_-]/g, "_")}`;

  const validation = useMemo(
    () =>
      !parseError && resolvedSchema
        ? validateParametersAgainstSchema(parsedObj, resolvedSchema)
        : { fieldErrors: {}, warnings: [], valid: !parseError },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [parseError, paramsJson, resolvedSchema],
  );

  const groupedFields = useMemo(() => {
    if (!properties) return [];
    const buckets = new Map<string, Array<[string, NonNullable<JsonSchemaObject["properties"]>[string]]>>();
    for (const entry of Object.entries(properties)) {
      const sec = getParameterSection(entry[0]);
      const list = buckets.get(sec) ?? [];
      list.push(entry);
      buckets.set(sec, list);
    }
    return SECTION_ORDER.filter((sec) => buckets.has(sec)).map((sec) => ({
      section: sec,
      fields: buckets.get(sec)!,
    }));
  }, [properties]);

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
            {parseError
              ? `JSON error: ${parseError}`
              : schemaQuery.isPending
                ? "Loading tool parameter schema…"
                : "Raw JSON parameters"}
          </span>
          {properties && !parseError ? (
            <button
              type="button"
              onClick={() => setRawMode(false)}
              className="underline text-[var(--color-accent-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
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
          className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-[11px] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
        />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <span className="text-[var(--color-text-muted)]">
          Schema-driven parameters ({Object.keys(properties).length} fields)
        </span>
        <button
          type="button"
          onClick={() => setRawMode(true)}
          className="underline text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
        >
          Edit Raw JSON
        </button>
      </div>

      {validation.warnings.length > 0 ? (
        <ul role="alert" className="space-y-1">
          {validation.warnings.map((msg, idx) => (
            <li
              key={idx}
              className="flex items-start gap-1.5 rounded border border-[var(--color-status-warning-border)] bg-[var(--color-status-warning-bg)] px-2 py-1 text-[11px] text-[var(--color-status-warning-text)]"
            >
              <AlertTriangle aria-hidden="true" className="mt-0.5 h-3 w-3 shrink-0" />
              <span>{msg}</span>
            </li>
          ))}
        </ul>
      ) : null}

      {columns.length > 0 ? (
        <datalist id={datalistId}>
          {columns.map((c) => (
            <option
              key={c.name}
              value={c.name}
              label={c.dtype ? `${c.name} (${c.dtype})` : c.name}
            />
          ))}
        </datalist>
      ) : null}

      {groupedFields.map((group) => (
        <fieldset
          key={group.section}
          className="space-y-2 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)]/40 p-2.5"
        >
          <legend className="px-1 text-[11px] font-semibold text-[var(--color-text-secondary)]">
            {group.section}
          </legend>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {group.fields.map(([key, prop]) => {
              const meta = resolvePropMeta(prop);
              const isReq = requiredSet.has(key);
              const hasKey = Object.prototype.hasOwnProperty.call(parsedObj, key);
              const curVal = parsedObj[key];
              const isExplicitNull = hasKey && curVal === null;
              const fieldId = `${stepLabel}-${key}`.replace(/[^a-zA-Z0-9_-]/g, "_");
              const hintId = `${fieldId}-hint`;
              const errId = `${fieldId}-err`;
              const fieldErr = validation.fieldErrors[key];
              const constraintHint = formatConstraintHint(meta);
              const isColField = isColumnParameterName(key);
              const isMultiColField = isMultiColumnParameterName(key);
              const describedBy = [constraintHint ? hintId : null, fieldErr ? errId : null]
                .filter(Boolean)
                .join(" ") || undefined;

              const nullControls =
                meta.nullable && !isReq ? (
                  <span className="ml-auto inline-flex items-center gap-1.5 text-[10px]">
                    <button
                      type="button"
                      onClick={() => updateField(key, isExplicitNull ? undefined : null)}
                      className={`underline focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                        isExplicitNull
                          ? "font-semibold text-[var(--color-accent-primary)]"
                          : "text-[var(--color-text-muted)]"
                      }`}
                    >
                      {isExplicitNull ? "null (omit)" : "set null"}
                    </button>
                    {hasKey ? (
                      <button
                        type="button"
                        onClick={() => updateField(key, undefined)}
                        className="text-[var(--color-text-muted)] underline focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
                      >
                        omit
                      </button>
                    ) : null}
                  </span>
                ) : null;

              if (meta.kind === "boolean") {
                return (
                  <div key={key} className="space-y-0.5">
                    <div className="flex items-center gap-2">
                      <label htmlFor={fieldId} className="inline-flex items-center gap-2 text-xs">
                        <input
                          id={fieldId}
                          type="checkbox"
                          disabled={isExplicitNull}
                          checked={typeof curVal === "boolean" ? curVal : Boolean(prop.default)}
                          aria-invalid={Boolean(fieldErr)}
                          aria-describedby={describedBy}
                          onChange={(e) => updateField(key, e.target.checked)}
                        />
                        <span className="font-mono text-[var(--color-text-primary)]">{key}</span>
                      </label>
                      {nullControls}
                    </div>
                    {constraintHint ? (
                      <p id={hintId} className="text-[10px] text-[var(--color-text-muted)]">
                        {constraintHint}
                      </p>
                    ) : null}
                    {fieldErr ? (
                      <p id={errId} role="alert" className="text-[10px] text-[var(--color-status-critical-text)]">
                        {fieldErr}
                      </p>
                    ) : null}
                  </div>
                );
              }

              if (meta.kind === "enum" && meta.enumValues) {
                const valStr = curVal === undefined || curVal === null ? "" : String(curVal);
                return (
                  <div key={key} className="space-y-1">
                    <div className="flex items-center gap-1">
                      <label
                        htmlFor={fieldId}
                        className="font-mono text-[11px] text-[var(--color-text-secondary)]"
                      >
                        {key}
                        {isReq ? " *" : ""}
                      </label>
                      {nullControls}
                    </div>
                    <select
                      id={fieldId}
                      disabled={isExplicitNull}
                      value={valStr}
                      aria-invalid={Boolean(fieldErr)}
                      aria-describedby={describedBy}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw === "") {
                          updateField(key, undefined);
                          return;
                        }
                        const matched = meta.enumValues?.find((v) => String(v) === raw);
                        updateField(key, matched !== undefined ? matched : raw);
                      }}
                      className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs disabled:opacity-50"
                    >
                      {!isReq || !hasKey ? <option value="">(select / default)</option> : null}
                      {meta.enumValues.map((opt) => (
                        <option key={String(opt)} value={String(opt)}>
                          {String(opt)}
                        </option>
                      ))}
                    </select>
                    {constraintHint ? (
                      <p id={hintId} className="text-[10px] text-[var(--color-text-muted)]">
                        {constraintHint}
                      </p>
                    ) : null}
                    {fieldErr ? (
                      <p id={errId} role="alert" className="text-[10px] text-[var(--color-status-critical-text)]">
                        {fieldErr}
                      </p>
                    ) : null}
                  </div>
                );
              }

              if (meta.kind === "integer" || meta.kind === "number") {
                return (
                  <div key={key} className="space-y-1">
                    <div className="flex items-center gap-1">
                      <label
                        htmlFor={fieldId}
                        className="font-mono text-[11px] text-[var(--color-text-secondary)]"
                      >
                        {key}
                        {isReq ? " *" : ""}
                      </label>
                      {nullControls}
                    </div>
                    <input
                      id={fieldId}
                      type="number"
                      disabled={isExplicitNull}
                      step={meta.kind === "integer" ? "1" : "any"}
                      min={meta.minimum}
                      max={meta.maximum}
                      value={typeof curVal === "number" ? String(curVal) : ""}
                      placeholder={
                        isExplicitNull
                          ? "null"
                          : meta.hasDefault && meta.defaultValue !== null
                            ? String(meta.defaultValue)
                            : ""
                      }
                      aria-invalid={Boolean(fieldErr)}
                      aria-describedby={describedBy}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw === "") {
                          updateField(key, undefined);
                          return;
                        }
                        const n = meta.kind === "integer" ? Number.parseInt(raw, 10) : Number(raw);
                        if (Number.isFinite(n)) updateField(key, n);
                      }}
                      className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs disabled:opacity-50"
                    />
                    {constraintHint ? (
                      <p id={hintId} className="text-[10px] text-[var(--color-text-muted)]">
                        {constraintHint}
                      </p>
                    ) : null}
                    {fieldErr ? (
                      <p id={errId} role="alert" className="text-[10px] text-[var(--color-status-critical-text)]">
                        {fieldErr}
                      </p>
                    ) : null}
                  </div>
                );
              }

              if (meta.kind === "array") {
                const selectedArr = Array.isArray(curVal) ? curVal.map(String) : [];
                const arrText = Array.isArray(curVal) ? curVal.join(", ") : "";
                return (
                  <div key={key} className="space-y-1 sm:col-span-2">
                    <div className="flex items-center gap-1">
                      <label
                        htmlFor={fieldId}
                        className="font-mono text-[11px] text-[var(--color-text-secondary)]"
                      >
                        {key} (comma-separated){isReq ? " *" : ""}
                      </label>
                      {nullControls}
                    </div>
                    <input
                      id={fieldId}
                      type="text"
                      disabled={isExplicitNull}
                      value={arrText}
                      aria-invalid={Boolean(fieldErr)}
                      aria-describedby={describedBy}
                      onChange={(e) => {
                        const parts = e.target.value
                          .split(",")
                          .map((p) => p.trim())
                          .filter(Boolean);
                        if (parts.length === 0 && !isReq) {
                          updateField(key, []);
                          return;
                        }
                        if (meta.itemType === "number" || meta.itemType === "integer") {
                          const nums = parts.map((p) => Number(p)).filter((n) => Number.isFinite(n));
                          updateField(key, nums);
                        } else {
                          updateField(key, parts);
                        }
                      }}
                      className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs disabled:opacity-50"
                    />
                    {isMultiColField && columns.length > 0 && !isExplicitNull ? (
                      <div
                        role="group"
                        aria-label={`${key} column selector`}
                        className="flex flex-wrap gap-1 pt-0.5"
                      >
                        {columns.map((c) => {
                          const active = selectedArr.includes(c.name);
                          return (
                            <button
                              key={c.name}
                              type="button"
                              aria-pressed={active}
                              onClick={() => {
                                const next = active
                                  ? selectedArr.filter((x) => x !== c.name)
                                  : [...selectedArr, c.name];
                                updateField(key, next);
                              }}
                              className={`rounded border px-1.5 py-0.5 font-mono text-[10px] transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                                active
                                  ? "border-[var(--color-accent-primary)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                                  : "border-[var(--color-border-subtle)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
                              }`}
                            >
                              {c.name}
                              {c.dtype ? ` · ${c.dtype}` : ""}
                            </button>
                          );
                        })}
                      </div>
                    ) : null}
                    {constraintHint ? (
                      <p id={hintId} className="text-[10px] text-[var(--color-text-muted)]">
                        {constraintHint}
                      </p>
                    ) : null}
                    {fieldErr ? (
                      <p id={errId} role="alert" className="text-[10px] text-[var(--color-status-critical-text)]">
                        {fieldErr}
                      </p>
                    ) : null}
                  </div>
                );
              }

              return (
                <div key={key} className="space-y-1">
                  <div className="flex items-center gap-1">
                    <label
                      htmlFor={fieldId}
                      className="font-mono text-[11px] text-[var(--color-text-secondary)]"
                    >
                      {key}
                      {isReq ? " *" : ""}
                    </label>
                    {nullControls}
                  </div>
                  <input
                    id={fieldId}
                    type="text"
                    disabled={isExplicitNull}
                    list={isColField && columns.length > 0 ? datalistId : undefined}
                    value={typeof curVal === "string" ? curVal : ""}
                    placeholder={
                      isExplicitNull
                        ? "null"
                        : meta.hasDefault && typeof meta.defaultValue === "string"
                          ? meta.defaultValue
                          : ""
                    }
                    aria-invalid={Boolean(fieldErr)}
                    aria-describedby={describedBy}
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
                    className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono text-xs disabled:opacity-50"
                  />
                  {constraintHint ? (
                    <p id={hintId} className="text-[10px] text-[var(--color-text-muted)]">
                      {constraintHint}
                    </p>
                  ) : null}
                  {fieldErr ? (
                    <p id={errId} role="alert" className="text-[10px] text-[var(--color-status-critical-text)]">
                      {fieldErr}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        </fieldset>
      ))}
    </div>
  );
}
