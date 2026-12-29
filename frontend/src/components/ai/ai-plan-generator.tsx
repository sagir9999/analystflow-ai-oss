"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, RefreshCw, ShieldCheck, Sparkles } from "lucide-react";
import { useRef, useState } from "react";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { aiApi, isClarificationOutcome, resolveIdempotencyKeyForPayload } from "@/lib/api/ai-client";
import { analyticalApi } from "@/lib/api/analytical-client";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { AnalyticalPlanClarificationResponse, AnalyticalPlanDetailRead } from "@/types/analytical";
import type { ApprovalRequestRecord, WorkflowRecord } from "@/types/preprocessing";

export interface AiPlanGeneratorProps {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly selectedWorkflow: WorkflowRecord | null;
  readonly selectedDatasetVersionId: string | null;
  readonly onSelectDatasetVersionId: (versionId: string | null) => void;
  readonly onWorkflowCreated?: (workflow: WorkflowRecord) => void;
  readonly onActivePlanVersionChange?: (planVersionId: string | null) => void;
  readonly onUsageUpdated?: () => void;
}

function planStatusTone(status: string): StatusTone {
  switch (status) {
    case "approved":
    case "completed":
      return "success";
    case "pending_review":
    case "revision_required":
    case "superseded":
    case "invalidated":
      return "warning";
    case "rejected":
    case "failed":
      return "critical";
    case "executing":
      return "info";
    default:
      return "ai";
  }
}

function formatError(err: unknown): { code: string | null; message: string } {
  if (err instanceof ApiClientError) return { code: err.code, message: err.detail };
  return { code: null, message: "AI analytical planning request failed." };
}

