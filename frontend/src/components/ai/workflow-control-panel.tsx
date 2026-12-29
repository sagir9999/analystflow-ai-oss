"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Square,
  Workflow,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { aiApi, resolveIdempotencyKeyForPayload } from "@/lib/api/ai-client";
import { ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { JobCancelResponse, WorkflowJobItemResponse } from "@/types/ai";
import type { WorkflowRecord } from "@/types/preprocessing";

export interface WorkflowControlPanelProps {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly projectId: string;
  readonly workflow: WorkflowRecord | null;
  readonly selectedDatasetVersionId: string | null;
  readonly activePlanVersionId: string | null;
  readonly onWorkflowMutated?: () => void;
}

const ACTIVE_POLL_STATUSES = new Set(["queued", "running", "cancelling"]);

function workflowStatusTone(status: string): StatusTone {
  switch (status) {
    case "completed":
    case "published":
    case "succeeded":
      return "success";
    case "failed":
    case "rejected":
    case "validation_failed":
    case "cancelled":
      return "critical";
    case "cancelling":
    case "awaiting_approval":
    case "awaiting_clarification":
    case "paused":
    case "revision_required":
    case "interrupted":
      return "warning";
    case "running":
    case "queued":
      return "info";
    default:
      return "neutral";
  }
}

function formatError(err: unknown): { code: string | null; message: string } {
  if (err instanceof ApiClientError) return { code: err.code, message: err.detail };
  return { code: null, message: "Workflow control request failed." };
}

export function WorkflowControlPanel({
  userId,
  workspaceId,
  projectId,
  workflow,
  selectedDatasetVersionId,
  activePlanVersionId,
  onWorkflowMutated,
}: WorkflowControlPanelProps) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [actionError, setActionError] = useState<{ code: string | null; message: string } | null>(
    null,
  );
  const [pendingConfirm, setPendingConfirm] = useState<
    | { kind: "cancel-workflow" }
    | { kind: "retry-workflow" }
    | { kind: "cancel-job"; job: WorkflowJobItemResponse }
    | null
  >(null);
  const [lastJobCancel, setLastJobCancel] = useState<JobCancelResponse | null>(null);
  const idemRef = useRef<{ fingerprint: string; key: string } | null>(null);

  const workflowId = workflow?.id ?? null;

  const progressQuery = useQuery({
    queryKey: workflowId
      ? queryKeys.workflows.progress(userId, workspaceId, workflowId)
      : ["workflows", "progress", "none"],
    queryFn: ({ signal }) => aiApi.getWorkflowProgress(workflowId!, signal),
    enabled: Boolean(userId && workspaceId && workflowId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status && ACTIVE_POLL_STATUSES.has(status) ? 3000 : false;
    },
  });

  const liveStatus = progressQuery.data?.status ?? workflow?.status ?? "draft";
  const isActivelyPolling = ACTIVE_POLL_STATUSES.has(liveStatus);
  const prevLiveStatusRef = useRef<string>(liveStatus);

  useEffect(() => {
    const prev = prevLiveStatusRef.current;
    prevLiveStatusRef.current = liveStatus;
    if (workflowId && ACTIVE_POLL_STATUSES.has(prev) && !ACTIVE_POLL_STATUSES.has(liveStatus)) {
      void Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalPlans.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.planVersions.all,
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 50),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.workflows.detail(userId, workspaceId, workflowId),
        }),
      ]);
      onWorkflowMutated?.();
    }
  }, [liveStatus, workflowId, projectId, userId, workspaceId, queryClient, onWorkflowMutated]);

  const stepsQuery = useQuery({
    queryKey: workflowId
      ? queryKeys.workflows.steps(userId, workspaceId, workflowId)
      : ["workflows", "steps", "none"],
    queryFn: ({ signal }) => aiApi.listWorkflowSteps(workflowId!, 50, signal),
    enabled: Boolean(userId && workspaceId && workflowId),
    refetchInterval: isActivelyPolling ? 3000 : false,
  });

  const eventsQuery = useQuery({
    queryKey: workflowId
      ? queryKeys.workflows.events(userId, workspaceId, workflowId)
      : ["workflows", "events", "none"],
    queryFn: ({ signal }) => aiApi.listWorkflowEvents(workflowId!, 50, signal),
    enabled: Boolean(userId && workspaceId && workflowId),
    refetchInterval: isActivelyPolling ? 3000 : false,
  });

  const jobsQuery = useQuery({
    queryKey: workflowId
      ? queryKeys.workflows.jobs(userId, workspaceId, workflowId)
      : ["workflows", "jobs", "none"],
    queryFn: ({ signal }) => aiApi.listWorkflowJobs(workflowId!, 50, signal),
    enabled: Boolean(userId && workspaceId && workflowId),
    refetchInterval: isActivelyPolling ? 3000 : false,
  });

  const refreshAll = async () => {
    if (!workflowId) return;
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 50),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.detail(userId, workspaceId, workflowId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.progress(userId, workspaceId, workflowId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.steps(userId, workspaceId, workflowId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.events(userId, workspaceId, workflowId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.jobs(userId, workspaceId, workflowId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.analyticalPlans.all,
      }),
    ]);
    onWorkflowMutated?.();
  };

  const controlMutation = useMutation({
    mutationFn: async (
      action:
        | { kind: "start" }
        | { kind: "pause" }
        | { kind: "resume" }
        | { kind: "cancel" }
        | { kind: "retry" },
    ) => {
      if (!workflow) throw new Error("No workflow selected.");
      const expected = workflow.row_version;
      const fp = JSON.stringify({
        workflowId: workflow.id,
        action: action.kind,
        expected,
        reason: reason.trim(),
        datasetVersionId: selectedDatasetVersionId,
        planVersionId: activePlanVersionId,
      });
      idemRef.current = resolveIdempotencyKeyForPayload(idemRef.current, fp);
      const key = idemRef.current.key;

      switch (action.kind) {
        case "start":
          return aiApi.startWorkflow(
            workflow.id,
            {
              expected_row_version: expected,
              dataset_version_id: selectedDatasetVersionId,
              plan_version_id: activePlanVersionId,
            },
            key,
          );
        case "pause":
          return aiApi.pauseWorkflow(
            workflow.id,
            { expected_row_version: expected, reason: reason.trim() || "Paused by analyst" },
            key,
          );
        case "resume":
          return aiApi.resumeWorkflow(workflow.id, { expected_row_version: expected }, key);
        case "cancel":
          return aiApi.cancelWorkflow(
            workflow.id,
            { expected_row_version: expected, reason: reason.trim() || "Cancelled by analyst" },
            key,
          );
        case "retry":
          return aiApi.retryWorkflow(workflow.id, { expected_row_version: expected }, key);
      }
    },
    onSuccess: async () => {
      idemRef.current = null;
      setActionError(null);
      setReason("");
      await refreshAll();
    },
    onError: (err) => {
      setActionError(formatError(err));
    },
  });

  const cancelJobMutation = useMutation({
    mutationFn: async (job: WorkflowJobItemResponse) => {
      const fp = JSON.stringify({
        jobId: job.id,
        expected: job.row_version,
        reason: reason.trim(),
      });
      idemRef.current = resolveIdempotencyKeyForPayload(idemRef.current, fp);
      return aiApi.cancelJob(
        job.id,
        {
          expected_row_version: job.row_version,
          reason: reason.trim() || "Cancelled from AI Analyst workspace",
        },
        idemRef.current.key,
      );
    },
    onSuccess: async (res) => {
      idemRef.current = null;
      setActionError(null);
      setLastJobCancel(res);
      await refreshAll();
    },
    onError: (err) => {
      setActionError(formatError(err));
    },
  });

  if (!workflow) {
    return (
      <Card>
        <CardHeader>
          <h2 className="flex items-center gap-2 text-base font-semibold text-[var(--color-text-primary)]">
            <Workflow aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-primary)]" />
            <span>Workflow Execution &amp; Orchestration</span>
          </h2>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Select or create a workflow above to inspect LangGraph steps, events, linked jobs, and
            lifecycle controls.
          </p>
        </CardContent>
      </Card>
    );
  }

  const progress = progressQuery.data;
  const steps = stepsQuery.data?.items ?? [];
  const events = eventsQuery.data?.items ?? [];
  const jobs = jobsQuery.data?.items ?? [];

  const canStart = liveStatus === "draft";
  const canPause = ["queued", "running", "awaiting_approval", "awaiting_clarification"].includes(
    liveStatus,
  );
  const canResume = ["paused", "awaiting_approval", "awaiting_clarification"].includes(liveStatus);
  const canRetry = ["failed", "paused", "validation_failed"].includes(liveStatus);
  const canCancel = ![
    "cancelled",
    "completed",
    "published",
    "rejected",
  ].includes(liveStatus);

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-[var(--color-text-primary)]">
            <Workflow aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-primary)]" />
            <span>Workflow Execution &amp; Orchestration</span>
          </h2>
          <p className="font-mono text-[11px] text-[var(--color-text-muted)]">
            workflow {workflow.id.slice(0, 8)} • row_version v{workflow.row_version} • stage{" "}
            {progress?.stage ?? workflow.stage}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusLabel tone={workflowStatusTone(liveStatus)} label={liveStatus} />
          <Button type="button" variant="ghost" size="sm" onClick={() => void refreshAll()}>
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4 text-xs">
        {liveStatus === "cancelling" ? (
          <div
            role="status"
            className="flex items-start gap-2 rounded-lg border border-[var(--color-status-warning)]/45 bg-[var(--color-status-warning)]/12 p-3 text-[var(--color-status-warning-text)]"
          >
            <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <p>
              Cancellation requested. Running work has <strong>not</strong> been confirmed
              terminated yet; polling continues until the backend confirms final status.
            </p>
          </div>
        ) : null}

        {lastJobCancel ? (
          <div
            role="status"
            className={`rounded-lg border p-3 ${
              lastJobCancel.termination_confirmed
                ? "border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/10 text-[var(--color-status-success-text)]"
                : "border-[var(--color-status-warning)]/45 bg-[var(--color-status-warning)]/12 text-[var(--color-status-warning-text)]"
            }`}
          >
            <p className="font-semibold">
              Job {lastJobCancel.job_id.slice(0, 8)} — {lastJobCancel.status} (termination confirmed:{" "}
              {String(lastJobCancel.termination_confirmed)})
            </p>
            <p className="mt-0.5">{lastJobCancel.detail}</p>
          </div>
        ) : null}

        {progressQuery.isPending ? (
          <LoadingState label="Loading workflow progress" detail="Fetching authoritative counts." />
        ) : progressQuery.isError ? (
          <ErrorState
            title="Unable to load workflow progress"
            message={formatError(progressQuery.error).message}
            onRetry={() => void progressQuery.refetch()}
          />
        ) : progress ? (
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
              <p className="text-[11px] text-[var(--color-text-muted)]">Steps (ok / total)</p>
              <p className="mt-0.5 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {progress.succeeded_steps} / {progress.total_steps}
              </p>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
              <p className="text-[11px] text-[var(--color-text-muted)]">Active Steps</p>
              <p className="mt-0.5 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {progress.running_steps} run • {progress.interrupted_steps} pause
              </p>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
              <p className="text-[11px] text-[var(--color-text-muted)]">Jobs (run / queued)</p>
              <p className="mt-0.5 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {progress.running_jobs} / {progress.queued_jobs}
              </p>
            </div>
            <div className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
              <p className="text-[11px] text-[var(--color-text-muted)]">Retries</p>
              <p className="mt-0.5 font-mono text-sm font-semibold text-[var(--color-text-primary)]">
                {progress.retry_count} / {progress.max_retries}
              </p>
            </div>
          </div>
        ) : null}

        <div className="space-y-2 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
          <label
            htmlFor="workflow-control-reason"
            className="block text-[11px] font-medium text-[var(--color-text-secondary)]"
          >
            Optional reason for pause / cancel
          </label>
          <input
            id="workflow-control-reason"
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Audit reason recorded on state transition"
            className="w-full rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-2.5 py-1.5 text-xs text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)]"
          />
          <div className="flex flex-wrap gap-2 pt-1">
            <Button
              type="button"
              variant="primary"
              size="sm"
              disabled={!canStart || controlMutation.isPending}
              onClick={() => controlMutation.mutate({ kind: "start" })}
            >
              <Play aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Start Workflow</span>
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!canPause || controlMutation.isPending}
              onClick={() => controlMutation.mutate({ kind: "pause" })}
            >
              <Pause aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Pause</span>
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!canResume || controlMutation.isPending}
              onClick={() => controlMutation.mutate({ kind: "resume" })}
            >
              <Play aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Resume</span>
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={!canRetry || controlMutation.isPending}
              onClick={() => setPendingConfirm({ kind: "retry-workflow" })}
            >
              <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Retry</span>
            </Button>
            <Button
              type="button"
              variant="danger"
              size="sm"
              disabled={!canCancel || controlMutation.isPending}
              onClick={() => setPendingConfirm({ kind: "cancel-workflow" })}
            >
              <Square aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Cancel Workflow</span>
            </Button>
          </div>
          <p className="text-[11px] text-[var(--color-text-muted)]">
            Resume never bypasses backend Gate G1–G4 checks; gated workflows remain paused until
            explicit human approval is recorded in the Review Center.
          </p>
        </div>

        {actionError ? (
          <div
            role="alert"
            className="space-y-2 rounded-md border border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 p-3 text-[var(--color-status-critical-text)]"
          >
            <p className="font-semibold">{actionError.code ?? "WORKFLOW_CONTROL_FAILED"}</p>
            <p>{actionError.message}</p>
            {actionError.code === "STALE_VERSION_CONFLICT" ||
            actionError.code === "CONFLICT" ? (
              <Button type="button" variant="secondary" size="sm" onClick={() => void refreshAll()}>
                Reload Latest Workflow
              </Button>
            ) : null}
          </div>
        ) : null}

        <div className="space-y-2">
          <h3 className="font-semibold text-[var(--color-text-primary)]">Ordered Steps</h3>
          {steps.length === 0 ? (
            <p className="text-[var(--color-text-muted)]">No workflow steps recorded yet.</p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
              <table className="w-full min-w-[480px] border-collapse text-left">
                <thead className="bg-[var(--color-bg-inset)] text-[11px] text-[var(--color-text-muted)] uppercase">
                  <tr>
                    <th className="px-3 py-2">#</th>
                    <th className="px-3 py-2">Step</th>
                    <th className="px-3 py-2">Node</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Attempts</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--color-border-subtle)]">
                  {steps.map((s) => (
                    <tr key={s.id} className="bg-[var(--color-bg-surface)]">
                      <td className="px-3 py-2 font-mono">{s.sequence_number}</td>
                      <td className="px-3 py-2 font-mono">{s.step_key}</td>
                      <td className="px-3 py-2 font-mono">{s.node_name}</td>
                      <td className="px-3 py-2">
                        <StatusLabel tone={workflowStatusTone(s.status)} label={s.status} />
                      </td>
                      <td className="px-3 py-2 font-mono">{s.attempt_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="space-y-2">
          <h3 className="font-semibold text-[var(--color-text-primary)]">Linked Durable Jobs</h3>
          {jobs.length === 0 ? (
            <p className="text-[var(--color-text-muted)]">No durable jobs linked yet.</p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
              <table className="w-full min-w-[520px] border-collapse text-left">
                <thead className="bg-[var(--color-bg-inset)] text-[11px] text-[var(--color-text-muted)] uppercase">
                  <tr>
                    <th className="px-3 py-2">Job Type</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Attempts</th>
                    <th className="px-3 py-2">Fence</th>
                    <th className="px-3 py-2">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--color-border-subtle)]">
                  {jobs.map((job) => {
                    const cancellable = job.status === "queued" || job.status === "running";
                    return (
                      <tr key={job.id} className="bg-[var(--color-bg-surface)]">
                        <td className="px-3 py-2 font-mono">{job.job_type}</td>
                        <td className="px-3 py-2">
                          <StatusLabel tone={workflowStatusTone(job.status)} label={job.status} />
                        </td>
                        <td className="px-3 py-2 font-mono">
                          {job.attempt_count}/{job.max_attempts}
                        </td>
                        <td className="px-3 py-2 font-mono">#{job.fencing_token}</td>
                        <td className="px-3 py-2">
                          {cancellable ? (
                            <Button
                              type="button"
                              variant="danger"
                              size="sm"
                              onClick={() => setPendingConfirm({ kind: "cancel-job", job })}
                            >
                              Cancel Job
                            </Button>
                          ) : (
                            <span className="text-[var(--color-text-muted)]">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="space-y-2">
          <h3 className="font-semibold text-[var(--color-text-primary)]">Chronological Events</h3>
          {events.length === 0 ? (
            <p className="text-[var(--color-text-muted)]">No workflow events recorded yet.</p>
          ) : (
            <ul className="max-h-48 space-y-1.5 overflow-y-auto rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
              {events.map((ev) => (
                <li
                  key={ev.id}
                  className="flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--color-border-subtle)] pb-1.5 last:border-b-0 last:pb-0"
                >
                  <div>
                    <span className="font-mono font-semibold text-[var(--color-text-primary)]">
                      {ev.event_type}
                    </span>
                    <span className="ml-2 text-[var(--color-text-secondary)]">{ev.summary}</span>
                  </div>
                  <span className="font-mono text-[10px] text-[var(--color-text-muted)]">
                    {ev.created_at}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>

      <ConfirmDialog
        open={pendingConfirm?.kind === "cancel-workflow"}
        title="Cancel Workflow?"
        description="Cancellation blocks new scheduling while preserving completed artifacts and audit records. Running work is not marked terminated until the backend confirms it."
        confirmLabel="Confirm Cancel Workflow"
        onClose={() => setPendingConfirm(null)}
        onConfirm={() => {
          setPendingConfirm(null);
          controlMutation.mutate({ kind: "cancel" });
        }}
      />

      <ConfirmDialog
        open={pendingConfirm?.kind === "retry-workflow"}
        title="Retry Workflow?"
        description="Retries are strictly bounded by max_retries and idempotent checkpoints. Previous failed artifacts and audit records remain preserved."
        confirmLabel="Confirm Retry"
        onClose={() => setPendingConfirm(null)}
        onConfirm={() => {
          setPendingConfirm(null);
          controlMutation.mutate({ kind: "retry" });
        }}
      />

      <ConfirmDialog
        open={pendingConfirm?.kind === "cancel-job"}
        title="Cancel Durable Job?"
        description="Advances the job fencing token to block stale worker publication. If the job is currently running, termination remains unconfirmed until backend acknowledgment."
        confirmLabel="Confirm Cancel Job"
        onClose={() => setPendingConfirm(null)}
        onConfirm={() => {
          if (pendingConfirm?.kind === "cancel-job") {
            const targetJob = pendingConfirm.job;
            setPendingConfirm(null);
            cancelJobMutation.mutate(targetJob);
          }
        }}
      />
    </Card>
  );
}
