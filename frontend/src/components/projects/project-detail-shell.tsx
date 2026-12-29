"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { AiAnalystWorkspace } from "@/components/ai/ai-analyst-workspace";
import { AnalyticalWorkspace } from "@/components/analytical/analytical-workspace";
import { ValidationWorkspace } from "@/components/analytical/validation-workspace";
import { DatasetWorkspace } from "@/components/datasets/dataset-workspace";
import { PreprocessingWorkspace } from "@/components/preprocessing/preprocessing-workspace";
import { ProjectDeletePanel } from "@/components/projects/project-delete-panel";
import { ProjectEditForm } from "@/components/projects/project-edit-form";
import { useSessionWorkspace } from "@/components/providers/app-providers";
import { buttonClasses } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  UnavailableState,
} from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { ProjectDeleteResponse } from "@/types/api";
import {
  getProjectDomainLabel,
  PROJECT_SECTIONS,
  type BackendViewState,
  type ProjectRecord,
  type ProjectSectionSlug,
} from "@/types/project";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface ProjectDetailShellProps {
  readonly projectId: string;
  readonly activeSection: ProjectSectionSlug;
  readonly viewState?: BackendViewState | "not-found";
  readonly project?: ProjectRecord | null;
  readonly errorMessage?: string;
  readonly onRetry?: () => void;
  readonly onReloadLatest?: () => Promise<unknown>;
  readonly onProjectDeleted?: (outcome: ProjectDeleteResponse) => void;
  readonly userId?: string | null;
  readonly workspaceId?: string | null;
}

/**
 * Pure presentation shell for project details, 7 section navigation tabs, metadata editor,
 * and controlled project deletion controls (FR-PRJ-009).
 */
