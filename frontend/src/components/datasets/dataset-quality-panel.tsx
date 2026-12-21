"use client";

import { useQuery } from "@tanstack/react-query";
import { ShieldAlert } from "lucide-react";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { QualitySeverity, QualityStatus } from "@/types/dataset";

function statusTone(status: QualityStatus): StatusTone {
  if (status === "good") return "success";
  if (status === "warnings") return "warning";
  return "critical";
}

function statusLabel(status: QualityStatus): string {
  if (status === "good") return "Good";
  if (status === "warnings") return "Warnings";
  return "Issues Detected";
}

function severityTone(severity: QualitySeverity): StatusTone {
  if (severity === "high") return "critical";
  if (severity === "warning") return "warning";
  return "info";
}

function ColumnListBlock({
  label,
  columns,
}: {
  readonly label: string;
  readonly columns: readonly string[];
}) {
  return (
    <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
      <p className="text-xs font-medium text-[var(--color-text-secondary)]">
        {label}{" "}
        <span className="font-mono text-[var(--color-text-muted)]">({columns.length})</span>
      </p>
      {columns.length === 0 ? (
        <p className="mt-1.5 text-xs text-[var(--color-text-muted)]">None detected</p>
      ) : (
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {columns.map((col) => (
            <span
              key={col}
              className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-2 py-0.5 font-mono text-[11px] text-[var(--color-text-primary)]"
            >
              {col}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export interface DatasetQualityPanelProps {
  readonly versionId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly onGoToProfile: () => void;
}

/**
 * Displays backend-computed dataset quality status, categorized indicator lists, structured flags,
 * and heuristic PII sensitivity disclaimer without mutating rows automatically.
 */
export function DatasetQualityPanel({
  versionId,
  userId,
  workspaceId,
  onGoToProfile,
}: DatasetQualityPanelProps) {
  const qualityQuery = useQuery({
    queryKey: queryKeys.datasetVersions.quality(userId, workspaceId, versionId),
    queryFn: ({ signal }) => analystFlowApi.getDatasetVersionQuality(versionId, signal),
    retry: (failureCount, error) => {
      if (error instanceof ApiClientError && error.status === 404) return false;
      return failureCount < 1;
    },
  });

  if (qualityQuery.isPending) {
    return (
      <LoadingState
        label="Loading data quality report"
        detail="Retrieving authoritative quality flags from backend profiling snapshot."
      />
    );
  }

  if (qualityQuery.isError) {
    const err = qualityQuery.error;
    if (err instanceof ApiClientError && err.status === 404) {
      return (
        <EmptyState
          badgeLabel="Not profiled"
          title="Quality report is not available yet"
          description="Run profiling on this dataset version first to compute missingness, duplicate, outlier, ambiguity, and heuristic PII indicators."
          action={
            <button
              type="button"
              onClick={onGoToProfile}
              className="rounded-lg border border-[var(--color-accent-primary)]/45 bg-[var(--color-interactive-active)] px-3 py-1.5 text-xs font-medium text-[var(--color-text-primary)] hover:bg-[var(--color-accent-primary)]/25 focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
            >
              Open Profile Tab
            </button>
          }
        />
      );
    }
    return (
      <ErrorState
        title="Unable to load quality report"
        message={err instanceof ApiClientError ? err.detail : "Failed to fetch quality indicators."}
        onRetry={() => void qualityQuery.refetch()}
      />
    );
  }

  const q = qualityQuery.data;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h4 className="text-sm font-semibold text-[var(--color-text-primary)]">
              Data Quality Summary
            </h4>
            <p className="text-xs text-[var(--color-text-muted)]">
              Computed UTC: <span className="font-mono">{q.computed_at}</span> · Diagnostic only
              (no rows automatically modified or removed).
            </p>
          </div>
          <StatusLabel tone={statusTone(q.quality_status)} label={statusLabel(q.quality_status)} />
        </CardHeader>
        <CardContent className="space-y-4">
          <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[var(--color-text-muted)]">Exact Duplicate Rows</dt>
              <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                {q.exact_duplicate_rows.toLocaleString()}
              </dd>
              <dd className="font-mono text-[11px] text-[var(--color-text-muted)]">
                {(q.duplicate_row_rate * 100).toFixed(2)}%
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[var(--color-text-muted)]">Rows With Missingness</dt>
              <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                {q.rows_with_missing_count.toLocaleString()}
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[var(--color-text-muted)]">Total Missing Cells</dt>
              <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                {q.total_missing_cells.toLocaleString()}
              </dd>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
              <dt className="text-[var(--color-text-muted)]">Potential PII Columns</dt>
              <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                {q.potential_pii_columns.length}
              </dd>
            </div>
          </dl>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <ColumnListBlock label="Empty Columns" columns={q.empty_columns} />
            <ColumnListBlock label="Constant Columns" columns={q.constant_columns} />
            <ColumnListBlock label="High Missingness" columns={q.high_missingness_columns} />
            <ColumnListBlock label="Any Missingness" columns={q.any_missingness_columns} />
            <ColumnListBlock label="IQR Outliers" columns={q.outlier_iqr_columns} />
            <ColumnListBlock label="Z-Score Outliers" columns={q.outlier_zscore_columns} />
            <ColumnListBlock label="Type Ambiguity" columns={q.type_ambiguity_columns} />
            <ColumnListBlock label="Potential PII" columns={q.potential_pii_columns} />
          </div>

          <div className="space-y-2">
            <h5 className="text-xs font-semibold uppercase tracking-wide text-[var(--color-text-secondary)]">
              Quality Flags ({q.flags.length})
            </h5>
            {q.flags.length === 0 ? (
              <p className="text-xs text-[var(--color-text-muted)]">
                No quality warning or issue flags raised on this version.
              </p>
            ) : (
              <ul className="space-y-2">
                {q.flags.map((flag, idx) => (
                  <li
                    key={`${flag.code}-${flag.column ?? "dataset"}-${idx}`}
                    className="flex flex-col gap-1.5 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2.5 text-xs sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="space-y-0.5">
                      <p className="font-medium text-[var(--color-text-primary)]">
                        <span className="font-mono">{flag.code}</span>
                        {flag.column ? (
                          <span className="ml-2 font-mono text-[var(--color-text-muted)]">
                            column: {flag.column}
                          </span>
                        ) : null}
                      </p>
                      <p className="text-[var(--color-text-secondary)]">{flag.detail}</p>
                    </div>
                    <StatusLabel
                      tone={severityTone(flag.severity)}
                      label={flag.severity}
                      className="shrink-0"
                    />
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="flex items-start gap-2.5 rounded-lg border border-[var(--color-status-warning)]/35 bg-[var(--color-status-warning)]/10 px-3 py-2.5 text-xs text-[var(--color-status-warning-text)]">
            <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <p>{q.sensitivity_disclaimer}</p>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
