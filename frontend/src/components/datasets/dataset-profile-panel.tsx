"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Play, RefreshCw, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { ColumnProfile, JobStatus } from "@/types/dataset";

function formatStat(val: number | null): string {
  if (val === null) return "—";
  if (Number.isInteger(val)) return val.toLocaleString();
  return val.toLocaleString(undefined, { maximumFractionDigits: 4 });
}

function jobTone(status: JobStatus): StatusTone {
  if (status === "succeeded") return "success";
  if (status === "failed" || status === "cancelled") return "critical";
  if (status === "running") return "info";
  return "warning";
}

function ColumnDistributionCard({ col }: { readonly col: ColumnProfile }) {
  const maxHist = col.histogram.reduce((m, b) => Math.max(m, b.count), 0);
  const maxTop = col.top_values.reduce((m, t) => Math.max(m, t.count), 0);
  const undefinedEntries = Object.entries(col.undefined_explanations);

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 py-3">
        <div className="space-y-0.5">
          <h5 className="font-mono text-sm font-semibold text-[var(--color-text-primary)]">
            {col.name}
          </h5>
          <p className="font-mono text-[11px] text-[var(--color-text-muted)]">
            {col.duckdb_dtype} · logical: {col.logical_type} · distinct: {col.distinct_count}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {col.is_empty ? <StatusLabel tone="critical" label="Empty" /> : null}
          {col.is_constant ? <StatusLabel tone="warning" label="Constant" /> : null}
          {col.type_ambiguity_flag ? <StatusLabel tone="info" label="Type ambiguity" /> : null}
          {col.potential_pii ? (
            <StatusLabel
              tone="warning"
              label={`Potential PII (${col.pii_categories.join(", ") || "flagged"})`}
            />
          ) : null}
          {col.missing_count > 0 ? (
            <StatusLabel
              tone={col.missing_rate >= 0.2 ? "critical" : "warning"}
              label={`Missing ${col.missing_count} (${(col.missing_rate * 100).toFixed(1)}%)`}
            />
          ) : (
            <StatusLabel tone="success" label="No missing" />
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-xs">
        {col.logical_type === "integer" || col.logical_type === "float" ? (
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
            <div>
              <dt className="text-[var(--color-text-muted)]">Count</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">{formatStat(col.count)}</dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Min</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.min_value)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Q25</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">{formatStat(col.q25)}</dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Median</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.median)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Mean</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">{formatStat(col.mean)}</dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Q75</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">{formatStat(col.q75)}</dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Max</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.max_value)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">IQR</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">{formatStat(col.iqr)}</dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Std Dev (samp)</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.sample_std_dev)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Skewness</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.skewness)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">IQR Outliers</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.outlier_count_iqr)}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Z-Score Outliers</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {formatStat(col.outlier_count_zscore)}
              </dd>
            </div>
          </dl>
        ) : null}

        {col.logical_type === "temporal" ? (
          <dl className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div>
              <dt className="text-[var(--color-text-muted)]">Earliest Timestamp</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {col.min_timestamp ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-[var(--color-text-muted)]">Latest Timestamp</dt>
              <dd className="font-mono text-[var(--color-text-primary)]">
                {col.max_timestamp ?? "—"}
              </dd>
            </div>
          </dl>
        ) : null}

        {undefinedEntries.length > 0 ? (
          <div className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-[11px] text-[var(--color-text-muted)]">
            {undefinedEntries.map(([metric, reason]) => (
              <p key={metric}>
                <span className="font-mono text-[var(--color-text-secondary)]">{metric}:</span>{" "}
                {reason}
              </p>
            ))}
          </div>
        ) : null}

        {col.histogram.length > 0 ? (
          <div className="space-y-1">
            <p className="text-[11px] font-medium text-[var(--color-text-secondary)]">
              Distribution histogram (10 equal-width bins)
            </p>
            <div className="grid grid-cols-10 items-end gap-1 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2">
              {col.histogram.map((bin, idx) => {
                const heightPct = maxHist > 0 ? Math.max(bin.count > 0 ? 8 : 0, Math.round((bin.count / maxHist) * 100)) : 0;
                return (
                  <div
                    key={idx}
                    title={`[${formatStat(bin.lower)}, ${formatStat(bin.upper)}]: ${bin.count}`}
                    className="flex flex-col items-center gap-1"
                  >
                    <div className="flex h-12 w-full items-end">
                      <div
                        className="w-full rounded-t-sm bg-[var(--color-accent-primary)]/80"
                        style={{ height: `${heightPct}%` }}
                      />
                    </div>
                    <span className="font-mono text-[10px] text-[var(--color-text-muted)]">
                      {bin.count}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}

        {col.top_values_redacted ? (
          <div className="flex items-start gap-2 rounded-md border border-[var(--color-status-warning)]/40 bg-[var(--color-status-warning)]/10 px-3 py-2 text-xs text-[var(--color-status-warning-text)]">
            <ShieldAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              <strong>Values redacted (potential PII).</strong> Sample frequencies are suppressed
              (basis: <span className="font-mono">{col.pii_detection_basis}</span>).
            </span>
          </div>
        ) : col.top_values.length > 0 ? (
          <div className="space-y-1">
            <p className="text-[11px] font-medium text-[var(--color-text-secondary)]">
              Top values (up to 10)
            </p>
            <ul className="space-y-1">
              {col.top_values.map((item) => {
                const pct = maxTop > 0 ? Math.round((item.count / maxTop) * 100) : 0;
                return (
                  <li key={item.value} className="grid grid-cols-[minmax(0,1fr)_5rem_4.5rem] items-center gap-2">
                    <span className="truncate font-mono text-[11px] text-[var(--color-text-primary)]">
                      {item.value}
                    </span>
                    <div className="h-2 overflow-hidden rounded-full bg-[var(--color-bg-inset)]">
                      <div
                        className="h-full bg-[var(--color-accent-primary)]/75"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <span className="text-right font-mono text-[11px] text-[var(--color-text-muted)]">
                      {item.count} ({(item.share * 100).toFixed(1)}%)
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

export interface DatasetProfilePanelProps {
  readonly versionId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}

/**
 * Triggers durable 202 profiling jobs, polls job status and attempts while queued/running,
 * and renders authoritative DuckDB statistical distributions and PII redactions.
 */
export function DatasetProfilePanel({
  versionId,
  userId,
  workspaceId,
}: DatasetProfilePanelProps) {
  const queryClient = useQueryClient();
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [enqueueing, setEnqueueing] = useState(false);
  const [enqueueError, setEnqueueError] = useState<string | null>(null);
  const [showAttempts, setShowAttempts] = useState(false);

  const profileQuery = useQuery({
    queryKey: queryKeys.datasetVersions.profile(userId, workspaceId, versionId),
    queryFn: ({ signal }) => analystFlowApi.getDatasetVersionProfile(versionId, signal),
    retry: (failureCount, error) => {
      if (error instanceof ApiClientError && error.status === 404) return false;
      return failureCount < 1;
    },
  });

  const jobQuery = useQuery({
    queryKey: queryKeys.jobs.detail(userId, workspaceId, activeJobId ?? "none"),
    queryFn: ({ signal }) => analystFlowApi.getJob(activeJobId!, signal),
    enabled: activeJobId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "succeeded" || status === "failed" || status === "cancelled") {
        return false;
      }
      return 1200;
    },
  });

  const jobStatus = jobQuery.data?.status;
  useEffect(() => {
    if (jobStatus === "succeeded") {
      void queryClient.invalidateQueries({
        queryKey: queryKeys.datasetVersions.profile(userId, workspaceId, versionId),
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.datasetVersions.quality(userId, workspaceId, versionId),
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.datasetVersions.schema(userId, workspaceId, versionId),
      });
      void queryClient.invalidateQueries({
        queryKey: ["dataset-versions", "preview", { userId, workspaceId, versionId }],
      });
    }
  }, [jobStatus, queryClient, userId, workspaceId, versionId]);

  const displayedJobId = activeJobId ?? profileQuery.data?.job_id ?? null;
  const attemptsQuery = useQuery({
    queryKey: queryKeys.jobs.attempts(userId, workspaceId, displayedJobId ?? "none"),
    queryFn: ({ signal }) => analystFlowApi.listJobAttempts(displayedJobId!, signal),
    enabled: showAttempts && displayedJobId !== null,
  });

  async function handleStartProfiling() {
    if (enqueueing) return;
    setEnqueueing(true);
    setEnqueueError(null);
    try {
      const accepted = await analystFlowApi.enqueueProfileJob(versionId);
      setActiveJobId(accepted.job.id);
      queryClient.setQueryData(
        queryKeys.jobs.detail(userId, workspaceId, accepted.job.id),
        accepted.job,
      );
    } catch (err) {
      setEnqueueError(
        err instanceof ApiClientError ? `${err.code}: ${err.detail}` : "Failed to start profiling job.",
      );
    } finally {
      setEnqueueing(false);
    }
  }

  const jobRunning = jobStatus === "queued" || jobStatus === "running";

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h4 className="text-sm font-semibold text-[var(--color-text-primary)]">
              Dataset Profiling Job
            </h4>
            <p className="text-xs text-[var(--color-text-secondary)]">
              Executes read-only DuckDB profiling over immutable V1 Parquet (never modifies V0 or
              V1 bytes).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {displayedJobId ? (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setShowAttempts((prev) => !prev)}
              >
                {showAttempts ? "Hide Attempts" : "View Attempts"}
              </Button>
            ) : null}
            <Button
              type="button"
              variant="primary"
              size="sm"
              disabled={enqueueing || jobRunning}
              onClick={() => void handleStartProfiling()}
            >
              {jobRunning ? (
                <RefreshCw aria-hidden="true" className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play aria-hidden="true" className="h-3.5 w-3.5" />
              )}
              <span>
                {enqueueing
                  ? "Submitting…"
                  : jobRunning
                    ? "Profiling Running…"
                    : profileQuery.data
                      ? "Re-run Profiling"
                      : "Run Profiling"}
              </span>
            </Button>
          </div>
        </CardHeader>
        {(enqueueError || jobQuery.data || showAttempts) ? (
          <CardContent className="space-y-3 text-xs">
            {enqueueError ? (
              <div
                role="alert"
                className="rounded-lg border border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 px-3 py-2 text-[var(--color-status-critical-text)]"
              >
                {enqueueError}
              </div>
            ) : null}

            {jobQuery.data ? (
              <div
                role="status"
                aria-live="polite"
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2"
              >
                <div className="space-y-0.5">
                  <p className="font-mono text-[var(--color-text-primary)]">
                    Job: {jobQuery.data.id}
                  </p>
                  <p className="text-[var(--color-text-muted)]">
                    Attempts: {jobQuery.data.attempt_count}/{jobQuery.data.max_attempts} · Fencing
                    token: {jobQuery.data.fencing_token}
                  </p>
                  {jobQuery.data.error_code ? (
                    <p className="text-[var(--color-status-critical-text)]">
                      {jobQuery.data.error_code}: {jobQuery.data.error_detail ?? "Profiling failed."}
                    </p>
                  ) : null}
                </div>
                <StatusLabel tone={jobTone(jobQuery.data.status)} label={jobQuery.data.status} />
              </div>
            ) : null}

            {showAttempts ? (
              <div className="space-y-1.5 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                <p className="font-medium text-[var(--color-text-secondary)]">Attempt Ledger</p>
                {attemptsQuery.isPending ? (
                  <p className="text-[var(--color-text-muted)]">Loading attempts…</p>
                ) : attemptsQuery.isError ? (
                  <p className="text-[var(--color-status-critical-text)]">
                    Unable to load job attempts.
                  </p>
                ) : attemptsQuery.data.items.length === 0 ? (
                  <p className="text-[var(--color-text-muted)]">No execution attempts recorded yet.</p>
                ) : (
                  <ul className="space-y-1">
                    {attemptsQuery.data.items.map((attempt) => (
                      <li
                        key={attempt.id}
                        className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px]"
                      >
                        <span>
                          #{attempt.attempt_number} · token {attempt.fencing_token} ·{" "}
                          {attempt.status}
                          {attempt.error_code ? ` (${attempt.error_code})` : ""}
                        </span>
                        <span className="text-[var(--color-text-muted)]">{attempt.started_at}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </CardContent>
        ) : null}
      </Card>

      {profileQuery.isPending ? (
        <LoadingState
          label="Checking existing dataset profile"
          detail="Querying authoritative backend profile snapshot."
        />
      ) : profileQuery.isError ? (
        profileQuery.error instanceof ApiClientError && profileQuery.error.status === 404 ? (
          <EmptyState
            badgeLabel="Not profiled"
            title="No profile snapshot yet"
            description="Click 'Run Profiling' above to enqueue a durable DuckDB profiling job for this dataset version."
          />
        ) : (
          <ErrorState
            title="Unable to load dataset profile"
            message={
              profileQuery.error instanceof ApiClientError
                ? profileQuery.error.detail
                : "Failed to retrieve profiling results."
            }
            onRetry={() => void profileQuery.refetch()}
          />
        )
      ) : (
        <div className="space-y-4">
          <Card>
            <CardContent className="space-y-3 pt-4">
              <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                  <dt className="text-[var(--color-text-muted)]">Rows × Columns</dt>
                  <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                    {profileQuery.data.row_count.toLocaleString()} ×{" "}
                    {profileQuery.data.column_count}
                  </dd>
                </div>
                <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                  <dt className="text-[var(--color-text-muted)]">Exact Duplicates</dt>
                  <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                    {profileQuery.data.exact_duplicate_rows.toLocaleString()}
                  </dd>
                </div>
                <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                  <dt className="text-[var(--color-text-muted)]">Missing Cells</dt>
                  <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                    {profileQuery.data.total_missing_cells.toLocaleString()}
                  </dd>
                </div>
                <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                  <dt className="text-[var(--color-text-muted)]">Potential PII Columns</dt>
                  <dd className="mt-1 font-mono text-base font-semibold text-[var(--color-text-primary)]">
                    {profileQuery.data.potential_pii_column_count}
                  </dd>
                </div>
              </dl>
              <div className="flex items-start gap-2 rounded-lg border border-[var(--color-status-warning)]/35 bg-[var(--color-status-warning)]/10 px-3 py-2 text-xs text-[var(--color-status-warning-text)]">
                <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                <p>{profileQuery.data.sensitivity_disclaimer}</p>
              </div>
            </CardContent>
          </Card>

          <div className="space-y-3">
            {profileQuery.data.columns.map((col) => (
              <ColumnDistributionCard key={col.name} col={col} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