export function ProjectDetailShell({
  projectId,
  activeSection,
  viewState = "not-connected",
  project = null,
  errorMessage,
  onRetry,
  onReloadLatest,
  onProjectDeleted,
  userId = null,
  workspaceId = null,
}: ProjectDetailShellProps) {
  const sectionMeta =
    PROJECT_SECTIONS.find((item) => item.slug === activeSection) ?? PROJECT_SECTIONS[0]!;

  const backToProjectsAction = (
    <Link href="/projects" className={buttonClasses("secondary", "sm")}>
      <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
      <span>All Projects</span>
    </Link>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={[
          { label: "Overview", href: "/overview" },
          { label: "Projects", href: "/projects" },
          { label: project ? project.name : "Project Workspace" },
          { label: sectionMeta.label },
        ]}
        title={project ? project.name : "Project Workspace"}
        description={
          project
            ? project.business_objective
            : "Governed project container supporting AI Analyst, Dataset, Analysis, Workflow, Validation, Insights, and History sections."
        }
        status={
          project ? (
            <StatusLabel
              tone={project.status === "active" ? "success" : "info"}
              label={project.status === "active" ? "Active" : "Draft"}
            />
          ) : viewState === "not-found" ? (
            <StatusLabel tone="neutral" label="Not found" />
          ) : viewState === "loading" ? (
            <StatusLabel tone="neutral" label="Loading" />
          ) : viewState === "error" ? (
            <StatusLabel tone="critical" label="Error" />
          ) : (
            <StatusLabel tone="warning" label="Unavailable" />
          )
        }
        actions={backToProjectsAction}
      />

      <nav aria-label="Project sections" className="border-b border-[var(--color-border-subtle)]">
        <ul className="flex flex-wrap gap-1.5 pb-2">
          {PROJECT_SECTIONS.map((section) => {
            const isActive = section.slug === activeSection;
            return (
              <li key={section.slug}>
                <Link
                  href={`/projects/${encodeURIComponent(projectId)}/${section.slug}`}
                  aria-current={isActive ? "page" : undefined}
                  className={`inline-flex items-center rounded-lg px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                    isActive
                      ? "border border-[var(--color-accent-primary)]/45 bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                      : "border border-transparent text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)] hover:text-[var(--color-text-primary)]"
                  }`}
                >
                  {section.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      {viewState === "loading" ? (
        <LoadingState
          label="Loading project workspace"
          detail="Awaiting authoritative GET /api/v1/projects/{id} response."
        />
      ) : null}

      {viewState === "not-found" ? (
        <EmptyState
          badgeLabel="Not found"
          title="Project was not found or is inaccessible"
          description="The requested project identifier does not match an accessible resource in your current personal workspace."
          action={backToProjectsAction}
        />
      ) : null}

      {viewState === "error" ? (
        <ErrorState
          title="Failed to retrieve project workspace"
          message={errorMessage ?? "Unable to load project data from the backend."}
          onRetry={onRetry}
        />
      ) : null}

      {viewState === "not-connected" ? (
        <UnavailableState
          badgeLabel="Unavailable"
          title={`${sectionMeta.label} requires active workspace identity`}
          description="Ensure development identity and personal workspace are active before retrieving project details."
          action={backToProjectsAction}
        />
      ) : null}

      {viewState === "populated" && project ? (
        <div className="space-y-6">
          {activeSection === "analyst" ? (
            <div className="space-y-6">
              <dl className="grid grid-cols-1 gap-3 rounded-xl border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-4 py-3 text-xs sm:grid-cols-3">
                <div>
                  <dt className="text-[var(--color-text-muted)]">Lifecycle State</dt>
                  <dd className="font-mono text-[var(--color-text-primary)]">{project.status}</dd>
                </div>
                <div>
                  <dt className="text-[var(--color-text-muted)]">Row Version</dt>
                  <dd className="font-mono text-[var(--color-text-primary)]">
                    v{project.row_version}
                  </dd>
                </div>
                <div>
                  <dt className="text-[var(--color-text-muted)]">Last Updated (UTC)</dt>
                  <dd className="font-mono text-[var(--color-text-primary)]">
                    {project.updated_at}
                  </dd>
                </div>
              </dl>
              <AiAnalystWorkspace
                projectId={project.id}
                userId={userId}
                workspaceId={workspaceId}
              />
            </div>
          ) : activeSection === "dataset" ? (
            <DatasetWorkspace
              projectId={project.id}
              userId={userId}
              workspaceId={workspaceId}
            />
          ) : activeSection === "workflow" ? (
            <PreprocessingWorkspace
              projectId={project.id}
              userId={userId}
              workspaceId={workspaceId}
            />
          ) : activeSection === "analysis" ? (
            <AnalyticalWorkspace
              projectId={project.id}
              userId={userId}
              workspaceId={workspaceId}
            />
          ) : activeSection === "validation" ? (
            <ValidationWorkspace
              projectId={project.id}
              userId={userId}
              workspaceId={workspaceId}
            />
          ) : (
            <Card>
              <CardHeader className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold text-[var(--color-text-primary)]">
                    {sectionMeta.label}
                  </h2>
                  <p className="text-xs text-[var(--color-text-secondary)]">{sectionMeta.summary}</p>
                </div>
                <div className="flex items-center gap-2">
                  <StatusLabel tone="neutral" label={getProjectDomainLabel(project.domain)} />
                  <StatusLabel tone="warning" label="Section Workflow Pending (Phases 4–7)" />
                </div>
              </CardHeader>
              <CardContent className="space-y-3 text-sm text-[var(--color-text-secondary)]">
                {project.description ? (
                  <p>{project.description}</p>
                ) : (
                  <p className="text-xs text-[var(--color-text-muted)]">
                    No optional description recorded on this project.
                  </p>
                )}
                <dl className="grid grid-cols-1 gap-3 border-t border-[var(--color-border-subtle)] pt-3 text-xs sm:grid-cols-3">
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Lifecycle State</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">{project.status}</dd>
                  </div>
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Row Version</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      v{project.row_version}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--color-text-muted)]">Last Updated (UTC)</dt>
                    <dd className="font-mono text-[var(--color-text-primary)]">
                      {project.updated_at}
                    </dd>
                  </div>
                </dl>
                <p className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-xs text-[var(--color-text-muted)]">
                  Deterministic analytical runs, validation checks, and AI planning within{" "}
                  <strong>{sectionMeta.label}</strong> are intentionally unimplemented until Phases
                  4.7–7.
                </p>
              </CardContent>
            </Card>
          )}

          <ProjectEditForm
            key={project.id}
            project={project}
            userId={userId}
            workspaceId={workspaceId}
            onReloadLatest={onReloadLatest}
          />

          <ProjectDeletePanel
            key={`delete-${project.id}-${project.row_version}`}
            project={project}
            userId={userId}
            workspaceId={workspaceId}
            onReloadLatest={onReloadLatest}
            onDeleted={onProjectDeleted}
          />
        </div>
      ) : null}
    </div>
  );
}

/**
 * Live TanStack Query wrapper binding `/projects/[id]/[[...section]]` to GET/PATCH backend contracts.
 */
export function LiveProjectDetailContainer({
  projectId,
  activeSection,
  invalidSection = false,
}: {
  readonly projectId: string;
  readonly activeSection: ProjectSectionSlug;
  readonly invalidSection?: boolean;
}) {
  const router = useRouter();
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

  const isValidUuid = UUID_PATTERN.test(projectId);
  const userId = me?.user_id ?? null;
  const workspaceId = workspace?.id ?? null;

  const projectQuery = useQuery({
    queryKey: queryKeys.projects.detail(userId, workspaceId, projectId),
    queryFn: ({ signal }) => analystFlowApi.getProject(projectId, signal),
    enabled: isValidUuid && !invalidSection && hasActiveSessionAndWorkspace,
  });

  if (!isValidUuid || invalidSection) {
    return (
      <ProjectDetailShell
        projectId={projectId}
        activeSection={activeSection}
        viewState="not-found"
      />
    );
  }

  let viewState: BackendViewState | "not-found" = "loading";
  let errMsg: string | undefined;

  if (meLoading || workspaceLoading) {
    viewState = "loading";
  } else if (meError) {
    viewState = "error";
    errMsg = meError.detail;
  } else if (workspaceError) {
    viewState = "error";
    errMsg = workspaceError.detail;
  } else if (!hasActiveSessionAndWorkspace) {
    viewState = "not-connected";
  } else if (projectQuery.isPending) {
    viewState = "loading";
  } else if (projectQuery.isError) {
    const err = projectQuery.error;
    if (err instanceof ApiClientError && (err.status === 404 || err.status === 422)) {
      viewState = "not-found";
    } else {
      viewState = "error";
      errMsg = err instanceof ApiClientError ? err.detail : "Unable to retrieve project details.";
    }
  } else {
    viewState = "populated";
  }

  return (
    <ProjectDetailShell
      projectId={projectId}
      activeSection={activeSection}
      viewState={viewState}
      project={projectQuery.data ?? null}
      errorMessage={errMsg}
      userId={userId}
      workspaceId={workspaceId}
      onReloadLatest={() => projectQuery.refetch()}
      onProjectDeleted={(outcome) => {
        if (outcome.cleanup_status === "pending_reconciliation") {
          return;
        }
        router.push("/projects");
      }}
      onRetry={() => {
        void refreshAll();
        void projectQuery.refetch();
      }}
    />
  );
}
