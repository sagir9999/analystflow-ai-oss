"use client";

import { Search } from "lucide-react";
import { useMemo, useState } from "react";
import { StatusLabel } from "@/components/ui/status-label";
import {
  buildManualCategorySummaries,
  filterTools,
  groupToolsByNamespace,
  type ScopeFilter,
} from "@/lib/analytical/tool-catalog";
import type { AnalyticalToolRead } from "@/types/analytical";

export function ToolPicker({
  tools,
  stepLabel,
  selectedToolId,
  onSelectTool,
}: {
  readonly tools: readonly AnalyticalToolRead[];
  readonly stepLabel: string;
  readonly selectedToolId: string;
  readonly onSelectTool: (toolId: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [namespaceFilter, setNamespaceFilter] = useState<string>("all");
  const [scopeFilter, setScopeFilter] = useState<ScopeFilter>("all");

  const manualTools = useMemo(
    () => tools.filter((t) => t.available_for_manual_plans),
    [tools],
  );
  const nonPlanTools = useMemo(
    () => tools.filter((t) => !t.available_for_manual_plans),
    [tools],
  );
  const categorySummaries = useMemo(
    () => buildManualCategorySummaries(tools),
    [tools],
  );
  const filteredManual = useMemo(
    () =>
      filterTools(tools, {
        search,
        namespace: namespaceFilter,
        scope: scopeFilter,
      }),
    [namespaceFilter, scopeFilter, search, tools],
  );
  const groupedManual = useMemo(
    () => groupToolsByNamespace(filteredManual),
    [filteredManual],
  );

  const selectedTool = useMemo(
    () => tools.find((t) => t.tool_id === selectedToolId) ?? null,
    [selectedToolId, tools],
  );

  // Keep the currently selected tool visible in the select even when active filters hide it.
  const selectedHiddenByFilter = Boolean(
    selectedTool &&
      selectedTool.available_for_manual_plans &&
      !filteredManual.some((t) => t.tool_id === selectedTool.tool_id),
  );

  const coreCount = useMemo(
    () => manualTools.filter((t) => t.release_scope === "Core MVP").length,
    [manualTools],
  );
  const conditionalCount = useMemo(
    () => manualTools.filter((t) => t.release_scope !== "Core MVP").length,
    [manualTools],
  );

  return (
    <div className="space-y-2.5">
      <div className="grid grid-cols-1 gap-2 md:grid-cols-[1fr_auto]">
        <div className="relative">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[var(--color-text-muted)]"
          />
          <input
            type="search"
            aria-label={`${stepLabel} search tools`}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter tools by ID, category, or description…"
            className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] py-1.5 pl-8 pr-2.5 text-xs text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
          />
        </div>
        <div
          role="group"
          aria-label={`${stepLabel} release scope filter`}
          className="flex flex-wrap items-center gap-1"
        >
          {(
            [
              { id: "all", label: `All (${manualTools.length})` },
              { id: "Core MVP", label: `Core MVP (${coreCount})` },
              { id: "Conditional V1", label: `Conditional V1 (${conditionalCount})` },
            ] as const
          ).map((item) => {
            const active = scopeFilter === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-pressed={active}
                onClick={() => setScopeFilter(item.id)}
                className={`rounded-md border px-2 py-1 text-[11px] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                  active
                    ? "border-[var(--color-accent-primary)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                    : "border-[var(--color-border-subtle)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      <div
        role="group"
        aria-label={`${stepLabel} category filter`}
        className="flex flex-wrap items-center gap-1"
      >
        <button
          type="button"
          aria-pressed={namespaceFilter === "all"}
          onClick={() => setNamespaceFilter("all")}
          className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
            namespaceFilter === "all"
              ? "border-[var(--color-accent-primary)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
              : "border-[var(--color-border-subtle)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
          }`}
        >
          All categories ({manualTools.length})
        </button>
        {categorySummaries.map((cat) => {
          const active = namespaceFilter === cat.namespace;
          return (
            <button
              key={cat.namespace}
              type="button"
              aria-pressed={active}
              onClick={() => setNamespaceFilter(cat.namespace)}
              className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                active
                  ? "border-[var(--color-accent-primary)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                  : "border-[var(--color-border-subtle)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
              }`}
            >
              {cat.namespace} ({cat.count})
            </button>
          );
        })}
        <span aria-live="polite" className="ml-auto text-[11px] text-[var(--color-text-muted)]">
          Showing {filteredManual.length} of {manualTools.length} manual tools
        </span>
      </div>

      <select
        aria-label={`${stepLabel} tool`}
        value={selectedToolId}
        onChange={(e) => onSelectTool(e.target.value)}
        className="w-full rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2.5 py-1.5 font-mono text-xs text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
      >
        {selectedHiddenByFilter && selectedTool ? (
          <optgroup label="Current Selection (outside active filter)">
            <option value={selectedTool.tool_id}>
              {selectedTool.tool_id} (v{selectedTool.version})
            </option>
          </optgroup>
        ) : null}
        {groupedManual.map((group) => (
          <optgroup key={group.namespace} label={`${group.label} (${group.tools.length})`}>
            {group.tools.map((t) => (
              <option key={t.tool_id} value={t.tool_id}>
                {t.tool_id} (v{t.version})
              </option>
            ))}
          </optgroup>
        ))}
        {nonPlanTools.length > 0 ? (
          <optgroup
            label={`Non-Analytical-Plan Catalog Tools (${nonPlanTools.length} — disabled here)`}
          >
            {nonPlanTools.map((t) => (
              <option key={t.tool_id} value={t.tool_id} disabled>
                {t.tool_id} [disabled in analytical plans]
              </option>
            ))}
          </optgroup>
        ) : null}
      </select>

      {selectedTool ? (
        <div className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-1.5">
            <StatusLabel
              tone={selectedTool.release_scope === "Core MVP" ? "success" : "warning"}
              label={selectedTool.release_scope}
            />
            <StatusLabel
              tone="neutral"
              label={`risk ${selectedTool.materiality_tier}`}
            />
            <StatusLabel
              tone="neutral"
              label={
                selectedTool.enabled_for_ai_agents
                  ? "AI execution enabled"
                  : "AI execution disabled"
              }
            />
            <span className="font-mono text-[var(--color-text-muted)]">
              v{selectedTool.version} · {selectedTool.namespace}
            </span>
          </div>
          <p className="mt-1 text-[var(--color-text-secondary)]">{selectedTool.description}</p>
        </div>
      ) : null}
    </div>
  );
}
