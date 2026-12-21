"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ChevronLeft, ChevronRight, Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { ProjectList } from "@/components/projects/project-list";
import { useSessionWorkspace } from "@/components/providers/app-providers";
import { Button, buttonClasses } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { BackendViewState } from "@/types/project";

const PAGE_LIMIT = 20;

export default function ProjectsPage() {
  const {
    me,
    meLoading,
    meError,
    workspace,
    workspaceLoading,
    workspaceError,
    hasActiveSessionAndWorkspace,
    refreshAll,
  } = useSessionWorkspace();

  const [cursorHistory, setCursorHistory] = useState<readonly (string | null)[]>([null]);
  const currentCursor = cursorHistory[cursorHistory.length - 1] ?? null;

  const userId = me?.user_id ?? null;
  const workspaceId = workspace?.id ?? null;

  const projectsQuery = useQuery({
    queryKey: queryKeys.projects.list(userId, workspaceId, currentCursor, PAGE_LIMIT),
    queryFn: ({ signal }) =>
      analystFlowApi.listProjects({ cursor: currentCursor, limit: PAGE_LIMIT, signal }),
    enabled: hasActiveSessionAndWorkspace,
  });

  const resolvedViewState: BackendViewState = (() => {
    if (meLoading || workspaceLoading) return "loading";
    if (meError || workspaceError) return "error";
    if (!hasActiveSessionAndWorkspace) return "not-connected";
    if (projectsQuery.isPending) return "loading";
    if (projectsQuery.isError) return "error";
    const count = projectsQuery.data?.items.length ?? 0;
    return count === 0 ? "empty" : "populated";
  })();

  const errorMessage = (() => {
    if (meError) return meError.detail;
    if (workspaceError) return workspaceError.detail;
    if (projectsQuery.error instanceof ApiClientError) return projectsQuery.error.detail;
    if (!hasActiveSessionAndWorkspace && workspace && workspace.status !== "active") {
      return `Personal workspace '${workspace.name}' is ${workspace.status}; project operations are blocked.`;
    }
    return undefined;
  })();

  const items = projectsQuery.data?.items ?? [];
  const nextCursor = projectsQuery.data?.cursor ?? null;
  const hasMore = projectsQuery.data?.has_more ?? false;

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={[{ label: "Overview", href: "/overview" }, { label: "Projects" }]}
        title="Projects"
        description={
          workspace
            ? `Analytical projects scoped strictly to personal workspace "${workspace.name}".`
            : "Scoped analytical project containers backed by personal workspace ownership in FastAPI."
        }
        status={
          <StatusLabel
            tone={hasActiveSessionAndWorkspace && !projectsQuery.isError ? "info" : "warning"}
            label={
              hasActiveSessionAndWorkspace
                ? workspace?.status === "active"
                  ? "Workspace Active"
                  : "Workspace Restricted"
                : "Unavailable"
            }
          />
        }
        actions={
          <>
            <Button
              variant="secondary"
              size="md"
              onClick={() => void refreshAll()}
            >
              <RefreshCw aria-hidden="true" className="h-4 w-4" />
              <span>Refresh</span>
            </Button>
            {hasActiveSessionAndWorkspace ? (
              <Link href="/projects/new" className={buttonClasses("primary", "md")}>
                <Plus aria-hidden="true" className="h-4 w-4" />
                <span>New Project</span>
              </Link>
            ) : null}
          </>
        }
      />

      <ProjectList
        viewState={resolvedViewState}
        projects={items}
        errorTitle={
          meError
            ? "Identity authorization failure"
            : workspaceError
              ? "Workspace resolution failed"
              : "Unable to load projects"
        }
        errorMessage={errorMessage}
        canCreate={hasActiveSessionAndWorkspace}
        onRetry={() => void refreshAll()}
      />

      {hasActiveSessionAndWorkspace && (cursorHistory.length > 1 || hasMore) ? (
        <nav
          aria-label="Project list pagination"
          className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--color-border-subtle)] pt-4 text-xs"
        >
          <span className="text-[var(--color-text-muted)]">
            Page {cursorHistory.length} • Displayed projects: {items.length}
            {hasMore ? " (more available)" : ""}
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={cursorHistory.length <= 1 || projectsQuery.isFetching}
              onClick={() => setCursorHistory((prev) => prev.slice(0, -1))}
            >
              <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Previous Page</span>
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={!hasMore || !nextCursor || projectsQuery.isFetching}
              onClick={() => {
                if (nextCursor) {
                  setCursorHistory((prev) => [...prev, nextCursor]);
                }
              }}
            >
              <span>Next Page</span>
              <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          </div>
        </nav>
      ) : null}
    </div>
  );
}
