"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Edit3, History, Play, Plus, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { AnalyticalResultCard } from "@/components/analytical/analytical-results-view";
import {
  SchemaParameterEditor,
  type DatasetColumnMeta,
} from "@/components/analytical/schema-param-editor";
import { ToolPicker } from "@/components/analytical/tool-picker";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState, UnavailableState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import {
  validateParametersAgainstSchema,
  type JsonSchemaObject,
} from "@/lib/analytical/tool-catalog";
import { analyticalApi } from "@/lib/api/analytical-client";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { AnalyticalToolRead, PlanStepInput, PlanVersionStatus } from "@/types/analytical";

function planVersionTone(status: PlanVersionStatus) {
  if (status === "completed" || status === "approved") return "success";
  if (status === "rejected" || status === "invalidated" || status === "failed") return "critical";
  if (status === "superseded") return "neutral";
  return "warning";
}

function isNonExecutableRevision(status: PlanVersionStatus): boolean {
  return status === "superseded" || status === "invalidated" || status === "rejected";
}

function JobAttemptsDrawer({
  userId,
  workspaceId,
  jobId,
}: {
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly jobId: string;
}) {
  const [open, setOpen] = useState(false);
  const attemptsQuery = useQuery({
    queryKey: queryKeys.jobs.attempts(userId, workspaceId, jobId),
    queryFn: ({ signal }) => analystFlowApi.listJobAttempts(jobId, signal),
    enabled: Boolean(open && userId && workspaceId && jobId),
  });

  return (
    <div className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[11px]">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 font-mono text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)]"
      >
        <span className="inline-flex items-center gap-1.5">
          {open ? (
            <ChevronDown aria-hidden="true" className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
          )}
          Job {jobId.slice(0, 8)}… Attempt History
        </span>
        <span className="text-[10px] underline">{open ? "Hide Attempts" : "View Attempts"}</span>
      </button>
      {open ? (
        <div className="mt-2 overflow-x-auto">
          {attemptsQuery.isPending ? (
            <p className="text-[var(--color-text-muted)]">Loading attempt ledger…</p>
          ) : attemptsQuery.isError ? (
            <p className="text-[var(--color-status-critical-text)]">
              Unable to load attempt history for this job.
            </p>
          ) : (attemptsQuery.data?.items ?? []).length === 0 ? (
            <p className="text-[var(--color-text-muted)]">No execution attempts recorded yet.</p>
          ) : (
            <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left font-mono text-[11px]">
              <thead className="text-[var(--color-text-muted)]">
                <tr>
                  <th scope="col" className="px-2 py-1">Attempt</th>
                  <th scope="col" className="px-2 py-1">Status</th>
                  <th scope="col" className="px-2 py-1">Fence</th>
                  <th scope="col" className="px-2 py-1">Started</th>
                  <th scope="col" className="px-2 py-1">Completed</th>
                  <th scope="col" className="px-2 py-1">Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--color-border-subtle)]">
                {(attemptsQuery.data?.items ?? []).map((att) => (
                  <tr key={att.id}>
                    <td className="px-2 py-1">#{att.attempt_number}</td>
                    <td className="px-2 py-1">{att.status}</td>
                    <td className="px-2 py-1">#{att.fencing_token}</td>
                    <td className="px-2 py-1">{att.started_at.slice(0, 19).replace("T", " ")}</td>
                    <td className="px-2 py-1">
                      {att.completed_at ? att.completed_at.slice(0, 19).replace("T", " ") : "—"}
                    </td>
                    <td className="px-2 py-1 text-[var(--color-status-critical-text)]">
                      {att.error_code ? `${att.error_code}: ${att.error_detail ?? ""}` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ) : null}
    </div>
  );
}

interface DraftStep {
  readonly localId: string;
  readonly stepKey: string;
  readonly toolId: string;
  readonly paramsJson: string;
  readonly dependsOn: readonly string[];
  readonly rationale: string;
  readonly seedToken: string | null;
}

export function AnalyticalWorkspace({
  projectId,
  userId,
  workspaceId,
}: {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}) {
  const queryClient = useQueryClient();
  const enabled = Boolean(userId && workspaceId);

  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string | null>(null);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [objective, setObjective] = useState("");
  const [assumptionsText, setAssumptionsText] = useState("");
  const [expectedOutputsText, setExpectedOutputsText] = useState("");
  const [draftSteps, setDraftSteps] = useState<DraftStep[]>([
    {
      localId: "step-1",
      stepKey: "step_1",
      toolId: "descriptive:summary",
      paramsJson: "{}",
      dependsOn: [],
      rationale: "",
      seedToken: "init-step-1",
    },
  ]);
  const [formError, setFormError] = useState<string | null>(null);
  const [staleConflict, setStaleConflict] = useState<string | null>(null);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [isSyncingPlan, setIsSyncingPlan] = useState(false);
  const [planSyncError, setPlanSyncError] = useState<string | null>(null);
  const [g1Rationale, setG1Rationale] = useState("");
  const [revisionRationale, setRevisionRationale] = useState("");
  const [revisingPlan, setRevisingPlan] = useState<{
    readonly planId: string;
    readonly title: string;
    readonly expectedRowVersion: number;
    readonly baseVersionNumber: number;
    readonly datasetVersionId: string;
  } | null>(null);
  const g1IdemRef = useRef<{ sig: string; key: string } | null>(null);
  const reviseIdemRef = useRef<{ sig: string; key: string } | null>(null);
  const scopeKey = `${userId ?? ""}:${workspaceId ?? ""}:${projectId}`;
  const latestScopeRef = useRef(scopeKey);
  const prevScopeRef = useRef(scopeKey);

  useEffect(() => {
    latestScopeRef.current = scopeKey;
    if (prevScopeRef.current !== scopeKey) {
      prevScopeRef.current = scopeKey;
      setSelectedWorkflowId(null);
      setSelectedDatasetId(null);
      setSelectedVersionId(null);
      setSelectedPlanId(null);
      setRevisingPlan(null);
      setRevisionRationale("");
      setG1Rationale("");
      setFormError(null);
      setStaleConflict(null);
      setActionMessage(null);
      setPlanSyncError(null);
      setIsSyncingPlan(false);
      g1IdemRef.current = null;
      reviseIdemRef.current = null;
    }
  }, [scopeKey]);

  const workflowsQuery = useQuery({
    queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 20),
    queryFn: ({ signal }) => analystFlowApi.listProjectWorkflows(projectId, { limit: 20, signal }),
    enabled,
  });

  const datasetsQuery = useQuery({
    queryKey: queryKeys.datasets.list(userId, workspaceId, projectId, null, 50),
    queryFn: ({ signal }) => analystFlowApi.listProjectDatasets(projectId, { limit: 50, signal }),
    enabled,
  });

  const activeWorkflowId = selectedWorkflowId ?? workflowsQuery.data?.items[0]?.id ?? null;
  const activeDatasetId = selectedDatasetId ?? datasetsQuery.data?.items[0]?.id ?? null;

  const versionsQuery = useQuery({
    queryKey: queryKeys.datasets.versions(userId, workspaceId, activeDatasetId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.listDatasetVersions(activeDatasetId!, signal),
    enabled: enabled && Boolean(activeDatasetId),
  });

  const parsedVersions = useMemo(
    () => (versionsQuery.data?.items ?? []).filter((v) => v.version_number >= 1),
    [versionsQuery.data],
  );
  const activeVersionId =
    selectedVersionId ?? parsedVersions[parsedVersions.length - 1]?.id ?? null;

  const datasetSchemaQuery = useQuery({
    queryKey: queryKeys.datasetVersions.schema(userId, workspaceId, activeVersionId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.getDatasetVersionSchema(activeVersionId!, signal),
    enabled: enabled && Boolean(activeVersionId),
  });

  const columnMetadata: readonly DatasetColumnMeta[] = useMemo(
    () =>
      (datasetSchemaQuery.data?.columns ?? []).map((c) => ({
        name: c.name,
        dtype: c.dtype,
        logicalType: c.logical_type,
      })),
    [datasetSchemaQuery.data],
  );
  const columnSuggestions = useMemo(
    () => columnMetadata.map((c) => c.name),
    [columnMetadata],
  );

  const toolsQuery = useQuery({
    queryKey: queryKeys.analyticalTools.list(userId, workspaceId),
    queryFn: ({ signal }) => analyticalApi.listTools(signal),
    enabled,
  });

  const plansQuery = useQuery({
    queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
    queryFn: ({ signal }) => analyticalApi.listProjectPlans(projectId, 50, signal),
    enabled,
  });

  const activePlanId = selectedPlanId ?? plansQuery.data?.items[0]?.id ?? null;
  const planDetailQuery = useQuery({
    queryKey: queryKeys.analyticalPlans.detail(userId, workspaceId, activePlanId ?? ""),
    queryFn: ({ signal }) => analyticalApi.getPlan(activePlanId!, signal),
    enabled: enabled && Boolean(activePlanId),
  });

  const planVersionsQuery = useQuery({
    queryKey: queryKeys.analyticalPlans.versions(userId, workspaceId, activePlanId ?? ""),
    queryFn: ({ signal }) => analyticalApi.listPlanVersions(activePlanId!, signal),
    enabled: enabled && Boolean(activePlanId),
  });

  const executionsQuery = useQuery({
    queryKey: queryKeys.workflows.executions(userId, workspaceId, activeWorkflowId ?? ""),
    queryFn: ({ signal }) => analyticalApi.listWorkflowExecutions(activeWorkflowId!, signal),
    enabled: enabled && Boolean(activeWorkflowId),
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((e) => e.status === "queued" || e.status === "running") ? 2000 : false;
    },
  });

  const hasActiveRun = (executionsQuery.data?.items ?? []).some(
    (e) => e.status === "queued" || e.status === "running",
  );

  const resultsQuery = useQuery({
    queryKey: queryKeys.workflows.results(userId, workspaceId, activeWorkflowId ?? ""),
    queryFn: ({ signal }) => analyticalApi.listWorkflowResults(activeWorkflowId!, signal),
    enabled: enabled && Boolean(activeWorkflowId),
    refetchInterval: hasActiveRun ? 2000 : false,
  });

  // Cancel active polling on unmount or scope change.
  useEffect(() => {
    return () => {
      void queryClient.cancelQueries({ queryKey: queryKeys.workflows.all });
    };
  }, [queryClient, userId, workspaceId]);

  // Refresh results and plan status once when executions reach a terminal state so
  // an earlier results GET that raced ahead of execution completion never stays empty.
  const lastSyncedTerminalExecSigRef = useRef<string | null>(null);
  const terminalExecSig = useMemo(() => {
    const items = executionsQuery.data?.items ?? [];
    return items
      .filter((e) => e.status === "succeeded" || e.status === "failed")
      .map((e) => `${e.id}:${e.status}`)
      .sort()
      .join(",");
  }, [executionsQuery.data]);

  useEffect(() => {
    if (!activeWorkflowId || !terminalExecSig) {
      return;
    }
    const sig = `${scopeKey}|${activeWorkflowId}|${terminalExecSig}`;
    if (lastSyncedTerminalExecSigRef.current === sig) {
      return;
    }
    lastSyncedTerminalExecSigRef.current = sig;
    void Promise.all([
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.results(userId, workspaceId, activeWorkflowId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 20),
      }),
      queryClient.invalidateQueries({ queryKey: queryKeys.analyticalPlans.all }),
    ]);
  }, [activeWorkflowId, projectId, queryClient, scopeKey, terminalExecSig, userId, workspaceId]);

  const uniqueJobIds = useMemo(
    () => Array.from(new Set((executionsQuery.data?.items ?? []).map((ex) => ex.job_id))),
    [executionsQuery.data],
  );

  const allTools: readonly AnalyticalToolRead[] = useMemo(
    () => toolsQuery.data?.items ?? [],
    [toolsQuery.data],
  );
  const manualTools: readonly AnalyticalToolRead[] = useMemo(
    () => allTools.filter((t) => t.available_for_manual_plans),
    [allTools],
  );
  const coreMvpCount = useMemo(
    () => manualTools.filter((t) => t.release_scope === "Core MVP").length,
    [manualTools],
  );
  const conditionalManualCount = useMemo(
    () => manualTools.filter((t) => t.release_scope !== "Core MVP").length,
    [manualTools],
  );
  const nonPlanDisabledCount = useMemo(
    () => allTools.filter((t) => !t.available_for_manual_plans).length,
    [allTools],
  );

  const createWorkflowMutation = useMutation({
    mutationFn: () =>
      analystFlowApi.createWorkflow(projectId, { stage: "planning_g1" }, crypto.randomUUID()),
    retry: false,
    onSuccess: async (wf) => {
      setSelectedWorkflowId(wf.id);
      setActionMessage(`Created workflow ${wf.id.slice(0, 8)} for Gate G1 planning.`);
      await queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all });
    },
  });

  const buildValidatedSteps = (): PlanStepInput[] =>
    draftSteps.map((s) => {
      let parsedParams: unknown;
      try {
        parsedParams = JSON.parse(s.paramsJson);
      } catch {
        throw new Error(`Step '${s.stepKey}' parameters must be valid JSON.`);
      }
      if (typeof parsedParams !== "object" || parsedParams === null || Array.isArray(parsedParams)) {
        throw new Error(`Step '${s.stepKey}' parameters must be a JSON object.`);
      }
      const cachedSchemaResp = queryClient.getQueryData<{
        tool_id: string;
        parameters_schema: JsonSchemaObject | null;
      }>(queryKeys.analyticalTools.schema(userId, workspaceId, s.toolId));
      if (cachedSchemaResp && cachedSchemaResp.tool_id === s.toolId && cachedSchemaResp.parameters_schema) {
        const check = validateParametersAgainstSchema(
          parsedParams as Record<string, unknown>,
          cachedSchemaResp.parameters_schema,
        );
        if (!check.valid) {
          const first = Object.entries(check.fieldErrors)[0];
          throw new Error(
            `Step '${s.stepKey}' parameter '${first?.[0] ?? "unknown"}': ${first?.[1] ?? "invalid"}`,
          );
        }
      }
      return {
        step_key: s.stepKey.trim(),
        tool_id: s.toolId,
        parameters: parsedParams as Record<string, unknown>,
        depends_on_step_keys: s.dependsOn,
        rationale: s.rationale.trim() || null,
      };
    });

  const syncAuthoritativePlanState = async (
    targetPlanId: string | null,
    submitScope: string,
  ): Promise<boolean> => {
    if (latestScopeRef.current !== submitScope) {
      return false;
    }
    setIsSyncingPlan(true);
    setPlanSyncError(null);
    try {
      const tasks: Promise<unknown>[] = [
        queryClient.invalidateQueries({
          queryKey: queryKeys.approvalRequests.all,
          refetchType: "active",
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.workflows.all,
          refetchType: "active",
        }),
        queryClient.fetchQuery({
          queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
          queryFn: ({ signal }) => analyticalApi.listProjectPlans(projectId, 50, signal),
          staleTime: 0,
        }),
      ];
      if (targetPlanId) {
        tasks.push(
          queryClient.fetchQuery({
            queryKey: queryKeys.analyticalPlans.detail(userId, workspaceId, targetPlanId),
            queryFn: ({ signal }) => analyticalApi.getPlan(targetPlanId, signal),
            staleTime: 0,
          }),
          queryClient.fetchQuery({
            queryKey: queryKeys.analyticalPlans.versions(userId, workspaceId, targetPlanId),
            queryFn: ({ signal }) => analyticalApi.listPlanVersions(targetPlanId, signal),
            staleTime: 0,
          }),
        );
      }
      await Promise.all(tasks);
      if (latestScopeRef.current !== submitScope) {
        return false;
      }
      return true;
    } catch {
      if (latestScopeRef.current === submitScope) {
        setPlanSyncError(
          "Unable to refresh the latest analytical plan state. Click 'Reload Latest Plan' before revising.",
        );
      }
      return false;
    } finally {
      if (latestScopeRef.current === submitScope) {
        setIsSyncingPlan(false);
      }
    }
  };

  const createPlanMutation = useMutation({
    mutationFn: async () => {
      if (!activeWorkflowId) throw new Error("Select or create a workflow first.");
      if (!activeVersionId) throw new Error("Select a parsed dataset version (V1+) first.");
      if (!title.trim()) throw new Error("Plan title is required.");

      return analyticalApi.createPlan(projectId, {
        workflow_id: activeWorkflowId,
        dataset_version_id: activeVersionId,
        title: title.trim(),
        objective: objective.trim() || null,
        assumptions: assumptionsText
          .split("\n")
          .map((l) => l.trim())
          .filter(Boolean),
        expected_outputs: expectedOutputsText
          .split("\n")
          .map((l) => l.trim())
          .filter(Boolean),
        steps: buildValidatedSteps(),
      });
    },
    retry: false,
    onSuccess: async (created) => {
      const submitScope = latestScopeRef.current;
      if (latestScopeRef.current !== submitScope) return;
      setFormError(null);
      setStaleConflict(null);
      setPlanSyncError(null);
      // Seed exact authoritative detail snapshot before switching active plan selection.
      queryClient.setQueryData(
        queryKeys.analyticalPlans.detail(userId, workspaceId, created.plan.id),
        created,
      );
      setSelectedPlanId(created.plan.id);
      const synced = await syncAuthoritativePlanState(created.plan.id, submitScope);
      if (latestScopeRef.current !== submitScope) return;
      if (synced) {
        setActionMessage(
          `Created analytical plan '${created.plan.title}' v${created.active_version?.version_number ?? 1}. Submit for Gate G1 review below.`,
        );
      }
    },
    onError: (err) => {
      setFormError(err instanceof ApiClientError ? `${err.code}: ${err.detail}` : String(err.message));
    },
  });

  const revisePlanMutation = useMutation({
    mutationFn: async () => {
      if (!revisingPlan) throw new Error("No active plan selected for revision.");
      const targetDatasetVersionId = selectedVersionId ?? revisingPlan.datasetVersionId;
      if (!targetDatasetVersionId) {
        throw new Error("Select a parsed dataset version (V1+) for the revision.");
      }
      const payload = {
        expected_row_version: revisingPlan.expectedRowVersion,
        dataset_version_id: targetDatasetVersionId,
        assumptions: assumptionsText
          .split("\n")
          .map((l) => l.trim())
          .filter(Boolean),
        expected_outputs: expectedOutputsText
          .split("\n")
          .map((l) => l.trim())
          .filter(Boolean),
        rationale: revisionRationale.trim() || null,
        steps: buildValidatedSteps(),
      };
      const sig = JSON.stringify({ planId: revisingPlan.planId, payload });
      if (!reviseIdemRef.current || reviseIdemRef.current.sig !== sig) {
        reviseIdemRef.current = { sig, key: crypto.randomUUID() };
      }
      const submitScope = latestScopeRef.current;
      const result = await analyticalApi.createPlanRevision(
        revisingPlan.planId,
        payload,
        reviseIdemRef.current.key,
      );
      return {
        revisedVersion: result,
        revisedPlanId: revisingPlan.planId,
        revisedTitle: revisingPlan.title,
        submitScope,
      };
    },
    retry: false,
    onSuccess: async ({ revisedVersion, revisedPlanId, revisedTitle, submitScope }) => {
      if (latestScopeRef.current !== submitScope) return;
      reviseIdemRef.current = null;
      setFormError(null);
      setStaleConflict(null);
      setRevisingPlan(null);
      setRevisionRationale("");
      const synced = await syncAuthoritativePlanState(revisedPlanId, submitScope);
      if (latestScopeRef.current !== submitScope) return;
      if (synced) {
        setActionMessage(
          `Created immutable revision v${revisedVersion.version_number} for '${revisedTitle}'. Prior pending/approved Gate G1 approvals have been superseded or invalidated; submit v${revisedVersion.version_number} for fresh Gate G1 review.`,
        );
      } else {
        setActionMessage(
          `Created immutable revision v${revisedVersion.version_number} for '${revisedTitle}', but plan refresh failed. Reload latest plan before revising or submitting.`,
        );
      }
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.status === 409) {
        setStaleConflict(`${err.code}: ${err.detail}`);
        setFormError(null);
        return;
      }
      setFormError(err instanceof ApiClientError ? `${err.code}: ${err.detail}` : String(err.message));
    },
  });

  const submitG1Mutation = useMutation({
    mutationFn: async (planVersionId: string) => {
      const submitScope = latestScopeRef.current;
      const targetPlanId = activePlanId;
      const sig = JSON.stringify({ planVersionId, r: g1Rationale.trim() || null });
      if (!g1IdemRef.current || g1IdemRef.current.sig !== sig) {
        g1IdemRef.current = { sig, key: crypto.randomUUID() };
      }
      const req = await analyticalApi.createG1ReviewRequest(
        planVersionId,
        g1Rationale.trim() || null,
        g1IdemRef.current.key,
      );
      return { req, targetPlanId, submitScope };
    },
    retry: false,
    onSuccess: async ({ req, targetPlanId, submitScope }) => {
      if (latestScopeRef.current !== submitScope) return;
      g1IdemRef.current = null;
      setFormError(null);
      setStaleConflict(null);
      setRevisingPlan(null);
      reviseIdemRef.current = null;
      const synced = await syncAuthoritativePlanState(targetPlanId, submitScope);
      if (latestScopeRef.current !== submitScope) return;
      if (synced) {
        setActionMessage(
          `Submitted Gate G1 review request ${req.id.slice(0, 8)}. Approving G1 in the Review Center authorizes and queues execution.`,
        );
      } else {
        setActionMessage(
          `Submitted Gate G1 review request ${req.id.slice(0, 8)}, but plan refresh failed. Reload latest plan before revising.`,
        );
      }
    },
    onError: (err) => {
      if (err instanceof ApiClientError && err.status === 409) {
        setStaleConflict(`${err.code}: ${err.detail}`);
        return;
      }
      setFormError(err instanceof ApiClientError ? `${err.code}: ${err.detail}` : "Failed to submit G1 review.");
    },
  });

  const hasPlanSyncIssue = Boolean(
    planSyncError ||
      planDetailQuery.isError ||
      plansQuery.isError ||
      planVersionsQuery.isError,
  );
  const isPlanSyncBusy =
    isSyncingPlan ||
    createPlanMutation.isPending ||
    submitG1Mutation.isPending ||
    revisePlanMutation.isPending ||
    planDetailQuery.isFetching ||
    plansQuery.isFetching ||
    planVersionsQuery.isFetching;
  const canStartRevision = Boolean(
    planDetailQuery.data &&
      planDetailQuery.data.active_version &&
      planDetailQuery.data.plan.status !== "executing" &&
      !isPlanSyncBusy &&
      !hasPlanSyncIssue,
  );

  const startRevision = () => {
    const detail = planDetailQuery.data;
    const ver = detail?.active_version;
    if (!canStartRevision || !detail || !ver) return;
    setFormError(null);
    setStaleConflict(null);
    reviseIdemRef.current = null;
    setRevisingPlan({
      planId: detail.plan.id,
      title: detail.plan.title,
      expectedRowVersion: detail.plan.row_version,
      baseVersionNumber: ver.version_number,
      datasetVersionId: ver.dataset_version_id,
    });
    setTitle(detail.plan.title);
    setObjective(detail.plan.objective ?? "");
    setAssumptionsText(ver.assumptions.join("\n"));
    setExpectedOutputsText(ver.expected_outputs.join("\n"));
    setRevisionRationale("");
    setSelectedVersionId(ver.dataset_version_id);
    setDraftSteps(
      detail.steps.map((s) => ({
        localId: s.id,
        stepKey: s.step_key,
        toolId: s.tool_id,
        paramsJson: JSON.stringify(s.parameters, null, 2),
        dependsOn: [...s.depends_on_step_keys],
        rationale: s.rationale ?? "",
        seedToken: null,
      })),
    );
  };

  const cancelRevision = () => {
    setRevisingPlan(null);
    reviseIdemRef.current = null;
    setRevisionRationale("");
    setStaleConflict(null);
    setFormError(null);
  };

  const reloadLatestPlan = async () => {
    const submitScope = latestScopeRef.current;
    setStaleConflict(null);
    const synced = await syncAuthoritativePlanState(activePlanId, submitScope);
    if (latestScopeRef.current !== submitScope || !synced) {
      return;
    }
    if (revisingPlan) {
      setRevisingPlan(null);
      reviseIdemRef.current = null;
    }
    setActionMessage("Reloaded latest plan state. Click 'Revise Active Plan' to edit from the latest version.");
  };

  if (!enabled) {
    return (
      <UnavailableState
        badgeLabel="Unavailable"
        title="Active workspace identity required"
        description="Sign in with a valid development workspace to build and inspect analytical plans."
      />
    );
  }

  if (workflowsQuery.isPending || toolsQuery.isPending) {
    return <LoadingState label="Loading analytical workspace" detail="Retrieving tools and workflows." />;
  }

  if (workflowsQuery.isError || toolsQuery.isError) {
    return (
      <ErrorState
        title="Unable to load analytical workspace"
        message="Failed to fetch workflows or analytical tool catalog."
        onRetry={() => {
          void workflowsQuery.refetch();
          void toolsQuery.refetch();
        }}
      />
    );
  }

  const activeVersion = planDetailQuery.data?.active_version ?? null;
  const planVersions = planVersionsQuery.data?.items ?? [];
  const executions = executionsQuery.data?.items ?? [];
  const results = resultsQuery.data?.items ?? [];

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
              Analytical Plan Builder (Manual Governed)
            </h2>
            <p className="text-xs text-[var(--color-text-secondary)]">
              {toolsQuery.data?.core_mvp_manual_count ?? manualTools.length} manual analytical tools
              available ({coreMvpCount} Core MVP · {conditionalManualCount} Conditional V1
              AI-blocked) · {toolsQuery.data?.conditional_v1_disabled_count ?? 0} Conditional V1
              analytical tools disabled · {toolsQuery.data?.ai_enabled_count ?? 0} AI execution-enabled ·{" "}
              {nonPlanDisabledCount} non-plan catalog tools disabled.
            </p>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={createWorkflowMutation.isPending}
            onClick={() => createWorkflowMutation.mutate()}
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            <span>New Planning Workflow</span>
          </Button>
        </CardHeader>
        <CardContent className="space-y-4 text-xs">
          {actionMessage ? (
            <p className="rounded-md border border-[var(--color-accent-primary)]/40 bg-[var(--color-interactive-active)] px-3 py-2 text-[var(--color-text-primary)]">
              {actionMessage}
            </p>
          ) : null}
          {revisingPlan ? (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] px-3 py-2 text-[var(--color-status-warning-text)]">
              <span>
                <strong>Revision Mode:</strong> Editing &ldquo;{revisingPlan.title}&rdquo; (based on
                immutable v{revisingPlan.baseVersionNumber}, row_version{" "}
                {revisingPlan.expectedRowVersion}). Saving creates immutable v
                {revisingPlan.baseVersionNumber + 1} and supersedes or invalidates any pending or
                approved Gate G1 request.
              </span>
              <Button type="button" variant="secondary" size="sm" onClick={cancelRevision}>
                Cancel Revision
              </Button>
            </div>
          ) : null}
          {hasPlanSyncIssue ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-3 py-2 text-[var(--color-status-critical-text)]"
            >
              <span>
                <strong>Sync Error:</strong>{" "}
                {planSyncError ??
                  "Failed to load the latest analytical plan state. Editing is blocked until refreshed."}
              </span>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={isSyncingPlan}
                onClick={() => void reloadLatestPlan()}
              >
                <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Reload Latest Plan</span>
              </Button>
            </div>
          ) : null}
          {staleConflict ? (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-3 py-2 text-[var(--color-status-critical-text)]"
            >
              <span>
                <strong>Stale Conflict:</strong> {staleConflict}
              </span>
              <Button type="button" variant="secondary" size="sm" onClick={() => void reloadLatestPlan()}>
                <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Reload Latest Plan</span>
              </Button>
            </div>
          ) : null}
          {formError ? (
            <p
              role="alert"
              className="rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-3 py-2 text-[var(--color-status-critical-text)]"
            >
              {formError}
            </p>
          ) : null}

          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">Workflow</span>
              <select
                value={activeWorkflowId ?? ""}
                onChange={(e) => setSelectedWorkflowId(e.target.value)}
                className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 font-mono text-[var(--color-text-primary)]"
              >
                <option value="">Select workflow…</option>
                {(workflowsQuery.data?.items ?? []).map((wf) => (
                  <option key={wf.id} value={wf.id}>
                    {wf.id.slice(0, 8)} ({wf.status})
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">Dataset</span>
              <select
                value={activeDatasetId ?? ""}
                onChange={(e) => {
                  setSelectedDatasetId(e.target.value);
                  setSelectedVersionId(null);
                }}
                className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[var(--color-text-primary)]"
              >
                <option value="">Select dataset…</option>
                {(datasetsQuery.data?.items ?? []).map((ds) => (
                  <option key={ds.id} value={ds.id}>
                    {ds.original_filename}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">
                Dataset Version (Immutable V1+)
              </span>
              <select
                value={activeVersionId ?? ""}
                onChange={(e) => setSelectedVersionId(e.target.value)}
                className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 font-mono text-[var(--color-text-primary)]"
              >
                <option value="">Select version…</option>
                {parsedVersions.map((ver) => (
                  <option key={ver.id} value={ver.id}>
                    V{ver.version_number} ({ver.row_count ?? "?"} rows)
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">Plan Title</span>
              <input
                type="text"
                disabled={Boolean(revisingPlan)}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Descriptive & Correlation Baseline"
                className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[var(--color-text-primary)] disabled:opacity-60"
              />
            </label>
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">
                {revisingPlan ? "Revision Rationale (optional)" : "Objective"}
              </span>
              {revisingPlan ? (
                <input
                  type="text"
                  value={revisionRationale}
                  onChange={(e) => setRevisionRationale(e.target.value)}
                  placeholder="Explain why a new immutable revision is needed"
                  className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[var(--color-text-primary)]"
                />
              ) : (
                <input
                  type="text"
                  value={objective}
                  onChange={(e) => setObjective(e.target.value)}
                  placeholder="Business or analytical question"
                  className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[var(--color-text-primary)]"
                />
              )}
            </label>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">
                Assumptions (one per line)
              </span>
              <textarea
                rows={2}
                value={assumptionsText}
                onChange={(e) => setAssumptionsText(e.target.value)}
                placeholder="Synthetic clean numeric inputs; no missing-as-zero substitution."
                className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[var(--color-text-primary)]"
              />
            </label>
            <label className="space-y-1">
              <span className="font-medium text-[var(--color-text-secondary)]">
                Expected Outputs (one per line)
              </span>
              <textarea
                rows={2}
                value={expectedOutputsText}
                onChange={(e) => setExpectedOutputsText(e.target.value)}
                placeholder="Summary table and correlation coefficient."
                className="w-full rounded-lg border border-[var(--color-border-strong)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-[var(--color-text-primary)]"
              />
            </label>
          </div>

          <div className="space-y-2 border-t border-[var(--color-border-subtle)] pt-3">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-[var(--color-text-primary)]">
                Ordered Plan Steps ({draftSteps.length})
              </h3>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => {
                  const nextNum = draftSteps.length + 1;
                  const newKey = `step_${nextNum}`;
                  setDraftSteps((prev) => [
                    ...prev,
                    {
                      localId: crypto.randomUUID(),
                      stepKey: newKey,
                      toolId: "descriptive:mean",
                      paramsJson: "{}",
                      dependsOn: prev.length > 0 ? [prev[prev.length - 1]!.stepKey] : [],
                      rationale: "",
                      seedToken: crypto.randomUUID(),
                    },
                  ]);
                }}
              >
                <Plus aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Add Step</span>
              </Button>
            </div>

            {draftSteps.map((step, idx) => (
              <div
                key={step.localId}
                className="space-y-2 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <input
                      aria-label={`Step ${idx + 1} key`}
                      type="text"
                      value={step.stepKey}
                      onChange={(e) =>
                        setDraftSteps((prev) =>
                          prev.map((s) =>
                            s.localId === step.localId ? { ...s, stepKey: e.target.value } : s,
                          ),
                        )
                      }
                      className="w-[120px] rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2 py-1 font-mono"
                    />
                    <span className="text-[11px] font-medium text-[var(--color-text-secondary)]">
                      Step {idx + 1}
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={draftSteps.length <= 1}
                    aria-label={`Remove step ${idx + 1}`}
                    onClick={() =>
                      setDraftSteps((prev) => prev.filter((s) => s.localId !== step.localId))
                    }
                  >
                    <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                  </Button>
                </div>
                <ToolPicker
                  tools={allTools}
                  stepLabel={`Step ${idx + 1}`}
                  selectedToolId={step.toolId}
                  onSelectTool={(nextTool) => {
                    const nextToken = crypto.randomUUID();
                    setDraftSteps((prev) =>
                      prev.map((s) =>
                        s.localId === step.localId
                          ? {
                              ...s,
                              toolId: nextTool,
                              paramsJson: "{}",
                              seedToken: nextToken,
                            }
                          : s,
                      ),
                    );
                  }}
                />
                <SchemaParameterEditor
                  key={`${step.localId}:${step.toolId}:${step.seedToken ?? "saved"}`}
                  userId={userId}
                  workspaceId={workspaceId}
                  toolId={step.toolId}
                  stepLabel={`Step ${idx + 1}`}
                  paramsJson={step.paramsJson}
                  columnSuggestions={columnSuggestions}
                  columnMetadata={columnMetadata}
                  seedToken={step.seedToken}
                  onChangeParamsJson={(nextJson) =>
                    setDraftSteps((prev) =>
                      prev.map((s) =>
                        s.localId === step.localId ? { ...s, paramsJson: nextJson } : s,
                      ),
                    )
                  }
                />
                {draftSteps.length > 1 ? (
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-[var(--color-text-muted)]">
                    <span>Depends on:</span>
                    {draftSteps
                      .filter((other) => other.localId !== step.localId)
                      .map((other) => {
                        const checked = step.dependsOn.includes(other.stepKey);
                        return (
                          <label key={other.localId} className="inline-flex items-center gap-1 font-mono">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                setDraftSteps((prev) =>
                                  prev.map((s) =>
                                    s.localId !== step.localId
                                      ? s
                                      : {
                                          ...s,
                                          dependsOn: checked
                                            ? s.dependsOn.filter((k) => k !== other.stepKey)
                                            : [...s.dependsOn, other.stepKey],
                                        },
                                  ),
                                )
                              }
                            />
                            {other.stepKey}
                          </label>
                        );
                      })}
                  </div>
                ) : null}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
            <span className="text-[11px] text-[var(--color-text-muted)]">
              Manual plans require Gate G1 approval before execution. Arbitrary SQL, Python scripts,
              and autonomous AI execution are prohibited. Material dataset changes require Gate G2;
              Gate G3/G4 remain deferred to Phase 7.
            </span>
            {revisingPlan ? (
              <div className="flex items-center gap-2">
                <Button type="button" variant="secondary" size="sm" onClick={cancelRevision}>
                  Cancel Revision
                </Button>
                <Button
                  type="button"
                  disabled={revisePlanMutation.isPending}
                  onClick={() => revisePlanMutation.mutate()}
                >
                  <Edit3 aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>
                    {revisePlanMutation.isPending
                      ? "Saving Revision…"
                      : `Save Immutable Revision v${revisingPlan.baseVersionNumber + 1}`}
                  </span>
                </Button>
              </div>
            ) : (
              <Button
                type="button"
                disabled={createPlanMutation.isPending}
                onClick={() => createPlanMutation.mutate()}
              >
                <Play aria-hidden="true" className="h-3.5 w-3.5" />
                <span>{createPlanMutation.isPending ? "Creating Plan…" : "Create Analytical Plan"}</span>
              </Button>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Plans, Gate G1 submission & revision history */}
      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-primary)]" />
            <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
              Analytical Plans & Gate G1 Governance
            </h3>
          </div>
          <Link
            href="/reviews"
            className="text-xs font-medium text-[var(--color-accent-primary)] underline"
          >
            Open Review Center (G1 & G2)
          </Link>
        </CardHeader>
        <CardContent className="space-y-3 text-xs">
          {(plansQuery.data?.items ?? []).length === 0 ? (
            <EmptyState
              badgeLabel="No Plans"
              title="No analytical plans created yet"
              description={`Build a manual governed plan above using the ${manualTools.length} registered analytical tools.`}
            />
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap gap-2">
                {(plansQuery.data?.items ?? []).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setSelectedPlanId(p.id)}
                    className={`rounded-lg border px-3 py-1.5 text-left transition-colors ${
                      p.id === activePlanId
                        ? "border-[var(--color-accent-primary)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                        : "border-[var(--color-border-subtle)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
                    }`}
                  >
                    <span className="font-semibold">{p.title}</span>{" "}
                    <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
                      [{p.status}]
                    </span>
                  </button>
                ))}
              </div>

              {planDetailQuery.data && activeVersion ? (
                <div className="space-y-3 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="font-semibold text-[var(--color-text-primary)]">
                        {planDetailQuery.data.plan.title} — v{activeVersion.version_number}
                      </p>
                      <p className="font-mono text-[11px] text-[var(--color-text-muted)]">
                        Immutable v{activeVersion.version_number} · row_version{" "}
                        {planDetailQuery.data.plan.row_version} · Canonical hash:{" "}
                        {activeVersion.canonical_hash.slice(0, 16)}… · Revisions:{" "}
                        {planVersionsQuery.data?.items.length ?? 1}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusLabel
                        tone={planVersionTone(activeVersion.status)}
                        label={activeVersion.status}
                      />
                      {planDetailQuery.data.plan.status !== "executing" ? (
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          disabled={!canStartRevision}
                          title={
                            isPlanSyncBusy
                              ? "Refreshing latest analytical plan state…"
                              : hasPlanSyncIssue
                                ? "Reload latest plan state before revising."
                                : undefined
                          }
                          onClick={startRevision}
                        >
                          <Edit3 aria-hidden="true" className="h-3.5 w-3.5" />
                          <span>{isPlanSyncBusy ? "Syncing Plan…" : "Revise Active Plan"}</span>
                        </Button>
                      ) : null}
                    </div>
                  </div>
                  {isNonExecutableRevision(activeVersion.status) ? (
                    <p
                      role="status"
                      className="rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-status-critical-bg)] px-2.5 py-1.5 text-[11px] text-[var(--color-status-critical-text)]"
                    >
                      This revision is <strong>{activeVersion.status}</strong> and is non-executable.
                      Any prior Gate G1 approval cannot be reused; create a new immutable revision for
                      fresh Gate G1 review.
                    </p>
                  ) : null}
                  <ol className="list-decimal space-y-1 pl-5 font-mono text-[11px]">
                    {planDetailQuery.data.steps.map((s) => (
                      <li key={s.id}>
                        <strong>{s.step_key}</strong>: {s.tool_id} v{s.tool_version}{" "}
                        {s.depends_on_step_keys.length > 0
                          ? `(depends on: ${s.depends_on_step_keys.join(", ")})`
                          : ""}
                      </li>
                    ))}
                  </ol>
                  {activeVersion.status === "draft" ||
                  activeVersion.status === "revision_required" ? (
                    <div className="space-y-2 border-t border-[var(--color-border-subtle)] pt-2">
                      <p className="text-[11px] text-[var(--color-status-warning-text)]">
                        Submitting creates a Gate G1 review request. Approving Gate G1 in Review
                        Center authorizes and atomically queues execution.
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          type="text"
                          value={g1Rationale}
                          onChange={(e) => setG1Rationale(e.target.value)}
                          placeholder="Optional rationale for Gate G1 review"
                          className="min-w-[200px] flex-1 rounded border border-[var(--color-border-strong)] bg-[var(--color-bg-surface)] px-2.5 py-1.5"
                        />
                        <Button
                          type="button"
                          size="sm"
                          disabled={submitG1Mutation.isPending || isPlanSyncBusy || hasPlanSyncIssue}
                          onClick={() => submitG1Mutation.mutate(activeVersion.id)}
                        >
                          {submitG1Mutation.isPending
                            ? "Submitting…"
                            : "Submit for Gate G1 Review"}
                        </Button>
                      </div>
                    </div>
                  ) : null}
                  {planVersions.length > 0 ? (
                    <div className="space-y-1.5 border-t border-[var(--color-border-subtle)] pt-2">
                      <p className="inline-flex items-center gap-1.5 font-semibold text-[var(--color-text-primary)]">
                        <History aria-hidden="true" className="h-3.5 w-3.5" />
                        Immutable Plan Revision History ({planVersions.length})
                      </p>
                      <div className="overflow-x-auto rounded border border-[var(--color-border-subtle)]">
                        <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left font-mono text-[11px]">
                          <thead className="bg-[var(--color-bg-surface)] text-[var(--color-text-secondary)]">
                            <tr>
                              <th scope="col" className="px-2 py-1 font-medium">Rev</th>
                              <th scope="col" className="px-2 py-1 font-medium">Status</th>
                              <th scope="col" className="px-2 py-1 font-medium">Dataset Ver</th>
                              <th scope="col" className="px-2 py-1 font-medium">Canonical Hash</th>
                              <th scope="col" className="px-2 py-1 font-medium">Supersedes</th>
                              <th scope="col" className="px-2 py-1 font-medium">Created</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-[var(--color-border-subtle)]">
                            {planVersions.map((pv) => (
                              <tr key={pv.id}>
                                <td className="px-2 py-1">v{pv.version_number}</td>
                                <td className="px-2 py-1">
                                  <StatusLabel
                                    tone={planVersionTone(pv.status)}
                                    label={
                                      isNonExecutableRevision(pv.status)
                                        ? `${pv.status} (non-executable)`
                                        : pv.status
                                    }
                                  />
                                </td>
                                <td className="px-2 py-1">{pv.dataset_version_id.slice(0, 8)}…</td>
                                <td className="px-2 py-1" title={pv.canonical_hash}>
                                  {pv.canonical_hash.slice(0, 12)}…
                                </td>
                                <td className="px-2 py-1">
                                  {pv.supersedes_plan_version_id
                                    ? `${pv.supersedes_plan_version_id.slice(0, 8)}…`
                                    : "—"}
                                </td>
                                <td className="px-2 py-1">
                                  {pv.created_at.slice(0, 19).replace("T", " ")}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Execution monitoring */}
      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
            Tool Executions ({executions.length})
          </h3>
          <span className="text-[11px] text-[var(--color-text-muted)]">
            Pause, resume, retry, and cancel controls are available in the AI Analyst workflow tab.
            Automatic crash-restart recovery remains deferred (Phase 8).
          </span>
        </CardHeader>
        <CardContent>
          {executions.length === 0 ? (
            <p className="text-xs text-[var(--color-text-muted)]">
              No tool executions queued for the active workflow yet.
            </p>
          ) : (
            <div className="space-y-3">
              <div className="overflow-x-auto rounded-lg border border-[var(--color-border-subtle)]">
                <table className="min-w-full divide-y divide-[var(--color-border-subtle)] text-left text-xs">
                  <thead className="bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)]">
                    <tr>
                      <th scope="col" className="px-3 py-2 font-medium">Tool</th>
                      <th scope="col" className="px-3 py-2 font-medium">Status</th>
                      <th scope="col" className="px-3 py-2 font-medium">Fence</th>
                      <th scope="col" className="px-3 py-2 font-medium">Error</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border-subtle)] font-mono">
                    {executions.map((ex) => (
                      <tr key={ex.id}>
                        <td className="px-3 py-1.5">{ex.tool_id} v{ex.tool_version}</td>
                        <td className="px-3 py-1.5">{ex.status}</td>
                        <td className="px-3 py-1.5">#{ex.fencing_token}</td>
                        <td className="px-3 py-1.5 text-[var(--color-status-critical-text)]">
                          {ex.error_code ? `${ex.error_code}: ${ex.error_detail ?? ""}` : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {uniqueJobIds.length > 0 ? (
                <div className="space-y-2">
                  {uniqueJobIds.map((jobId) => (
                    <JobAttemptsDrawer
                      key={jobId}
                      userId={userId}
                      workspaceId={workspaceId}
                      jobId={jobId}
                    />
                  ))}
                </div>
              ) : null}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Authentic backend results workspace */}
      <section className="space-y-3" aria-label="Analytical Results">
        <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
          Analytical Results ({results.length})
        </h3>
        {results.length === 0 ? (
          <EmptyState
            badgeLabel="No Results"
            title="No analytical results yet"
            description="Results appear here after Gate G1 approval authorizes execution."
          />
        ) : (
          <div className="space-y-4">
            {results.map((res) => (
              <AnalyticalResultCard
                key={res.id}
                userId={userId}
                workspaceId={workspaceId}
                result={res}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
