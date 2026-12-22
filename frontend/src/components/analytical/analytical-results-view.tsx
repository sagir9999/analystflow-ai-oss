"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Download, Info, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";
import { analyticalApi } from "@/lib/api/analytical-client";
import { queryKeys } from "@/lib/query/keys";
import type { AnalyticalResultRead } from "@/types/analytical";

function formatCellValue(val: unknown): string {
  if (val === null || val === undefined) return "NULL (undefined)";
  if (typeof val === "boolean") return val ? "true" : "false";
  if (typeof val === "number") {
    if (!Number.isFinite(val)) return "non-finite";
    return Number.isInteger(val) ? String(val) : val.toPrecision(12).replace(/\.?0+$/, "");
  }
  if (typeof val === "string") return val;
  return JSON.stringify(val);
}

function SimpleBarChart({
  title,
  items,
}: {
  readonly title: string;
  readonly items: readonly { readonly label: string; readonly value: number }[];
}) {
  const maxVal = Math.max(...items.map((i) => Math.abs(i.value)), 0);
  if (items.length === 0 || maxVal <= 0) return null;
  return (
    <figure className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
      <figcaption className="mb-2 text-xs font-medium text-[var(--color-text-secondary)]">
        {title}
      </figcaption>
      <div className="space-y-1.5" role="list" aria-label={title}>
        {items.slice(0, 20).map((item, idx) => {
          const pct = Math.min(100, Math.round((Math.abs(item.value) / maxVal) * 100));
          return (
            <div key={`${item.label}-${idx}`} role="listitem" className="grid grid-cols-[minmax(72px,140px)_1fr_auto] items-center gap-2 text-xs">
              <span className="truncate font-mono text-[var(--color-text-secondary)]" title={item.label}>
                {item.label}
              </span>
              <div className="h-3 w-full overflow-hidden rounded bg-[var(--color-bg-surface)]">
                <div
                  className="h-full rounded bg-[var(--color-accent-primary)]"
                  style={{ width: `${Math.max(pct, item.value !== 0 ? 2 : 0)}%` }}
                  aria-hidden="true"
                />
              </div>
              <span className="font-mono text-[var(--color-text-primary)]">{formatCellValue(item.value)}</span>
            </div>
          );
        })}
      </div>
    </figure>
  );
}

