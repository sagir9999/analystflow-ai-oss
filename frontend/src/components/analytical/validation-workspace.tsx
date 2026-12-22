"use client";

import { useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState, UnavailableState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { analyticalApi } from "@/lib/api/analytical-client";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { ValidationReportRead } from "@/types/analytical";

function ValidationReportCard({
  userId,
  workspaceId,
  report,
}: {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly report: ValidationReportRead;
}) {
  const [expanded, setExpanded] = useState(true);
  const checksQuery = useQuery({
    queryKey: queryKeys.validationReports.checks(userId, workspaceId, report.id),
    queryFn: ({ signal }) => analyticalApi.listValidationChecks(report.id, signal),
    enabled: expanded && Boolean(userId && workspaceId),
  });
  const govStatus = String(report.summary.governance_status ?? (report.has_critical_failure ? "blocked" : "pending_gate"));

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ShieldCheck aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-primary)]" />
          <div>
            <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
              Validation Report <code className="font-mono">{report.id.slice(0, 8)}</code>
            </h3>
            <p className="text-xs text-[var(--color-text-muted)]">
              Result <code className="font-mono">{report.analytical_result_id.slice(0, 8)}</code> ·{" "}
              {String(report.summary.total_checks ?? 0)} checks ·{" "}
              {String(report.summary.warning_checks ?? 0)} warnings
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <StatusLabel
            tone={report.has_critical_failure ? "critical" : "warning"}
            label={govStatus}
          />
          <Button variant="ghost" size="sm" type="button" onClick={() => setExpanded((p) => !p)}>
            {expanded ? "Hide Checks" : "Show Checks"}
          </Button>
        </div>
      </CardHeader>
      {expanded ? (
        <CardContent>
          {checksQuery.isPending ? (
            <p className="text-xs text-[var(--color-text-muted)]">Loading checks…</p>
          ) : checksQuery.isError ? (
            <p className="text-xs text-[var(--color-status-critical-text)]">
              Unable to load validation checks.
            </p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
              <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
                <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
                  <tr>
                    <th scope="col" className="px-3 py-2 font-medium">Check</th>
                    <th scope="col" className="px-3 py-2 font-medium">Level</th>
                    <th scope="col" className="px-3 py-2 font-medium">Severity</th>
                    <th scope="col" className="px-3 py-2 font-medium">Passed</th>
                    <th scope="col" className="px-3 py-2 font-medium">Message</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--color-border-subtle)]">
                  {(checksQuery.data?.items ?? []).map((chk) => (
                    <tr key={chk.id}>
                      <td className="px-3 py-1.5 font-mono">{chk.check_code}</td>
                      <td className="px-3 py-1.5">{chk.level}</td>
                      <td className="px-3 py-1.5">{chk.severity}</td>
                      <td className="px-3 py-1.5">{chk.passed ? "Yes" : "No"}</td>
                      <td className="px-3 py-1.5 text-[var(--color-text-secondary)]">{chk.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      ) : null}
    </Card>
  );
}

export function ValidationWorkspace({
  projectId,
  userId,
  workspaceId,
}: {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}) {
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const enabled = Boolean(userId && workspaceId);

  const workflowsQuery = useQuery({
    queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 20),
    queryFn: ({ signal }) => analystFlowApi.listProjectWorkflows(projectId, { limit: 20, signal }),
    enabled,
  });

  const activeWorkflowId = selectedWorkflowId ?? workflowsQuery.data?.items[0]?.id ?? null;

  const reportsQuery = useQuery({
    queryKey: queryKeys.workflows.validationReports(userId, workspaceId, activeWorkflowId ?? ""),
    queryFn: ({ signal }) =>
      analyticalApi.listWorkflowValidationReports(activeWorkflowId!, signal),
    enabled: enabled && Boolean(activeWorkflowId),
  });

  if (!enabled) {
    return (
      <UnavailableState
        badgeLabel="Unavailable"
        title="Active workspace identity required"
        description="Sign in with a valid development workspace to inspect validation reports."
      />
    );
  }

  if (workflowsQuery.isPending) {
    return <LoadingState label="Loading project workflows" detail="Retrieving validation scope." />;
  }

  if (workflowsQuery.isError) {
    return (
      <ErrorState
        title="Unable to load workflows"
        message={
          workflowsQuery.error instanceof ApiClientError
            ? workflowsQuery.error.detail
            : "Failed to load workflows."
        }
        onRetry={() => void workflowsQuery.refetch()}
      />
    );
  }

  const workflows = workflowsQuery.data?.items ?? [];
  if (workflows.length === 0) {
    return (
      <EmptyState
        badgeLabel="No Workflows"
        title="No analytical validation reports yet"
        description="Create and run a Gate G1-approved analytical plan in the Analysis tab to generate validation reports."
      />
    );
  }

  const reports = reportsQuery.data?.items ?? [];

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="val-wf-select" className="font-medium text-[var(--color-text-secondary)]">
              Workflow:
            </label>
            <select
              id="val-wf-select"
              value={activeWorkflowId ?? ""}
              onChange={(e) => setSelectedWorkflowId(e.target.value)}
              className="rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 font-mono text-xs text-[var(--color-text-primary)]"
            >
              {workflows.map((wf) => (
                <option key={wf.id} value={wf.id}>
                  {wf.id.slice(0, 8)} ({wf.status})
                </option>
              ))}
            </select>
          </div>
          <p className="text-[var(--color-text-muted)]">
            Gate G3 insights, Gate G4 reports, and Analysis Passports remain pending (later phases).
          </p>
        </CardContent>
      </Card>

      {reportsQuery.isPending ? (
        <LoadingState label="Loading validation reports" detail="Fetching checks and warnings." />
      ) : reportsQuery.isError ? (
        <ErrorState
          title="Unable to load validation reports"
          message={
            reportsQuery.error instanceof ApiClientError
              ? reportsQuery.error.detail
              : "Failed to retrieve validation reports."
          }
          onRetry={() => void reportsQuery.refetch()}
        />
      ) : reports.length === 0 ? (
        <EmptyState
          badgeLabel="Empty"
          title="No validation reports recorded for this workflow"
          description="Execute an approved Gate G1 analytical plan to inspect backend validation checks."
        />
      ) : (
        <div className="space-y-3">
          {reports.map((report) => (
            <ValidationReportCard
              key={report.id}
              userId={userId}
              workspaceId={workspaceId}
              report={report}
            />
          ))}
        </div>
      )}
    </div>
  );
}
