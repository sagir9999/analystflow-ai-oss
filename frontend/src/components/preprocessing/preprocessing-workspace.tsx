"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  Play,
  Plus,
  Send,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { G2ApprovalPanel } from "@/components/preprocessing/g2-approval-panel";
import {
  createDefaultStep,
  describeStep,
  ENABLED_PREPROCESSING_TOOLS,
  isNumericDtype,
  PREPROCESSING_TOOL_CATALOG,
} from "@/components/preprocessing/tool-catalog";
import { TransformationPreviewPanel } from "@/components/preprocessing/transformation-preview-panel";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type {
  PreprocessingToolId,
  TransformationExecutionRecord,
  TransformationStep,
} from "@/types/preprocessing";

interface DraftStep {
  readonly localId: string;
  readonly step: TransformationStep;
  readonly rawSynonymText?: string;
}

export interface PreprocessingWorkspaceProps {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}

function isTerminalJobStatus(status: string | undefined): boolean {
  return status === "succeeded" || status === "failed" || status === "cancelled";
}

function parseSynonymPairs(text: string): Record<string, string> | null {
  const out: Record<string, string> = {};
  const lines = text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  if (lines.length === 0) return null;
  for (const line of lines) {
    const idx = line.indexOf("=");
    if (idx <= 0) return null;
    const key = line.slice(0, idx).trim();
    const val = line.slice(idx + 1).trim();
    if (!key) return null;
    out[key] = val;
  }
  return out;
}