function ResultVisualization({ result }: { readonly result: AnalyticalResultRead }) {
  const v = result.values;

  if (result.tool_id === "eda:univariate" && v.kind === "numeric") {
    const counts = Array.isArray(v.histogram_counts) ? (v.histogram_counts as number[]) : [];
    const edges = Array.isArray(v.histogram_edges) ? (v.histogram_edges as number[]) : [];
    const bars = counts.map((c, i) => ({
      label:
        edges[i] !== undefined && edges[i + 1] !== undefined
          ? `${formatCellValue(edges[i])}–${formatCellValue(edges[i + 1])}`
          : `Bin ${i + 1}`,
      value: Number(c),
    }));
    return <SimpleBarChart title="Histogram bin counts (backend computed)" items={bars} />;
  }

  if (result.tool_id === "descriptive:frequency" && Array.isArray(v.items)) {
    const bars = (v.items as Array<{ value?: unknown; count?: number }>).map((row) => ({
      label: row.value === null ? "NULL" : String(row.value),
      value: Number(row.count ?? 0),
    }));
    return <SimpleBarChart title="Frequency distribution (top values)" items={bars} />;
  }

  if (
    (result.tool_id === "descriptive:grouped_summary" ||
      result.tool_id === "eda:grouped_comparison" ||
      result.tool_id === "eda:distribution_comparison" ||
      result.tool_id === "business:grouped_kpis") &&
    Array.isArray(v.groups)
  ) {
    const groups = v.groups as Array<Record<string, unknown>>;
    const metricKey = result.tool_id === "business:grouped_kpis" ? "sum" : "mean";
    const bars = groups
      .filter((g) => typeof g[metricKey] === "number")
      .map((g) => ({ label: String(g.group), value: Number(g[metricKey]) }));
    return (
      <div className="space-y-3">
        <SimpleBarChart title={`Grouped ${metricKey} (backend computed)`} items={bars} />
        <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
          <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
            <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Group</th>
                <th scope="col" className="px-3 py-2 font-medium">Count</th>
                <th scope="col" className="px-3 py-2 font-medium">Sum</th>
                <th scope="col" className="px-3 py-2 font-medium">Mean</th>
                <th scope="col" className="px-3 py-2 font-medium">Median</th>
                <th scope="col" className="px-3 py-2 font-medium">Min</th>
                <th scope="col" className="px-3 py-2 font-medium">Max</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--color-border-subtle)] font-mono">
              {groups.map((g, i) => (
                <tr key={i}>
                  <td className="px-3 py-1.5 text-[var(--color-text-primary)]">{formatCellValue(g.group)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(g.count)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(g.sum)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(g.mean)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(g.median)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(g.min)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(g.max)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  if (result.tool_id === "eda:correlation_matrix" && v.matrix && typeof v.matrix === "object") {
    const cols = Array.isArray(v.columns) ? (v.columns as string[]) : [];
    const matrix = v.matrix as Record<string, Record<string, number | null>>;
    return (
      <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
        <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
          <caption className="sr-only">Correlation matrix ({String(v.method ?? "pearson")})</caption>
          <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">Variable</th>
              {cols.map((c) => (
                <th key={c} scope="col" className="px-3 py-2 font-mono font-medium">{c}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--color-border-subtle)] font-mono">
            {cols.map((r) => (
              <tr key={r}>
                <th scope="row" className="px-3 py-1.5 font-medium text-[var(--color-text-primary)]">{r}</th>
                {cols.map((c) => {
                  const cell = matrix[r]?.[c] ?? null;
                  return (
                    <td key={c} className="px-3 py-1.5">
                      {cell === null ? "NULL" : formatCellValue(cell)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (result.tool_id === "eda:cross_tabulation" && Array.isArray(v.table)) {
    const cols = Array.isArray(v.columns) ? (v.columns as unknown[]).map(String) : [];
    const rows = v.table as Array<{ row_label: unknown; counts: Record<string, number> }>;
    return (
      <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
        <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
          <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">Row</th>
              {cols.map((c) => (
                <th key={c} scope="col" className="px-3 py-2 font-mono font-medium">{c}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--color-border-subtle)] font-mono">
            {rows.map((row, idx) => (
              <tr key={idx}>
                <th scope="row" className="px-3 py-1.5 font-medium">{formatCellValue(row.row_label)}</th>
                {cols.map((c) => (
                  <td key={c} className="px-3 py-1.5">{formatCellValue(row.counts[c] ?? 0)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }

  if (
    (result.tool_id === "business:growth_rate" || result.tool_id === "business:trend_analysis") &&
    Array.isArray(v.items)
  ) {
    const items = v.items as Array<Record<string, unknown>>;
    const metricKey = result.tool_id === "business:growth_rate" ? "growth_rate" : "index";
    const bars = items
      .filter((i) => typeof i[metricKey] === "number")
      .map((i) => ({ label: String(i.period), value: Number(i[metricKey]) }));
    return (
      <div className="space-y-3">
        <SimpleBarChart title={`Period ${metricKey} (backend computed)`} items={bars} />
        <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
          <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
            <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Period</th>
                <th scope="col" className="px-3 py-2 font-medium">Value</th>
                <th scope="col" className="px-3 py-2 font-medium">{metricKey}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--color-border-subtle)] font-mono">
              {items.map((item, idx) => (
                <tr key={idx}>
                  <td className="px-3 py-1.5">{formatCellValue(item.period)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(item.value)}</td>
                  <td className="px-3 py-1.5">{formatCellValue(item[metricKey])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  // Fallback structured key-value table for descriptive & correlation & profitability metrics.
  const entries = Object.entries(v);
  return (
    <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
      <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
        <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">Metric</th>
            <th scope="col" className="px-3 py-2 font-medium">Value</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-[var(--color-border-subtle)]">
          {entries.map(([k, val]) => (
            <tr key={k}>
              <th scope="row" className="px-3 py-1.5 font-medium text-[var(--color-text-secondary)]">{k}</th>
              <td className="px-3 py-1.5 font-mono text-[var(--color-text-primary)]">
                {formatCellValue(val)}
                {result.units[k] ? (
                  <span className="ml-1 text-[var(--color-text-muted)]">({result.units[k]})</span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AnalyticalResultCard({
  userId,
  workspaceId,
  result,
}: {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly result: AnalyticalResultRead;
}) {
  const [showMethodology, setShowMethodology] = useState(false);
  const methodologyQuery = useQuery({
    queryKey: queryKeys.analyticalResults.methodology(userId, workspaceId, result.id),
    queryFn: ({ signal }) => analyticalApi.getResultMethodology(result.id, signal),
    enabled: showMethodology && Boolean(userId && workspaceId),
  });

  const isBlocked = result.governance_status === "blocked";
  const isTruncated =
    result.values.truncated === true || result.values.modes_truncated === true;

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-[var(--color-text-primary)]">
            <code className="font-mono">{result.tool_id}</code>{" "}
            <span className="text-xs font-normal text-[var(--color-text-muted)]">
              v{result.tool_version}
            </span>
          </h4>
          <p className="text-xs text-[var(--color-text-secondary)]">
            {result.method_name} · n={result.valid_sample_count} · SHA-256{" "}
            <code className="font-mono">{result.result_sha256.slice(0, 12)}…</code>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusLabel
            tone={isBlocked ? "critical" : "warning"}
            label={isBlocked ? "blocked (validation failure)" : "pending_gate (not G3 approved)"}
          />
          <a
            href={analyticalApi.resultDownloadUrl(result.id)}
            download={`analytical-result-${result.id}.json`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--color-border-strong)] px-2.5 py-1 text-xs font-medium text-[var(--color-text-primary)] hover:bg-[var(--color-interactive-hover)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
          >
            <Download aria-hidden="true" className="h-3.5 w-3.5" />
            <span>JSON Export</span>
          </a>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        {isTruncated ? (
          <div className="flex items-start gap-2 rounded-md border border-[var(--color-status-warning-border)] bg-[var(--color-status-warning-bg)] px-3 py-2 text-[var(--color-status-warning-text)]">
            <Info aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>Output was deterministically truncated within backend resource bounds.</span>
          </div>
        ) : null}

        {result.warnings.length > 0 ? (
          <ul className="space-y-1.5">
            {result.warnings.map((w, idx) => (
              <li
                key={idx}
                className="flex items-start gap-2 rounded-md border border-[var(--color-status-warning-border)] bg-[var(--color-status-warning-bg)] px-3 py-2 text-[var(--color-status-warning-text)]"
              >
                <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  <strong className="font-mono">{w.code ?? "WARNING"}:</strong> {w.message}
                  {w.non_dismissible ? " (non-dismissible)" : ""}
                </span>
              </li>
            ))}
          </ul>
        ) : null}

        <ResultVisualization result={result} />

        {result.undefined_explanations.length > 0 ? (
          <div className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
            <p className="font-semibold text-[var(--color-text-primary)]">Undefined Metrics</p>
            <ul className="mt-1 space-y-1 text-[var(--color-text-secondary)]">
              {result.undefined_explanations.map((u, idx) => (
                <li key={idx}>
                  <code className="font-mono">{u.metric_name}</code>: {u.reason}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <div className="flex items-start gap-2 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-[var(--color-text-muted)]">
          <ShieldAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{result.interpretation_disclaimer}</span>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
            Dataset SHA-256: {result.dataset_sha256.slice(0, 16)}… · Plan{" "}
            {result.plan_version_id.slice(0, 8)}
          </span>
          <Button
            variant="ghost"
            size="sm"
            type="button"
            onClick={() => setShowMethodology((prev) => !prev)}
          >
            {showMethodology ? "Hide Methodology & Provenance" : "View Methodology & Provenance"}
          </Button>
        </div>

        {showMethodology ? (
          <div className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3 text-xs text-[var(--color-text-secondary)]">
            {methodologyQuery.isPending ? (
              <p>Loading methodology…</p>
            ) : methodologyQuery.isError ? (
              <p className="text-[var(--color-status-critical-text)]">
                Unable to load methodology metadata.
              </p>
            ) : methodologyQuery.data ? (
              <div className="space-y-2">
                <p>
                  <strong>Assumptions:</strong>{" "}
                  {methodologyQuery.data.assumptions.length > 0
                    ? methodologyQuery.data.assumptions.join(" · ")
                    : "None recorded"}
                </p>
                <p>
                  <strong>Limitations:</strong> {methodologyQuery.data.limitations.join(" · ")}
                </p>
                <p className="break-all font-mono text-[11px] text-[var(--color-text-muted)]">
                  Reproducibility: {JSON.stringify(methodologyQuery.data.reproducibility)}
                </p>
              </div>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
