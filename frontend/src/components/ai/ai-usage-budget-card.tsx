"use client";

import { useQuery } from "@tanstack/react-query";
import { DollarSign, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { aiApi } from "@/lib/api/ai-client";
import { ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";

export interface AiUsageBudgetCardProps {
  readonly workspaceId: string | null;
  readonly projectId: string;
  readonly userId: string | null;
  readonly selectedWorkflowId: string | null;
}

const PERIOD_KEY_RE = /^\d{4}-\d{2}$/;

function formatError(err: unknown): string {
  return err instanceof ApiClientError ? err.detail : "Unable to load usage or budget data.";
}

export function AiUsageBudgetCard({
  workspaceId,
  projectId,
  userId,
  selectedWorkflowId,
}: AiUsageBudgetCardProps) {
  const [periodInput, setPeriodInput] = useState("");
  const validPeriodKey =
    periodInput.trim() === "" || PERIOD_KEY_RE.test(periodInput.trim())
      ? periodInput.trim() || null
      : null;

  const budgetsQuery = useQuery({
    queryKey: queryKeys.budgets.list(userId, workspaceId, 50),
    queryFn: ({ signal }) => aiApi.listWorkspaceBudgets(workspaceId!, 50, signal),
    enabled: Boolean(userId && workspaceId),
  });

  const workspaceUsageQuery = useQuery({
    queryKey: queryKeys.usage.workspace(userId, workspaceId, validPeriodKey),
    queryFn: ({ signal }) => aiApi.getWorkspaceUsage(workspaceId!, validPeriodKey, signal),
    enabled: Boolean(userId && workspaceId),
  });

  const projectUsageQuery = useQuery({
    queryKey: queryKeys.usage.project(userId, workspaceId, projectId),
    queryFn: ({ signal }) => aiApi.getProjectUsage(projectId, signal),
    enabled: Boolean(userId && workspaceId && projectId),
  });

  const workflowUsageQuery = useQuery({
    queryKey: selectedWorkflowId
      ? queryKeys.usage.workflow(userId, workspaceId, selectedWorkflowId)
      : ["usage", "workflow", "none"],
    queryFn: ({ signal }) => aiApi.getWorkflowUsage(selectedWorkflowId!, signal),
    enabled: Boolean(userId && workspaceId && selectedWorkflowId),
  });

  const handleRefresh = () => {
    void budgetsQuery.refetch();
    void workspaceUsageQuery.refetch();
    void projectUsageQuery.refetch();
    if (selectedWorkflowId) void workflowUsageQuery.refetch();
  };

  const budgets = budgetsQuery.data?.items ?? [];

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-[var(--color-text-primary)]">
            <DollarSign
              aria-hidden="true"
              className="h-4 w-4 text-[var(--color-accent-primary)]"
            />
            <span>AI Usage &amp; Budgets (Read-Only)</span>
          </h2>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Exact micro-USD ledger values from the backend. No estimates or fabricated totals.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusLabel tone="ai" label="Mock Only ($0 Live Spend)" />
          <Button type="button" variant="ghost" size="sm" onClick={handleRefresh}>
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4 text-xs">
        {budgetsQuery.isPending ? (
          <LoadingState label="Loading budgets" detail="Fetching authoritative budget ledger." />
        ) : budgetsQuery.isError ? (
          <ErrorState
            title="Unable to load budgets"
            message={formatError(budgetsQuery.error)}
            onRetry={() => void budgetsQuery.refetch()}
          />
        ) : budgets.length === 0 ? (
          <p className="rounded-md border border-dashed border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3 text-[var(--color-text-muted)]">
            No workspace or project budget records initialized yet. Budgets are created lazily on
            governed AI invocation.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
            <table className="w-full min-w-[520px] border-collapse text-left">
              <thead className="bg-[var(--color-bg-inset)] text-[11px] text-[var(--color-text-muted)] uppercase">
                <tr>
                  <th className="px-3 py-2 font-medium">Scope</th>
                  <th className="px-3 py-2 font-medium">Period</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Spent USD</th>
                  <th className="px-3 py-2 font-medium">Reserved USD</th>
                  <th className="px-3 py-2 font-medium">Remaining USD</th>
                  <th className="px-3 py-2 font-medium">Limit USD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--color-border-subtle)]">
                {budgets.map((b) => (
                  <tr key={b.id} className="bg-[var(--color-bg-surface)]">
                    <td className="px-3 py-2 font-mono">{b.scope_type}</td>
                    <td className="px-3 py-2 font-mono">{b.period_key}</td>
                    <td className="px-3 py-2">
                      <StatusLabel
                        tone={
                          b.status === "active"
                            ? "success"
                            : b.status === "exhausted"
                              ? "critical"
                              : "warning"
                        }
                        label={b.status}
                      />
                    </td>
                    <td className="px-3 py-2 font-mono">${b.spent_usd}</td>
                    <td className="px-3 py-2 font-mono">${b.reserved_usd}</td>
                    <td className="px-3 py-2 font-mono">${b.remaining_usd}</td>
                    <td className="px-3 py-2 font-mono">${b.limit_usd}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <label
            htmlFor="usage-period-filter"
            className="text-[var(--color-text-secondary)]"
          >
            Workspace period (YYYY-MM)
          </label>
          <input
            id="usage-period-filter"
            type="text"
            value={periodInput}
            onChange={(e) => setPeriodInput(e.target.value)}
            placeholder="All periods"
            className="w-32 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2 py-1 font-mono text-xs text-[var(--color-text-primary)]"
          />
          {periodInput.trim() !== "" && !PERIOD_KEY_RE.test(periodInput.trim()) ? (
            <span className="text-[var(--color-status-warning-text)]">
              Use YYYY-MM format (e.g., 2026-12).
            </span>
          ) : null}
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {[
            { label: "Workspace Usage", query: workspaceUsageQuery },
            { label: "Project Usage", query: projectUsageQuery },
            ...(selectedWorkflowId ? [{ label: "Workflow Usage", query: workflowUsageQuery }] : []),
          ].map(({ label, query }) => (
            <div
              key={label}
              className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3"
            >
              <h3 className="font-semibold text-[var(--color-text-primary)]">{label}</h3>
              {query.isPending ? (
                <p className="mt-1 text-[var(--color-text-muted)]">Loading...</p>
              ) : query.isError ? (
                <p className="mt-1 text-[var(--color-status-critical-text)]">
                  {formatError(query.error)}
                </p>
              ) : query.data ? (
                <dl className="mt-2 space-y-1 text-[11px]">
                  <div className="flex justify-between gap-2">
                    <dt className="text-[var(--color-text-muted)]">Calls (ok / denied)</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      {query.data.total_calls} ({query.data.allowed_calls} /{" "}
                      {query.data.denied_calls})
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[var(--color-text-muted)]">Tokens (in / out)</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      {query.data.total_input_tokens} / {query.data.total_output_tokens}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[var(--color-text-muted)]">Spent USD</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      ${query.data.spent_usd}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[var(--color-text-muted)]">Reserved USD</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      ${query.data.reserved_usd}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[var(--color-text-muted)]">Overrun USD</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      ${query.data.overrun_usd}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[var(--color-text-muted)]">Unreleased slots</dt>
                    <dd
                      className={`font-mono ${
                        query.data.unreleased_slots > 0
                          ? "font-semibold text-[var(--color-status-warning-text)]"
                          : "text-[var(--color-text-primary)]"
                      }`}
                    >
                      {query.data.unreleased_slots}
                    </dd>
                  </div>
                </dl>
              ) : null}
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