export function AiPlanGenerator({
  projectId,
  userId,
  workspaceId,
  selectedWorkflow,
  selectedDatasetVersionId,
  onSelectDatasetVersionId,
  onWorkflowCreated,
  onActivePlanVersionChange,
  onUsageUpdated,
}: AiPlanGeneratorProps) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [objective, setObjective] = useState("");
  const [feedback, setFeedback] = useState("");
  const [g1Rationale, setG1Rationale] = useState("");
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [clarification, setClarification] = useState<AnalyticalPlanClarificationResponse | null>(
    null,
  );
  const [submittedG1Request, setSubmittedG1Request] = useState<ApprovalRequestRecord | null>(null);
  const [actionError, setActionError] = useState<{ code: string | null; message: string } | null>(
    null,
  );
  const createPlanIdemRef = useRef<{ fingerprint: string; key: string } | null>(null);
  const revisePlanIdemRef = useRef<{ fingerprint: string; key: string } | null>(null);
  const g1IdemRef = useRef<{ fingerprint: string; key: string } | null>(null);
  const workflowIdemRef = useRef<{ fingerprint: string; key: string } | null>(null);

  const datasetsQuery = useQuery({
    queryKey: queryKeys.datasets.list(userId, workspaceId, projectId, null, 50),
    queryFn: ({ signal }) => analystFlowApi.listProjectDatasets(projectId, { limit: 50, signal }),
    enabled: Boolean(userId && workspaceId && projectId),
  });

  const datasets = datasetsQuery.data?.items ?? [];
  const [selectedDatasetId, setSelectedDatasetId] = useState<string | null>(null);
  const effectiveDataset =
    (selectedDatasetId ? datasets.find((d) => d.id === selectedDatasetId) : null) ??
    datasets[0] ??
    null;
  const effectiveDatasetId = effectiveDataset?.id ?? null;

  const versionsQuery = useQuery({
    queryKey: effectiveDatasetId
      ? queryKeys.datasets.versions(userId, workspaceId, effectiveDatasetId)
      : ["datasets", "versions", "none"],
    queryFn: ({ signal }) => analystFlowApi.listDatasetVersions(effectiveDatasetId!, signal),
    enabled: Boolean(userId && workspaceId && effectiveDatasetId),
  });

  const versions = versionsQuery.data?.items ?? [];
  const activeDatasetVersionId = effectiveDataset?.active_version_id ?? null;
  const effectiveDatasetVersionId =
    selectedDatasetVersionId && versions.some((v) => v.id === selectedDatasetVersionId)
      ? selectedDatasetVersionId
      : (activeDatasetVersionId && versions.some((v) => v.id === activeDatasetVersionId)
          ? activeDatasetVersionId
          : (versions[0]?.id ?? null));

  const plansQuery = useQuery({
    queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
    queryFn: ({ signal }) => analyticalApi.listProjectPlans(projectId, 50, signal),
    enabled: Boolean(userId && workspaceId && projectId),
  });

  const plans = plansQuery.data?.items ?? [];
  const effectivePlanId =
    selectedPlanId && plans.some((p) => p.id === selectedPlanId)
      ? selectedPlanId
      : (plans[0]?.id ?? null);

  const planDetailQuery = useQuery({
    queryKey: effectivePlanId
      ? queryKeys.analyticalPlans.detail(userId, workspaceId, effectivePlanId)
      : ["analytical-plans", "detail", "none"],
    queryFn: ({ signal }) => analyticalApi.getPlan(effectivePlanId!, signal),
    enabled: Boolean(userId && workspaceId && effectivePlanId),
  });

  const activePlanDetail: AnalyticalPlanDetailRead | null = planDetailQuery.data ?? null;

  const createWorkflowMutation = useMutation({
    mutationFn: async () => {
      const fp = JSON.stringify({ projectId, stage: "planning_g1" });
      workflowIdemRef.current = resolveIdempotencyKeyForPayload(workflowIdemRef.current, fp);
      return analystFlowApi.createWorkflow(
        projectId,
        { stage: "planning_g1" },
        workflowIdemRef.current.key,
      );
    },
    onSuccess: async (wf) => {
      workflowIdemRef.current = null;
      setActionError(null);
      await queryClient.invalidateQueries({
        queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 50),
      });
      onWorkflowCreated?.(wf);
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const generateDraftMutation = useMutation({
    mutationFn: async () => {
      if (!selectedWorkflow || !effectiveDatasetVersionId) {
        throw new Error("Select a workflow and immutable dataset version first.");
      }
      const payload = {
        workflow_id: selectedWorkflow.id,
        dataset_version_id: effectiveDatasetVersionId,
        title: title.trim(),
        objective: objective.trim(),
        assumptions: [],
        expected_outputs: [],
        rationale: null,
        mode: "ai_assisted" as const,
        steps: [],
      };
      const fp = JSON.stringify({ projectId, payload });
      createPlanIdemRef.current = resolveIdempotencyKeyForPayload(createPlanIdemRef.current, fp);
      return aiApi.createAiAssistedPlan(projectId, payload, createPlanIdemRef.current.key);
    },
    onSuccess: async (result) => {
      createPlanIdemRef.current = null;
      setActionError(null);
      setSubmittedG1Request(null);
      if (isClarificationOutcome(result)) {
        setClarification(result);
        onUsageUpdated?.();
        return;
      }
      setClarification(null);
      setSelectedPlanId(result.plan.id);
      onActivePlanVersionChange?.(result.active_version?.id ?? null);
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalPlans.detail(userId, workspaceId, result.plan.id),
        }),
      ]);
      onUsageUpdated?.();
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const reviseWithFeedbackMutation = useMutation({
    mutationFn: async () => {
      if (!activePlanDetail || !activePlanDetail.active_version || !effectiveDatasetVersionId) {
        throw new Error("No active analytical plan version loaded.");
      }
      const payload = {
        expected_row_version: activePlanDetail.plan.row_version,
        dataset_version_id: effectiveDatasetVersionId,
        assumptions: [],
        expected_outputs: [],
        rationale: null,
        objective: objective.trim() || activePlanDetail.plan.objective,
        feedback: feedback.trim(),
        mode: "ai_assisted" as const,
        steps: [],
      };
      const fp = JSON.stringify({ planId: activePlanDetail.plan.id, payload });
      revisePlanIdemRef.current = resolveIdempotencyKeyForPayload(revisePlanIdemRef.current, fp);
      return aiApi.createAiAssistedPlanRevision(
        activePlanDetail.plan.id,
        payload,
        revisePlanIdemRef.current.key,
      );
    },
    onSuccess: async (result) => {
      revisePlanIdemRef.current = null;
      setActionError(null);
      setSubmittedG1Request(null);
      if (isClarificationOutcome(result)) {
        setClarification(result);
        onUsageUpdated?.();
        return;
      }
      setClarification(null);
      setFeedback("");
      onActivePlanVersionChange?.(result.id);
      if (activePlanDetail) {
        await Promise.all([
          queryClient.invalidateQueries({
            queryKey: queryKeys.analyticalPlans.detail(userId, workspaceId, activePlanDetail.plan.id),
          }),
          queryClient.invalidateQueries({
            queryKey: queryKeys.analyticalPlans.versions(
              userId,
              workspaceId,
              activePlanDetail.plan.id,
            ),
          }),
          queryClient.invalidateQueries({
            queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
          }),
        ]);
      }
      onUsageUpdated?.();
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const submitG1Mutation = useMutation({
    mutationFn: async () => {
      const version = activePlanDetail?.active_version;
      if (!version) throw new Error("No active plan version selected.");
      const rationale = g1Rationale.trim() || null;
      const fp = JSON.stringify({ planVersionId: version.id, rationale });
      g1IdemRef.current = resolveIdempotencyKeyForPayload(g1IdemRef.current, fp);
      return analyticalApi.createG1ReviewRequest(version.id, rationale, g1IdemRef.current.key);
    },
    onSuccess: async (req) => {
      g1IdemRef.current = null;
      setActionError(null);
      setG1Rationale("");
      setSubmittedG1Request(req);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.approvalRequests.all }),
        activePlanDetail
          ? queryClient.invalidateQueries({
              queryKey: queryKeys.analyticalPlans.detail(
                userId,
                workspaceId,
                activePlanDetail.plan.id,
              ),
            })
          : Promise.resolve(),
        queryClient.invalidateQueries({
          queryKey: queryKeys.analyticalPlans.list(userId, workspaceId, projectId),
        }),
      ]);
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const handleReloadPlan = async () => {
    setActionError(null);
    await Promise.all([
      plansQuery.refetch(),
      effectivePlanId ? planDetailQuery.refetch() : Promise.resolve(),
    ]);
  };

  const activeVersion = activePlanDetail?.active_version ?? null;
  const canSubmitG1 =
    activeVersion !== null &&
    (activeVersion.status === "draft" || activeVersion.status === "revision_required");

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-[var(--color-text-primary)]">
            <Sparkles aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-ai-text)]" />
            <span>AI-Assisted Analytical Planning (Draft Only)</span>
          </h2>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Generates structured draft plans using the 24-tool planning registry. Zero auto-execution.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusLabel tone="ai" label="Mock Provider Mode" />
          <Button type="button" variant="ghost" size="sm" onClick={() => void handleReloadPlan()}>
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Reload</span>
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4 text-xs">
        <div
          role="note"
          className="rounded-lg border border-[var(--color-accent-ai)]/35 bg-[var(--color-accent-ai)]/10 p-3 text-[var(--color-text-secondary)]"
        >
          <p>
            <strong className="text-[var(--color-text-primary)]">Offline Deterministic Mode:</strong>{" "}
            Only safe dataset schema metadata and aggregate statistics are screened through the
            privacy gateway — raw dataset rows and credentials are never sent. Every AI-generated
            plan remains an <strong>unapproved draft</strong> until explicit human Gate G1 approval.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="space-y-1">
            <label
              htmlFor="ai-plan-dataset"
              className="block font-medium text-[var(--color-text-secondary)]"
            >
              Dataset
            </label>
            <select
              id="ai-plan-dataset"
              value={effectiveDatasetId ?? ""}
              onChange={(e) => {
                setSelectedDatasetId(e.target.value || null);
                onSelectDatasetVersionId(null);
              }}
              className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-2 text-xs text-[var(--color-text-primary)]"
            >
              {datasets.length === 0 ? (
                <option value="">No datasets uploaded yet</option>
              ) : (
                datasets.map((ds) => (
                  <option key={ds.id} value={ds.id}>
                    {ds.original_filename} ({ds.status})
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="space-y-1">
            <label
              htmlFor="ai-plan-dataset-version"
              className="block font-medium text-[var(--color-text-secondary)]"
            >
              Immutable Dataset Version
            </label>
            <select
              id="ai-plan-dataset-version"
              value={effectiveDatasetVersionId ?? ""}
              onChange={(e) => onSelectDatasetVersionId(e.target.value || null)}
              className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-2 text-xs text-[var(--color-text-primary)]"
            >
              {versions.length === 0 ? (
                <option value="">No versions available</option>
              ) : (
                versions.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version_number} {v.id === activeDatasetVersionId ? "(active)" : "(historical)"} —{" "}
                    {v.row_count}×{v.column_count}
                  </option>
                ))
              )}
            </select>
          </div>
        </div>

        {!selectedWorkflow ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
            <p className="text-[var(--color-text-secondary)]">
              A workflow container is required before generating an AI-assisted plan.
            </p>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={createWorkflowMutation.isPending}
              onClick={() => createWorkflowMutation.mutate()}
            >
              {createWorkflowMutation.isPending ? "Creating..." : "Create Draft Workflow"}
            </Button>
          </div>
        ) : null}

        <form
          className="space-y-3 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!title.trim() || !objective.trim() || !selectedWorkflow || !effectiveDatasetVersionId)
              return;
            generateDraftMutation.mutate();
          }}
        >
          <div className="space-y-1">
            <label
              htmlFor="ai-plan-title"
              className="block font-medium text-[var(--color-text-secondary)]"
            >
              Plan Title
            </label>
            <input
              id="ai-plan-title"
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g., Revenue Drivers Analysis"
              maxLength={200}
              className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-3 py-2 text-sm text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)]"
            />
          </div>

          <div className="space-y-1">
            <label
              htmlFor="ai-plan-objective"
              className="block font-medium text-[var(--color-text-secondary)]"
            >
              Natural-Language Business Objective
            </label>
            <textarea
              id="ai-plan-objective"
              rows={3}
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
              placeholder="Describe the analysis goal, target metric, grouping dimension, and time window..."
              className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-3 py-2 text-sm text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)]"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[11px] text-[var(--color-text-muted)]">
              Standalone historical objective-version listing is deferred until a dedicated read
              endpoint is authorized.
            </p>
            <Button
              type="submit"
              variant="primary"
              size="sm"
              disabled={
                !title.trim() ||
                !objective.trim() ||
                !selectedWorkflow ||
                !effectiveDatasetVersionId ||
                generateDraftMutation.isPending
              }
            >
              <Sparkles aria-hidden="true" className="h-3.5 w-3.5" />
              <span>
                {generateDraftMutation.isPending ? "Generating Draft..." : "Generate AI Draft Plan"}
              </span>
            </Button>
          </div>
        </form>

        {clarification ? (
          <div
            role="status"
            className="space-y-2.5 rounded-lg border border-[var(--color-status-warning)]/50 bg-[var(--color-status-warning)]/12 p-3.5 text-[var(--color-text-primary)]"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-semibold text-[var(--color-status-warning-text)]">
                <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
                <span>Clarification Required (No Plan Created)</span>
              </div>
              <StatusLabel
                tone="warning"
                label={`Objective v${clarification.objective_version.version_number} • ${clarification.objective_version.status}`}
              />
            </div>
            <p className="text-xs text-[var(--color-text-secondary)]">{clarification.summary}</p>
            <ul className="list-disc space-y-1 pl-5 text-xs text-[var(--color-text-primary)]">
              {clarification.missing_information.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--color-status-warning)]/30 pt-2 text-[11px] text-[var(--color-text-muted)]">
              <span className="font-mono">
                usage {clarification.ai_usage_record_id.slice(0, 8)} • hash{" "}
                {clarification.objective_version.canonical_hash.slice(0, 12)}
              </span>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => {
                  setObjective(clarification.objective_version.objective_text);
                  document.getElementById("ai-plan-objective")?.focus();
                }}
              >
                Refine Objective &amp; Resubmit
              </Button>
            </div>
          </div>
        ) : null}

        {actionError ? (
          <div
            role="alert"
            className="space-y-2 rounded-md border border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 p-3 text-[var(--color-status-critical-text)]"
          >
            <p className="font-semibold">{actionError.code ?? "PLAN_GENERATION_FAILED"}</p>
            <p>{actionError.message}</p>
            {actionError.code === "STALE_VERSION_CONFLICT" ||
            actionError.code === "CONFLICT" ? (
              <Button type="button" variant="secondary" size="sm" onClick={() => void handleReloadPlan()}>
                Reload Latest Plan
              </Button>
            ) : null}
          </div>
        ) : null}

        {plansQuery.isPending ? (
          <LoadingState label="Loading analytical plans" detail="Checking existing plans." />
        ) : plansQuery.isError ? (
          <ErrorState
            title="Unable to load analytical plans"
            message={formatError(plansQuery.error).message}
            onRetry={() => void plansQuery.refetch()}
          />
        ) : plans.length > 0 ? (
          <div className="space-y-3 border-t border-[var(--color-border-subtle)] pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label
                htmlFor="active-ai-plan-select"
                className="font-semibold text-[var(--color-text-primary)]"
              >
                Active Analytical Plan
              </label>
              <select
                id="active-ai-plan-select"
                value={effectivePlanId ?? ""}
                onChange={(e) => {
                  setSelectedPlanId(e.target.value || null);
                  setSubmittedG1Request(null);
                  setActionError(null);
                }}
                className="max-w-full rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-1 text-xs text-[var(--color-text-primary)]"
              >
                {plans.map((p) => {
                  const authoritative =
                    activePlanDetail &&
                    activePlanDetail.plan.id === p.id &&
                    activePlanDetail.plan.row_version >= p.row_version
                      ? activePlanDetail.plan
                      : p;
                  return (
                    <option key={p.id} value={p.id}>
                      {authoritative.title} ({authoritative.status}, v{authoritative.row_version})
                    </option>
                  );
                })}
              </select>
            </div>

            {activePlanDetail && activeVersion ? (
              <div className="space-y-3 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-[var(--color-text-primary)]">
                      {activePlanDetail.plan.title} (v{activeVersion.version_number})
                    </span>
                    <StatusLabel
                      tone={planStatusTone(activeVersion.status)}
                      label={
                        activeVersion.source_mode === "ai_assisted" &&
                        activeVersion.status === "draft"
                          ? "AI-Assisted Draft (Unapproved)"
                          : activeVersion.status
                      }
                    />
                    <StatusLabel
                      tone={activeVersion.source_mode === "ai_assisted" ? "ai" : "neutral"}
                      label={activeVersion.source_mode ?? "manual"}
                    />
                  </div>
                  <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
                    plan row_version v{activePlanDetail.plan.row_version}
                  </span>
                </div>

                {activeVersion.rationale ? (
                  <p className="text-[var(--color-text-secondary)]">{activeVersion.rationale}</p>
                ) : null}

                <dl className="grid grid-cols-1 gap-2 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] p-2.5 font-mono text-[11px] sm:grid-cols-2">
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Canonical Hash</dt>
                    <dd className="truncate text-[var(--color-text-primary)]">
                      {activeVersion.canonical_hash}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Dataset Version</dt>
                    <dd className="truncate text-[var(--color-text-primary)]">
                      {activeVersion.dataset_version_id}
                    </dd>
                  </div>
                  {activeVersion.objective_version_id ? (
                    <div>
                      <dt className="text-[var(--color-text-muted)]">Objective Version ID</dt>
                      <dd className="truncate text-[var(--color-text-primary)]">
                        {activeVersion.objective_version_id}
                      </dd>
                    </div>
                  ) : null}
                  {activeVersion.ai_usage_record_id ? (
                    <div>
                      <dt className="text-[var(--color-text-muted)]">AI Usage Record ID</dt>
                      <dd className="truncate text-[var(--color-text-primary)]">
                        {activeVersion.ai_usage_record_id}
                      </dd>
                    </div>
                  ) : null}
                </dl>

                <details className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] p-2.5">
                  <summary className="cursor-pointer font-semibold text-[var(--color-text-primary)]">
                    Structured Steps ({activePlanDetail.steps.length}) &amp; Methodology
                  </summary>
                  <div className="mt-2.5 space-y-2">
                    {activePlanDetail.steps.map((step) => (
                      <div
                        key={step.id}
                        className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-[var(--color-text-primary)]">
                            {step.step_order}. {step.step_key} → {step.tool_id}@{step.tool_version}
                          </span>
                          {step.depends_on_step_keys.length > 0 ? (
                            <span className="font-mono text-[10px] text-[var(--color-text-muted)]">
                              depends on: {step.depends_on_step_keys.join(", ")}
                            </span>
                          ) : null}
                        </div>
                        {step.rationale ? (
                          <p className="mt-1 text-[var(--color-text-secondary)]">{step.rationale}</p>
                        ) : null}
                        <pre className="mt-1.5 overflow-x-auto rounded bg-[var(--color-bg-surface)] p-2 font-mono text-[10px] text-[var(--color-text-secondary)]">
                          {JSON.stringify(step.parameters, null, 2)}
                        </pre>
                      </div>
                    ))}
                    {activeVersion.assumptions.length > 0 ? (
                      <div>
                        <p className="font-semibold text-[var(--color-text-primary)]">Assumptions</p>
                        <ul className="list-disc pl-5 text-[var(--color-text-secondary)]">
                          {activeVersion.assumptions.map((a) => (
                            <li key={a}>{a}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                    {activeVersion.expected_outputs.length > 0 ? (
                      <div>
                        <p className="font-semibold text-[var(--color-text-primary)]">
                          Expected Outputs
                        </p>
                        <ul className="list-disc pl-5 text-[var(--color-text-secondary)]">
                          {activeVersion.expected_outputs.map((o) => (
                            <li key={o}>{o}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}
                  </div>
                </details>

                <div className="space-y-2 border-t border-[var(--color-border-subtle)] pt-3">
                  <label
                    htmlFor="ai-plan-feedback"
                    className="block font-medium text-[var(--color-text-secondary)]"
                  >
                    Revise Plan with Human Feedback (Creates New Immutable Version)
                  </label>
                  <textarea
                    id="ai-plan-feedback"
                    rows={2}
                    value={feedback}
                    onChange={(e) => setFeedback(e.target.value)}
                    placeholder="Request additional checks, adjust methodology, or clarify scope..."
                    className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-3 py-2 text-xs text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)]"
                  />
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={
                      !feedback.trim() ||
                      !effectiveDatasetVersionId ||
                      reviseWithFeedbackMutation.isPending
                    }
                    onClick={() => reviseWithFeedbackMutation.mutate()}
                  >
                    {reviseWithFeedbackMutation.isPending
                      ? "Creating Revision..."
                      : "Save AI-Assisted Revision"}
                  </Button>
                </div>

                {submittedG1Request ? (
                  <div
                    role="status"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--color-status-success)]/40 bg-[var(--color-status-success)]/12 p-3 text-[var(--color-status-success-text)]"
                  >
                    <div className="flex items-center gap-2">
                      <CheckCircle2 aria-hidden="true" className="h-4 w-4 shrink-0" />
                      <span>
                        Gate G1 request{" "}
                        <span className="font-mono">{submittedG1Request.id.slice(0, 8)}</span>{" "}
                        submitted ({submittedG1Request.status}). Execution will queue only after
                        explicit human approval.
                      </span>
                    </div>
                    <Link href="/reviews" className={buttonClasses("secondary", "sm")}>
                      Open Review Center
                    </Link>
                  </div>
                ) : null}

                <div className="space-y-2 border-t border-[var(--color-border-subtle)] pt-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <ShieldCheck
                      aria-hidden="true"
                      className="h-4 w-4 text-[var(--color-status-warning-text)]"
                    />
                    <span className="font-semibold text-[var(--color-text-primary)]">
                      Gate G1 Human Review Handoff
                    </span>
                  </div>
                  <p className="text-[11px] text-[var(--color-text-muted)]">
                    Submitting requests review only. Approving a plan at Gate G1 in the Review
                    Center authorizes and queues durable analytical execution.
                  </p>
                  {canSubmitG1 ? (
                    <div className="flex flex-col gap-2 sm:flex-row">
                      <label htmlFor="ai-g1-rationale" className="sr-only">
                        Gate G1 submission rationale
                      </label>
                      <input
                        id="ai-g1-rationale"
                        type="text"
                        value={g1Rationale}
                        onChange={(e) => setG1Rationale(e.target.value)}
                        placeholder="Optional review note for Gate G1 reviewer"
                        className="min-w-0 flex-1 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-2.5 py-1.5 text-xs text-[var(--color-text-primary)]"
                      />
                      <Button
                        type="button"
                        variant="primary"
                        size="sm"
                        disabled={submitG1Mutation.isPending}
                        onClick={() => submitG1Mutation.mutate()}
                      >
                        {submitG1Mutation.isPending
                          ? "Submitting..."
                          : "Submit for Gate G1 Review"}
                      </Button>
                    </div>
                  ) : null}
                  <div className="flex flex-wrap gap-2 pt-1">
                    <Link href="/reviews" className={buttonClasses("secondary", "sm")}>
                      Open Review Center
                    </Link>
                    <Link
                      href={`/projects/${encodeURIComponent(projectId)}/analysis`}
                      className={buttonClasses("secondary", "sm")}
                    >
                      Open Analysis &amp; Results
                    </Link>
                    <Link
                      href={`/projects/${encodeURIComponent(projectId)}/validation`}
                      className={buttonClasses("secondary", "sm")}
                    >
                      Open Validation
                    </Link>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
