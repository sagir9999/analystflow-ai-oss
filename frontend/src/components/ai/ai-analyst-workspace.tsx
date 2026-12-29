"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { ShieldAlert } from "lucide-react";
import { useState } from "react";
import { AiPlanGenerator } from "@/components/ai/ai-plan-generator";
import { AiUsageBudgetCard } from "@/components/ai/ai-usage-budget-card";
import { ConversationPanel } from "@/components/ai/conversation-panel";
import { WorkflowControlPanel } from "@/components/ai/workflow-control-panel";
import { buttonClasses } from "@/components/ui/button";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { WorkflowRecord } from "@/types/preprocessing";

export interface AiAnalystWorkspaceProps {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
}

export function AiAnalystWorkspace({
  projectId,
  userId,
  workspaceId,
}: AiAnalystWorkspaceProps) {
  const queryClient = useQueryClient();
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const [selectedDatasetVersionId, setSelectedDatasetVersionId] = useState<string | null>(null);
  const [activePlanVersionId, setActivePlanVersionId] = useState<string | null>(null);

  const workflowsQuery = useQuery({
    queryKey: queryKeys.workflows.list(userId, workspaceId, projectId, null, 50),
    queryFn: ({ signal }) => analystFlowApi.listProjectWorkflows(projectId, { limit: 50, signal }),
    enabled: Boolean(userId && workspaceId && projectId),
  });

  const workflows = workflowsQuery.data?.items ?? [];
  const selectedWorkflow: WorkflowRecord | null =
    (selectedWorkflowId ? workflows.find((w) => w.id === selectedWorkflowId) : null) ??
    workflows[0] ??
    null;

  const invalidateUsageAndBudgets = () => {
    if (workspaceId) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.budgets.all });
      void queryClient.invalidateQueries({ queryKey: queryKeys.usage.all });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] p-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
              AI Analyst Workspace
            </h2>
            <StatusLabel tone="ai" label="Mock Provider (Offline)" />
            <StatusLabel tone="warning" label="Human Gate G1 Required" />
          </div>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Conversation → Business objective → Dataset/version → AI-assisted draft plan →
            Clarification or revision → Explicit human Gate G1 approval → Governed execution →
            Results and validation.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label
            htmlFor="analyst-workflow-select"
            className="text-xs text-[var(--color-text-secondary)]"
          >
            Workflow
          </label>
          <select
            id="analyst-workflow-select"
            value={selectedWorkflow?.id ?? ""}
            onChange={(e) => setSelectedWorkflowId(e.target.value || null)}
            className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-1.5 text-xs text-[var(--color-text-primary)]"
          >
            {workflows.length === 0 ? (
              <option value="">No workflow yet</option>
            ) : (
              workflows.map((wf) => (
                <option key={wf.id} value={wf.id}>
                  {wf.id.slice(0, 8)} — {wf.stage} ({wf.status}, v{wf.row_version})
                </option>
              ))
            )}
          </select>
        </div>
      </div>

      <div
        role="note"
        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-4 py-2.5 text-xs text-[var(--color-text-secondary)]"
      >
        <div className="flex items-center gap-2">
          <ShieldAlert
            aria-hidden="true"
            className="h-4 w-4 shrink-0 text-[var(--color-status-warning-text)]"
          />
          <span>
            No live AI calls, zero autonomous execution, and zero AI self-approval. Only the 24
            Core MVP tools are eligible for draft planning; 32 Conditional V1 tools remain disabled.
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            href={`/projects/${encodeURIComponent(projectId)}/dataset`}
            className={buttonClasses("ghost", "sm")}
          >
            Open Dataset
          </Link>
          <Link
            href={`/projects/${encodeURIComponent(projectId)}/analysis`}
            className={buttonClasses("ghost", "sm")}
          >
            Open Analysis
          </Link>
          <Link href="/reviews" className={buttonClasses("ghost", "sm")}>
            Review Center
          </Link>
          <Link
            href={`/projects/${encodeURIComponent(projectId)}/validation`}
            className={buttonClasses("ghost", "sm")}
          >
            Open Validation
          </Link>
        </div>
      </div>

      <AiPlanGenerator
        projectId={projectId}
        userId={userId}
        workspaceId={workspaceId}
        selectedWorkflow={selectedWorkflow}
        selectedDatasetVersionId={selectedDatasetVersionId}
        onSelectDatasetVersionId={setSelectedDatasetVersionId}
        onWorkflowCreated={(wf) => setSelectedWorkflowId(wf.id)}
        onActivePlanVersionChange={setActivePlanVersionId}
        onUsageUpdated={invalidateUsageAndBudgets}
      />

      <ConversationPanel
        projectId={projectId}
        userId={userId}
        workspaceId={workspaceId}
        selectedWorkflowId={selectedWorkflow?.id ?? null}
        onUsageUpdated={invalidateUsageAndBudgets}
      />

      <WorkflowControlPanel
        userId={userId}
        workspaceId={workspaceId}
        projectId={projectId}
        workflow={selectedWorkflow}
        selectedDatasetVersionId={selectedDatasetVersionId}
        activePlanVersionId={activePlanVersionId}
        onWorkflowMutated={() => void workflowsQuery.refetch()}
      />

      <AiUsageBudgetCard
        workspaceId={workspaceId}
        projectId={projectId}
        userId={userId}
        selectedWorkflowId={selectedWorkflow?.id ?? null}
      />
    </div>
  );
}
