"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { G2ApprovalPanel } from "@/components/preprocessing/g2-approval-panel";
import { useSessionWorkspace } from "@/components/providers/app-providers";
import { buttonClasses } from "@/components/ui/button";
import { EmptyState, ErrorState, LoadingState, UnavailableState } from "@/components/ui/state-views";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";

/**
 * Live Gate G2 approval queue inside `/reviews` strictly scoped to the active workspace.
 */
export function LiveReviewCenter() {
  const { me, workspace, meLoading, workspaceLoading, hasActiveSessionAndWorkspace } =
    useSessionWorkspace();
  const userId = me?.user_id ?? null;
  const workspaceId = workspace?.id ?? null;

  const approvalsQuery = useQuery({
    queryKey: queryKeys.approvalRequests.list(userId, workspaceId),
    queryFn: ({ signal }) => analystFlowApi.listApprovalRequests(signal),
    enabled: hasActiveSessionAndWorkspace,
  });

  if (meLoading || workspaceLoading || (hasActiveSessionAndWorkspace && approvalsQuery.isPending)) {
    return (
      <LoadingState
        label="Loading Gate G2 approval queue"
        detail="Retrieving workspace-owned approval requests."
      />
    );
  }

  if (!hasActiveSessionAndWorkspace) {
    return (
      <UnavailableState
        badgeLabel="Unavailable"
        title="Active workspace identity required"
        description="Provision local development identity and workspace to inspect Gate G2 approval requests."
      />
    );
  }

  if (approvalsQuery.isError) {
    return (
      <ErrorState
        title="Unable to load Gate G2 approval queue"
        message={
          approvalsQuery.error instanceof ApiClientError
            ? approvalsQuery.error.detail
            : "Failed to retrieve approval requests."
        }
        onRetry={() => void approvalsQuery.refetch()}
      />
    );
  }

  const items = approvalsQuery.data?.items ?? [];
  if (items.length === 0) {
    return (
      <EmptyState
        badgeLabel="Queue Empty"
        title="No Gate G2 approval requests yet"
        description="Submit a material preprocessing recipe from a project's Workflow section to initiate Gate G2 review."
        action={
          <Link href="/projects" className={buttonClasses("secondary", "sm")}>
            Browse Projects
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-4">
      {items.map((req) => (
        <div key={req.id} className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--color-text-muted)]">
            <span>
              Gate {req.gate} · Project <code className="font-mono">{req.project_id.slice(0, 8)}</code>{" "}
              · Target <code className="font-mono">{req.target_id.slice(0, 8)}</code>
            </span>
            <Link
              href={`/projects/${encodeURIComponent(req.project_id)}/${req.gate === "G1" ? "analysis" : "workflow"}`}
              className="underline hover:text-[var(--color-text-primary)]"
            >
              {req.gate === "G1"
                ? "Open in Analytical Workspace"
                : "Open in Preprocessing Workspace"}
            </Link>
          </div>
          <G2ApprovalPanel userId={userId} workspaceId={workspaceId} approvalRequest={req} />
        </div>
      ))}
    </div>
  );
}