export function PreprocessingWorkspace({
  projectId,
  userId,
  workspaceId,
}: PreprocessingWorkspaceProps) {
  const queryClient = useQueryClient();
  const hasScope = Boolean(userId && workspaceId);

  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string | null>(null);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [selectedToolId, setSelectedToolId] = useState<PreprocessingToolId>(
    "preprocessing:impute_mean",
  );
  const [draftSteps, setDraftSteps] = useState<readonly DraftStep[]>([]);
  const [recipeDirty, setRecipeDirty] = useState(false);
  const [selectedProposalId, setSelectedProposalId] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [reviewRationale, setReviewRationale] = useState("");
  const [actionError, setActionError] = useState<{ code: string; detail: string } | null>(null);
  const completedRefreshJobIdRef = useRef<string | null>(null);

  // Stable per-logical-action idempotency keys (never rotated on transport retry).
  const wfKeyRef = useRef<string | null>(null);
  const reviewKeyRef = useRef<{ sig: string; key: string } | null>(null);
  const execKeyRef = useRef<{ sig: string; key: string } | null>(null);

  const workflowsQuery = useQuery({
    queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 20),
    queryFn: ({ signal }) => analystFlowApi.listProjectWorkflows(projectId, { limit: 20, signal }),
    enabled: hasScope,
  });

  const activeWorkflowId = selectedWorkflowId ?? workflowsQuery.data?.items[0]?.id ?? null;

  const datasetsQuery = useQuery({
    queryKey: queryKeys.datasets.list(userId, workspaceId, projectId, null, 50),
    queryFn: ({ signal }) => analystFlowApi.listProjectDatasets(projectId, { limit: 50, signal }),
    enabled: hasScope,
  });

  const activeDatasetId = selectedDatasetId ?? datasetsQuery.data?.items[0]?.id ?? null;

  const versionsQuery = useQuery({
    queryKey: queryKeys.datasets.versions(userId, workspaceId, activeDatasetId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.listDatasetVersions(activeDatasetId!, signal),
    enabled: hasScope && Boolean(activeDatasetId),
  });

  const activeVersionId =
    selectedVersionId ??
    datasetsQuery.data?.items.find((d) => d.id === activeDatasetId)?.active_version_id ??
    versionsQuery.data?.items[0]?.id ??
    null;

  const schemaQuery = useQuery({
    queryKey: queryKeys.datasetVersions.schema(userId, workspaceId, activeVersionId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.getDatasetVersionSchema(activeVersionId!, signal),
    enabled: hasScope && Boolean(activeVersionId),
  });

  const columns = useMemo(
    () => schemaQuery.data?.columns ?? [],
    [schemaQuery.data?.columns],
  );

  const proposalsQuery = useQuery({
    queryKey: queryKeys.workflows.transformations(userId, workspaceId, activeWorkflowId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.listWorkflowTransformations(activeWorkflowId!, signal),
    enabled: hasScope && Boolean(activeWorkflowId),
  });

  const activeProposal = useMemo(() => {
    const items = proposalsQuery.data?.items ?? [];
    if (selectedProposalId) {
      return items.find((p) => p.id === selectedProposalId) ?? items[0] ?? null;
    }
    return items[0] ?? null;
  }, [proposalsQuery.data?.items, selectedProposalId]);

  const previewQuery = useQuery({
    queryKey: queryKeys.transformations.preview(userId, workspaceId, activeProposal?.id ?? ""),
    queryFn: ({ signal }) => analystFlowApi.getTransformationPreview(activeProposal!.id, signal),
    enabled: hasScope && Boolean(activeProposal?.id) && !recipeDirty,
  });

  const approvalsQuery = useQuery({
    queryKey: queryKeys.approvalRequests.list(userId, workspaceId),
    queryFn: ({ signal }) => analystFlowApi.listApprovalRequests(signal),
    enabled: hasScope,
  });

  const activeApprovalRequest = useMemo(() => {
    if (!activeProposal) return null;
    return (
      approvalsQuery.data?.items.find(
        (req) => req.target_type === "transformation_proposal" && req.target_id === activeProposal.id,
      ) ?? null
    );
  }, [approvalsQuery.data?.items, activeProposal]);

  const resultQuery = useQuery({
    queryKey: queryKeys.transformations.result(userId, workspaceId, activeProposal?.id ?? ""),
    queryFn: async ({ signal }): Promise<TransformationExecutionRecord | null> => {
      try {
        return await analystFlowApi.getTransformationResult(activeProposal!.id, signal);
      } catch (err) {
        if (err instanceof ApiClientError && err.status === 404) return null;
        throw err;
      }
    },
    enabled: hasScope && Boolean(activeProposal?.id),
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === "queued" || st === "running" ? 1000 : false;
    },
  });

  const trackedJobId = activeJobId ?? resultQuery.data?.job_id ?? null;

  const jobQuery = useQuery({
    queryKey: queryKeys.jobs.detail(userId, workspaceId, trackedJobId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.getJob(trackedJobId!, signal),
    enabled: hasScope && Boolean(trackedJobId),
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st && !isTerminalJobStatus(st) ? 1000 : false;
    },
  });

  const jobAttemptsQuery = useQuery({
    queryKey: queryKeys.jobs.attempts(userId, workspaceId, trackedJobId ?? ""),
    queryFn: ({ signal }) => analystFlowApi.listJobAttempts(trackedJobId!, signal),
    enabled: hasScope && Boolean(trackedJobId),
  });

  // Refresh dataset/version lineage queries once after an execution succeeds.
  useEffect(() => {
    const job = jobQuery.data;
    if (!job || job.status !== "succeeded" || completedRefreshJobIdRef.current === job.id) return;
    completedRefreshJobIdRef.current = job.id;
    void Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.datasets.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.datasetVersions.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.transformations.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all }),
      queryClient.invalidateQueries({ queryKey: queryKeys.jobs.attempts(userId, workspaceId, job.id) }),
    ]);
  }, [jobQuery.data, queryClient, userId, workspaceId]);

  const createWorkflowMutation = useMutation({
    mutationFn: async () => {
      if (!wfKeyRef.current) {
        wfKeyRef.current = crypto.randomUUID();
      }
      return analystFlowApi.createWorkflow(projectId, { stage: "preparation_g2" }, wfKeyRef.current);
    },
    retry: false,
    onSuccess: async (created) => {
      wfKeyRef.current = null;
      setActionError(null);
      setSelectedWorkflowId(created.id);
      await queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all });
    },
    onError: (err) => {
      setActionError(
        err instanceof ApiClientError
          ? { code: err.code, detail: err.detail }
          : { code: "WORKFLOW_CREATE_FAILED", detail: "Unable to create draft workflow." },
      );
    },
  });

  const proposeMutation = useMutation({
    mutationFn: async () => {
      if (!activeWorkflowId || !activeVersionId) {
        throw new Error("Select a workflow and dataset version first.");
      }
      const normalizedSteps: TransformationStep[] = [];
      for (const item of draftSteps) {
        const s = item.step;
        if (s.tool_id === "preprocessing:drop_missing" && s.columns.length === 0) {
          throw new Error("Drop Missing requires at least one selected column.");
        }
        if (s.tool_id === "preprocessing:normalize_categories" && s.operation === "synonym_map") {
          const parsed = parseSynonymPairs(item.rawSynonymText ?? "");
          if (!parsed) {
            throw new Error("Synonym map requires 'old=new' lines (at least one entry).");
          }
          normalizedSteps.push({ ...s, synonym_map: parsed });
        } else {
          normalizedSteps.push(s);
        }
      }
      return analystFlowApi.createTransformationProposal(activeWorkflowId, {
        dataset_version_id: activeVersionId,
        steps: normalizedSteps,
        supersedes_proposal_id: activeProposal?.id ?? null,
      });
    },
    retry: false,
    onSuccess: async (created) => {
      setActionError(null);
      setRecipeDirty(false);
      setSelectedProposalId(created.id);
      setActiveJobId(null);
      reviewKeyRef.current = null;
      execKeyRef.current = null;
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.transformations.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.approvalRequests.all }),
      ]);
    },
    onError: (err) => {
      setActionError(
        err instanceof ApiClientError
          ? { code: err.code, detail: err.detail }
          : {
              code: "PROPOSAL_INVALID",
              detail: err instanceof Error ? err.message : "Failed to preview recipe.",
            },
      );
    },
  });

  const submitReviewMutation = useMutation({
    mutationFn: async () => {
      if (!activeProposal) throw new Error("No active proposal selected.");
      const sig = `${activeProposal.id}:${activeProposal.canonical_hash}:${reviewRationale.trim()}`;
      if (!reviewKeyRef.current || reviewKeyRef.current.sig !== sig) {
        reviewKeyRef.current = { sig, key: crypto.randomUUID() };
      }
      return analystFlowApi.createG2ReviewRequest(
        activeProposal.id,
        { rationale: reviewRationale.trim() || null },
        reviewKeyRef.current.key,
      );
    },
    retry: false,
    onSuccess: async () => {
      setActionError(null);
      setReviewRationale("");
      reviewKeyRef.current = null;
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.approvalRequests.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.workflows.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.transformations.all }),
      ]);
    },
    onError: (err) => {
      setActionError(
        err instanceof ApiClientError
          ? { code: err.code, detail: err.detail }
          : { code: "REVIEW_REQUEST_FAILED", detail: "Unable to submit Gate G2 review request." },
      );
    },
  });

  const executeMutation = useMutation({
    mutationFn: async () => {
      if (!activeProposal) throw new Error("No active proposal selected.");
      const sig = `${activeProposal.id}:${activeProposal.canonical_hash}:${activeProposal.proposal_version}`;
      if (!execKeyRef.current || execKeyRef.current.sig !== sig) {
        execKeyRef.current = { sig, key: crypto.randomUUID() };
      }
      return analystFlowApi.enqueueTransformationExecution(
        activeProposal.id,
        {
          expected_canonical_hash: activeProposal.canonical_hash,
          expected_proposal_version: activeProposal.proposal_version,
        },
        execKeyRef.current.key,
      );
    },
    retry: false,
    onSuccess: async (accepted) => {
      setActionError(null);
      execKeyRef.current = null;
      setActiveJobId(accepted.job.id);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.transformations.all }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobs.detail(userId, workspaceId, accepted.job.id) }),
      ]);
    },
    onError: (err) => {
      setActionError(
        err instanceof ApiClientError
          ? { code: err.code, detail: err.detail }
          : { code: "EXECUTION_FAILED", detail: "Unable to enqueue transformation execution." },
      );
    },
  });

  function markRecipeChanged(next: readonly DraftStep[]) {
    setDraftSteps(next);
    setRecipeDirty(true);
    setActionError(null);
    reviewKeyRef.current = null;
    execKeyRef.current = null;
  }

  function handleAddStep() {
    if (columns.length === 0) return;
    const step = createDefaultStep(selectedToolId, columns);
    markRecipeChanged([
      ...draftSteps,
      { localId: crypto.randomUUID(), step, rawSynonymText: "" },
    ]);
  }

  function handleMoveStep(index: number, delta: -1 | 1) {
    const target = index + delta;
    if (target < 0 || target >= draftSteps.length) return;
    const copy = [...draftSteps];
    const current = copy[index]!;
    copy[index] = copy[target]!;
    copy[target] = current;
    markRecipeChanged(copy);
  }

  function handleRemoveStep(localId: string) {
    markRecipeChanged(draftSteps.filter((item) => item.localId !== localId));
  }

  function handleUpdateStep(localId: string, updater: (item: DraftStep) => DraftStep) {
    markRecipeChanged(draftSteps.map((item) => (item.localId === localId ? updater(item) : item)));
  }

  if (workflowsQuery.isPending || datasetsQuery.isPending) {
    return (
      <LoadingState
        label="Loading preprocessing workspace"
        detail="Retrieving workflows, datasets, and schema metadata."
      />
    );
  }

  if (workflowsQuery.isError) {
    return (
      <ErrorState
        title="Unable to load project workflows"
        message={
          workflowsQuery.error instanceof ApiClientError
            ? workflowsQuery.error.detail
            : "Backend workflow request failed."
        }
        onRetry={() => void workflowsQuery.refetch()}
      />
    );
  }

  return (
    <div className="space-y-6">
      {/* Header / Workflow selector */}
      <Card>
        <CardHeader className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
              Governed Data Preprocessing & Gate G2
            </h2>
            <p className="text-xs text-[var(--color-text-secondary)]">
              Build deterministic recipes using the 12 approved Core MVP tools, inspect exact
              impacts, and authorize material transformations through Gate G2.
            </p>
          </div>
          <Button
            type="button"
            size="sm"
            variant="primary"
            disabled={createWorkflowMutation.isPending}
            onClick={() => createWorkflowMutation.mutate()}
          >
            <Plus aria-hidden="true" className="h-3.5 w-3.5" />
            <span>{createWorkflowMutation.isPending ? "Creating…" : "New Draft Workflow"}</span>
          </Button>
        </CardHeader>

        <CardContent className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <label className="space-y-1 text-xs">
            <span className="font-medium text-[var(--color-text-primary)]">Active Workflow</span>
            <select
              aria-label="Active workflow"
              value={activeWorkflowId ?? ""}
              onChange={(e) => {
                setSelectedWorkflowId(e.target.value || null);
                setSelectedProposalId(null);
                setActiveJobId(null);
                setRecipeDirty(false);
              }}
              className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-xs text-[var(--color-text-primary)]"
            >
              {(workflowsQuery.data?.items ?? []).length === 0 ? (
                <option value="">No workflow created yet</option>
              ) : (
                workflowsQuery.data?.items.map((wf) => (
                  <option key={wf.id} value={wf.id}>
                    {wf.stage} · {wf.status} ({wf.id.slice(0, 8)})
                  </option>
                ))
              )}
            </select>
          </label>

          <label className="space-y-1 text-xs">
            <span className="font-medium text-[var(--color-text-primary)]">Source Dataset</span>
            <select
              aria-label="Source dataset"
              value={activeDatasetId ?? ""}
              onChange={(e) => {
                setSelectedDatasetId(e.target.value || null);
                setSelectedVersionId(null);
                setRecipeDirty(true);
              }}
              className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-xs text-[var(--color-text-primary)]"
            >
              {(datasetsQuery.data?.items ?? []).length === 0 ? (
                <option value="">No datasets uploaded</option>
              ) : (
                datasetsQuery.data?.items.map((ds) => (
                  <option key={ds.id} value={ds.id}>
                    {ds.original_filename}
                  </option>
                ))
              )}
            </select>
          </label>

          <label className="space-y-1 text-xs">
            <span className="font-medium text-[var(--color-text-primary)]">Source Version</span>
            <select
              aria-label="Source dataset version"
              value={activeVersionId ?? ""}
              onChange={(e) => {
                setSelectedVersionId(e.target.value || null);
                setRecipeDirty(true);
              }}
              className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-xs text-[var(--color-text-primary)]"
            >
              {(versionsQuery.data?.items ?? []).length === 0 ? (
                <option value="">No finalized version</option>
              ) : (
                versionsQuery.data?.items.map((ver) => (
                  <option key={ver.id} value={ver.id}>
                    V{ver.version_number} ({ver.row_count} × {ver.column_count})
                  </option>
                ))
              )}
            </select>
          </label>
        </CardContent>
      </Card>

      {actionError ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-[var(--color-status-critical-border)] bg-[var(--color-bg-inset)] p-3 text-xs text-[var(--color-status-critical-text)]"
        >
          <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">{actionError.code}</p>
            <p>{actionError.detail}</p>
          </div>
        </div>
      ) : null}

      {!activeWorkflowId ? (
        <EmptyState
          badgeLabel="No workflow"
          title="Create a draft workflow to start preprocessing"
          description="Minimal draft workflows anchor transformation proposals, canonical hashes, Gate G2 decisions, and immutable dataset lineage."
        />
      ) : !activeVersionId ? (
        <EmptyState
          badgeLabel="No dataset version"
          title="Upload and materialize a dataset version first"
          description="Preprocessing requires an immutable finalized V1+ Parquet dataset version."
          action={
            <Link
              href={`/projects/${encodeURIComponent(projectId)}/dataset`}
              className={buttonClasses("secondary", "sm")}
            >
              Open Dataset Workspace
            </Link>
          }
        />
      ) : (
        <>
          {/* Visual Recipe Builder */}
          <Card>
            <CardHeader className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
                  Transformation Recipe Builder
                </h3>
                <p className="text-xs text-[var(--color-text-secondary)]">
                  Ordered deterministic steps only — arbitrary SQL, Python, and Conditional V1
                  scaling remain disabled.
                </p>
              </div>
              <StatusLabel
                tone={recipeDirty ? "warning" : "neutral"}
                label={recipeDirty ? "Draft Modified (Re-preview Required)" : "In Sync"}
              />
            </CardHeader>

            <CardContent className="space-y-4">
              <div className="flex flex-wrap items-end gap-2">
                <label className="min-w-[240px] flex-1 space-y-1 text-xs">
                  <span className="font-medium text-[var(--color-text-primary)]">
                    Add Preprocessing Tool
                  </span>
                  <select
                    aria-label="Select preprocessing tool"
                    value={selectedToolId}
                    onChange={(e) => setSelectedToolId(e.target.value as PreprocessingToolId)}
                    className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-2 text-xs text-[var(--color-text-primary)]"
                  >
                    {PREPROCESSING_TOOL_CATALOG.map((tool) => (
                      <option key={tool.tool_id} value={tool.tool_id} disabled={!tool.enabled}>
                        {tool.label} — {tool.materialityHint}
                      </option>
                    ))}
                  </select>
                </label>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={columns.length === 0}
                  onClick={handleAddStep}
                >
                  <Plus aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Add Step</span>
                </Button>
              </div>

              <p className="text-[11px] text-[var(--color-text-muted)]">
                {ENABLED_PREPROCESSING_TOOLS.find((t) => t.tool_id === selectedToolId)?.description}
              </p>

              {draftSteps.length === 0 ? (
                <p className="rounded-md border border-dashed border-[var(--color-border-subtle)] px-3 py-4 text-center text-xs text-[var(--color-text-muted)]">
                  No steps added yet. Select a tool above and click <strong>Add Step</strong>.
                </p>
              ) : (
                <ol className="space-y-2.5">
                  {draftSteps.map((item, idx) => {
                    const s = item.step;
                    const toolMeta = PREPROCESSING_TOOL_CATALOG.find((t) => t.tool_id === s.tool_id);
                    const availableCols = toolMeta?.requiresNumericColumn
                      ? columns.filter((c) => isNumericDtype(c.dtype))
                      : columns;
                    const colOptions = availableCols.length > 0 ? availableCols : columns;
                    return (
                      <li
                        key={item.localId}
                        className="space-y-2 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="font-mono font-semibold text-[var(--color-text-muted)]">
                              #{idx + 1}
                            </span>
                            <span className="font-semibold text-[var(--color-text-primary)]">
                              {describeStep(s)}
                            </span>
                            {toolMeta ? (
                              <StatusLabel tone="neutral" label={toolMeta.materialityHint} />
                            ) : null}
                          </div>
                          <div className="flex items-center gap-1">
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Move step ${idx + 1} up`}
                              disabled={idx === 0}
                              onClick={() => handleMoveStep(idx, -1)}
                            >
                              <ArrowUp aria-hidden="true" className="h-3.5 w-3.5" />
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Move step ${idx + 1} down`}
                              disabled={idx === draftSteps.length - 1}
                              onClick={() => handleMoveStep(idx, 1)}
                            >
                              <ArrowDown aria-hidden="true" className="h-3.5 w-3.5" />
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`Remove step ${idx + 1}`}
                              onClick={() => handleRemoveStep(item.localId)}
                            >
                              <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </div>

                        {/* Parameter inputs */}
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          {"column" in s ? (
                            <label className="space-y-1 text-[11px]">
                              <span className="text-[var(--color-text-muted)]">Column</span>
                              <select
                                value={s.column}
                                onChange={(e) =>
                                  handleUpdateStep(item.localId, (cur) => ({
                                    ...cur,
                                    step: { ...cur.step, column: e.target.value } as TransformationStep,
                                  }))
                                }
                                className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                              >
                                {colOptions.map((c) => (
                                  <option key={c.name} value={c.name}>
                                    {c.name} ({c.dtype})
                                  </option>
                                ))}
                              </select>
                            </label>
                          ) : null}

                          {s.tool_id === "preprocessing:drop_missing" ? (
                            <label className="space-y-1 text-[11px] sm:col-span-2">
                              <span className="text-[var(--color-text-muted)]">Columns</span>
                              <div className="flex flex-wrap gap-2 pt-1">
                                {columns.map((c) => {
                                  const checked = s.columns.includes(c.name);
                                  return (
                                    <label key={c.name} className="inline-flex items-center gap-1 text-xs">
                                      <input
                                        type="checkbox"
                                        checked={checked}
                                        onChange={() =>
                                          handleUpdateStep(item.localId, (cur) => {
                                            const curStep = cur.step;
                                            if (curStep.tool_id !== "preprocessing:drop_missing") return cur;
                                            const nextCols = checked
                                              ? curStep.columns.filter((n) => n !== c.name)
                                              : [...curStep.columns, c.name];
                                            return {
                                              ...cur,
                                              step: { ...curStep, columns: nextCols },
                                            };
                                          })
                                        }
                                      />
                                      <span className="font-mono">{c.name}</span>
                                    </label>
                                  );
                                })}
                              </div>
                            </label>
                          ) : null}

                          {s.tool_id === "preprocessing:drop_duplicates" ? (
                            <label className="space-y-1 text-[11px]">
                              <span className="text-[var(--color-text-muted)]">Keep</span>
                              <select
                                value={s.keep ?? "first"}
                                onChange={(e) =>
                                  handleUpdateStep(item.localId, (cur) => ({
                                    ...cur,
                                    step: {
                                      ...cur.step,
                                      keep: e.target.value as "first" | "last",
                                    } as TransformationStep,
                                  }))
                                }
                                className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                              >
                                <option value="first">first</option>
                                <option value="last">last</option>
                              </select>
                            </label>
                          ) : null}

                          {s.tool_id === "preprocessing:cast_type" ? (
                            <label className="space-y-1 text-[11px]">
                              <span className="text-[var(--color-text-muted)]">Target Type</span>
                              <select
                                value={s.target_type}
                                onChange={(e) =>
                                  handleUpdateStep(item.localId, (cur) => ({
                                    ...cur,
                                    step: {
                                      ...cur.step,
                                      target_type: e.target.value as "integer" | "float" | "string" | "boolean",
                                    } as TransformationStep,
                                  }))
                                }
                                className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                              >
                                <option value="integer">integer</option>
                                <option value="float">float</option>
                                <option value="string">string</option>
                                <option value="boolean">boolean</option>
                              </select>
                            </label>
                          ) : null}

                          {s.tool_id === "preprocessing:outlier_treatment" ? (
                            <label className="space-y-1 text-[11px]">
                              <span className="text-[var(--color-text-muted)]">Method</span>
                              <select
                                value={s.method ?? "clip_iqr"}
                                onChange={(e) =>
                                  handleUpdateStep(item.localId, (cur) => ({
                                    ...cur,
                                    step: {
                                      ...cur.step,
                                      method: e.target.value as "clip_iqr" | "drop_iqr",
                                    } as TransformationStep,
                                  }))
                                }
                                className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                              >
                                <option value="clip_iqr">clip_iqr</option>
                                <option value="drop_iqr">drop_iqr</option>
                              </select>
                            </label>
                          ) : null}

                          {s.tool_id === "preprocessing:normalize_dates" ? (
                            <label className="space-y-1 text-[11px]">
                              <span className="text-[var(--color-text-muted)]">Output Format</span>
                              <select
                                value={s.output_format ?? "iso_date"}
                                onChange={(e) =>
                                  handleUpdateStep(item.localId, (cur) => ({
                                    ...cur,
                                    step: {
                                      ...cur.step,
                                      output_format: e.target.value as "iso_date" | "iso_timestamp",
                                    } as TransformationStep,
                                  }))
                                }
                                className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                              >
                                <option value="iso_date">iso_date</option>
                                <option value="iso_timestamp">iso_timestamp</option>
                              </select>
                            </label>
                          ) : null}

                          {s.tool_id === "preprocessing:normalize_categories" ? (
                            <>
                              <label className="space-y-1 text-[11px]">
                                <span className="text-[var(--color-text-muted)]">Operation</span>
                                <select
                                  value={s.operation ?? "trim_whitespace"}
                                  onChange={(e) =>
                                    handleUpdateStep(item.localId, (cur) => ({
                                      ...cur,
                                      step: {
                                        ...cur.step,
                                        operation: e.target.value as
                                          | "trim_whitespace"
                                          | "lowercase"
                                          | "uppercase"
                                          | "synonym_map",
                                      } as TransformationStep,
                                    }))
                                  }
                                  className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                                >
                                  <option value="trim_whitespace">trim_whitespace</option>
                                  <option value="lowercase">lowercase</option>
                                  <option value="uppercase">uppercase</option>
                                  <option value="synonym_map">synonym_map</option>
                                </select>
                              </label>
                              <label className="flex items-center gap-2 self-end pb-1.5 text-xs">
                                <input
                                  type="checkbox"
                                  checked={Boolean(s.is_key_or_analytical_column)}
                                  onChange={(e) =>
                                    handleUpdateStep(item.localId, (cur) => ({
                                      ...cur,
                                      step: {
                                        ...cur.step,
                                        is_key_or_analytical_column: e.target.checked,
                                      } as TransformationStep,
                                    }))
                                  }
                                />
                                <span>Key / analytical column (forces G2)</span>
                              </label>
                              {s.operation === "synonym_map" ? (
                                <label className="space-y-1 text-[11px] sm:col-span-3">
                                  <span className="text-[var(--color-text-muted)]">
                                    Synonym Map (one <code>old=new</code> per line)
                                  </span>
                                  <textarea
                                    rows={2}
                                    value={item.rawSynonymText ?? ""}
                                    onChange={(e) =>
                                      handleUpdateStep(item.localId, (cur) => ({
                                        ...cur,
                                        rawSynonymText: e.target.value,
                                      }))
                                    }
                                    className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 font-mono text-xs text-[var(--color-text-primary)]"
                                  />
                                </label>
                              ) : null}
                            </>
                          ) : null}

                          {s.tool_id === "preprocessing:encode_categorical" ? (
                            <>
                              <label className="space-y-1 text-[11px]">
                                <span className="text-[var(--color-text-muted)]">Method</span>
                                <select
                                  value={s.method ?? "one_hot"}
                                  onChange={(e) =>
                                    handleUpdateStep(item.localId, (cur) => ({
                                      ...cur,
                                      step: {
                                        ...cur.step,
                                        method: e.target.value as "one_hot" | "ordinal",
                                      } as TransformationStep,
                                    }))
                                  }
                                  className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 text-xs text-[var(--color-text-primary)]"
                                >
                                  <option value="one_hot">one_hot</option>
                                  <option value="ordinal">ordinal</option>
                                </select>
                              </label>
                              <label className="space-y-1 text-[11px]">
                                <span className="text-[var(--color-text-muted)]">
                                  Max Categories (2–50)
                                </span>
                                <input
                                  type="number"
                                  min={2}
                                  max={50}
                                  value={s.max_categories ?? 20}
                                  onChange={(e) =>
                                    handleUpdateStep(item.localId, (cur) => ({
                                      ...cur,
                                      step: {
                                        ...cur.step,
                                        max_categories: Math.max(
                                          2,
                                          Math.min(50, Number.parseInt(e.target.value || "20", 10)),
                                        ),
                                      } as TransformationStep,
                                    }))
                                  }
                                  className="w-full rounded border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2 py-1.5 font-mono text-xs text-[var(--color-text-primary)]"
                                />
                              </label>
                            </>
                          ) : null}
                        </div>
                      </li>
                    );
                  })}
                </ol>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-border-subtle)] pt-3">
                <p className="text-[11px] text-[var(--color-text-muted)]">
                  Previewing evaluates the recipe read-only and never modifies or executes the
                  source dataset.
                </p>
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  disabled={draftSteps.length === 0 || proposeMutation.isPending}
                  onClick={() => proposeMutation.mutate()}
                >
                  {proposeMutation.isPending
                    ? "Evaluating Preview…"
                    : "Preview Recipe (No Mutation)"}
                </Button>
              </div>
            </CardContent>
          </Card>

          {/* Saved Proposals Selector */}
          {(proposalsQuery.data?.items.length ?? 0) > 0 ? (
            <Card>
              <CardHeader className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
                  Workflow Proposals ({proposalsQuery.data?.items.length})
                </h3>
                {activeProposal ? (
                  <StatusLabel
                    tone={
                      activeProposal.status === "executed" || activeProposal.status === "approved"
                        ? "success"
                        : activeProposal.status === "rejected" || activeProposal.status === "failed"
                          ? "critical"
                          : "warning"
                    }
                    label={`v${activeProposal.proposal_version} · ${activeProposal.status}`}
                  />
                ) : null}
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {proposalsQuery.data?.items.map((prop) => {
                  const selected = prop.id === activeProposal?.id;
                  return (
                    <button
                      key={prop.id}
                      type="button"
                      onClick={() => {
                        setSelectedProposalId(prop.id);
                        setRecipeDirty(false);
                        setActiveJobId(null);
                      }}
                      className={`rounded-md border px-2.5 py-1.5 text-left text-xs transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                        selected
                          ? "border-[var(--color-accent-primary)] bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                          : "border-[var(--color-border-subtle)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
                      }`}
                    >
                      <span className="font-mono font-semibold">v{prop.proposal_version}</span> ·{" "}
                      <span>{prop.materiality_tier}</span> · <span>{prop.status}</span>
                    </button>
                  );
                })}
              </CardContent>
            </Card>
          ) : null}

          {/* Stale Draft Banner */}
          {recipeDirty && activeProposal ? (
            <div
              role="status"
              className="rounded-lg border border-[var(--color-status-warning-border)] bg-[var(--color-bg-inset)] p-3 text-xs text-[var(--color-status-warning-text)]"
            >
              Recipe draft changed since Proposal v{activeProposal.proposal_version}. Preview and
              approval state are invalidated until you click{" "}
              <strong>Preview Recipe (No Mutation)</strong>.
            </div>
          ) : null}

          {/* Preview Panel */}
          {activeProposal && !recipeDirty && previewQuery.data ? (
            <TransformationPreviewPanel proposal={activeProposal} preview={previewQuery.data} />
          ) : null}

          {/* Gate G2 Submission & Execution Controls */}
          {activeProposal && !recipeDirty ? (
            <Card>
              <CardHeader>
                <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
                  Governance & Durable Execution — Proposal v{activeProposal.proposal_version}
                </h3>
                <p className="text-xs text-[var(--color-text-secondary)]">
                  The backend remains the sole authority for Gate G2 requirements, canonical hash
                  verification, and execution eligibility.
                </p>
              </CardHeader>
              <CardContent className="space-y-4">
                {activeProposal.status === "draft" ||
                activeProposal.status === "revision_required" ? (
                  <div className="space-y-2 rounded-lg border border-[var(--color-border-subtle)] p-3">
                    <label className="block space-y-1 text-xs">
                      <span className="font-medium text-[var(--color-text-primary)]">
                        Gate G2 Review Rationale (optional)
                      </span>
                      <input
                        type="text"
                        maxLength={1000}
                        value={reviewRationale}
                        onChange={(e) => setReviewRationale(e.target.value)}
                        placeholder="Summarize why this transformation is proposed."
                        className="w-full rounded-md border border-[var(--color-border-default)] bg-[var(--color-bg-surface)] px-2.5 py-1.5 text-xs text-[var(--color-text-primary)]"
                      />
                    </label>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      disabled={submitReviewMutation.isPending}
                      onClick={() => submitReviewMutation.mutate()}
                    >
                      <Send aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>
                        {submitReviewMutation.isPending
                          ? "Submitting…"
                          : "Submit for Gate G2 Review"}
                      </span>
                    </Button>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-xs text-[var(--color-text-muted)]">
                    Explicit user click required. Execution produces a new immutable dataset version
                    without modifying V0 or earlier versions.
                  </p>
                  <Button
                    type="button"
                    size="sm"
                    variant="primary"
                    disabled={executeMutation.isPending}
                    onClick={() => executeMutation.mutate()}
                  >
                    <Play aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>
                      {executeMutation.isPending ? "Enqueuing…" : "Execute Transformation"}
                    </span>
                  </Button>
                </div>
              </CardContent>
            </Card>
          ) : null}

          {/* Bound G2 Approval Panel */}
          {activeProposal && !recipeDirty && activeApprovalRequest ? (
            <G2ApprovalPanel
              userId={userId}
              workspaceId={workspaceId}
              approvalRequest={activeApprovalRequest}
            />
          ) : null}

          {/* Execution Result, Durable Job & Lineage */}
          {activeProposal && (resultQuery.data || jobQuery.data) ? (
            <Card>
              <CardHeader className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">
                    Execution Status & Output Lineage
                  </h3>
                  <p className="text-xs text-[var(--color-text-muted)]">
                    Durable execution records are persisted; automatic OS crash-restart recovery,
                    job cancellation, and retry are not implemented in this phase.
                  </p>
                </div>
                <StatusLabel
                  tone={
                    (resultQuery.data?.status ?? jobQuery.data?.status) === "succeeded"
                      ? "success"
                      : (resultQuery.data?.status ?? jobQuery.data?.status) === "failed"
                        ? "critical"
                        : "warning"
                  }
                  label={resultQuery.data?.status ?? jobQuery.data?.status ?? "queued"}
                />
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Parent Dataset Version</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      {resultQuery.data?.parent_dataset_version_id ?? activeProposal.parent_dataset_version_id}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Output Dataset Version</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      {resultQuery.data?.output_dataset_version_id ?? "Pending / None"}
                    </dd>
                  </div>
                  {resultQuery.data?.output_sha256 ? (
                    <div className="sm:col-span-2">
                      <dt className="text-[var(--color-text-muted)]">Output Parquet SHA-256</dt>
                      <dd className="break-all font-mono text-[var(--color-text-primary)]">
                        {resultQuery.data.output_sha256}
                      </dd>
                    </div>
                  ) : null}
                  {resultQuery.data?.g2_skipped ? (
                    <div className="sm:col-span-2">
                      <dt className="text-[var(--color-text-muted)]">G2 Policy Audit</dt>
                      <dd className="text-[var(--color-text-secondary)]">
                        Skipped ({resultQuery.data.materiality_tier}):{" "}
                        {resultQuery.data.g2_skip_justification}
                      </dd>
                    </div>
                  ) : null}
                </dl>

                {resultQuery.data?.error_code ? (
                  <p className="rounded-md border border-[var(--color-status-critical-border)] bg-[var(--color-bg-inset)] p-2 text-[var(--color-status-critical-text)]">
                    <strong>{resultQuery.data.error_code}:</strong> {resultQuery.data.error_detail}
                  </p>
                ) : null}

                {(jobAttemptsQuery.data?.items.length ?? 0) > 0 ? (
                  <div className="space-y-1">
                    <p className="font-semibold text-[var(--color-text-muted)]">Job Attempts</p>
                    <ul className="space-y-1 font-mono text-[11px]">
                      {jobAttemptsQuery.data?.items.map((att) => (
                        <li key={att.id}>
                          Attempt #{att.attempt_number} · {att.status} · token {att.fencing_token}
                          {att.error_code ? ` · ${att.error_code}` : ""}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {resultQuery.data?.output_dataset_version_id ? (
                  <Link
                    href={`/projects/${encodeURIComponent(projectId)}/dataset`}
                    className={buttonClasses("secondary", "sm")}
                  >
                    Inspect New Version in Dataset Explorer
                  </Link>
                ) : null}
              </CardContent>
            </Card>
          ) : null}
        </>
      )}
    </div>
  );
}
