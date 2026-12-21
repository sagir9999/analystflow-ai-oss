"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import {
  ArrowRight,
  Database,
  FileSpreadsheet,
  FolderKanban,
  Plus,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { useSessionWorkspace } from "@/components/providers/app-providers";
import { Button, buttonClasses } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { ErrorState, SectionHeading } from "@/components/ui/state-views";
import { StatusLabel, type StatusTone } from "@/components/ui/status-label";
import { appConfig } from "@/config/app";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";

export interface OverviewViewProps {
  readonly showEntryHero?: boolean;
}

export function OverviewView({ showEntryHero = false }: OverviewViewProps) {
  const {
    availability,
    healthReady,
    healthError,
    me,
    meLoading,
    meError,
    workspace,
    workspaceLoading,
    workspaceError,
    hasActiveSessionAndWorkspace,
    refreshAll,
  } = useSessionWorkspace();

  const userId = me?.user_id ?? null;
  const workspaceId = workspace?.id ?? null;

  const projectsPreviewQuery = useQuery({
    queryKey: queryKeys.projects.list(userId, workspaceId, null, 20),
    queryFn: ({ signal }) => analystFlowApi.listProjects({ limit: 20, signal }),
    enabled: hasActiveSessionAndWorkspace,
  });

  const headerStatus: { tone: StatusTone; label: string } =
    availability === "foundation_ready"
      ? { tone: "info", label: "Local Foundation Ready" }
      : availability === "not_ready"
        ? { tone: "warning", label: "Foundation Not Ready" }
        : availability === "unreachable"
          ? { tone: "critical", label: "Backend Unreachable" }
          : { tone: "neutral", label: "Checking Backend" };

  const projectItems = projectsPreviewQuery.data?.items ?? [];
  const projectHasMore = projectsPreviewQuery.data?.has_more ?? false;

  const projectSummaryLabel = !hasActiveSessionAndWorkspace
    ? meError || workspaceError
      ? "Blocked"
      : "Awaiting Workspace"
    : projectsPreviewQuery.isPending
      ? "Loading"
      : projectsPreviewQuery.isError
        ? "Error"
        : `${projectItems.length}${projectHasMore ? "+" : ""} Displayed`;

  const components = healthReady?.payload.components;

  return (
    <div className="space-y-8">
      <PageHeader
        breadcrumbs={[{ label: "Workspace" }, { label: "Overview" }]}
        title={showEntryHero ? appConfig.name : "Analytical Workspace Overview"}
        description={
          showEntryHero
            ? `${appConfig.tagline} Governed analytical workspace connected to local FastAPI identity, personal workspace, and project APIs via controlled BFF routes.`
            : "Central workspace summary backed by live backend identity, personal workspace, and project contracts."
        }
        status={<StatusLabel tone={headerStatus.tone} label={headerStatus.label} />}
        actions={
          <>
            <Button variant="secondary" size="md" onClick={() => void refreshAll()}>
              <RefreshCw aria-hidden="true" className="h-4 w-4" />
              <span>Refresh Status</span>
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

      {healthError ? (
        <ErrorState
          title="Backend health check unreachable"
          message={healthError.detail}
          onRetry={() => void refreshAll()}
        />
      ) : null}

      {meError ? (
        <ErrorState
          title="Development identity resolution failed"
          message={meError.detail}
          onRetry={() => void refreshAll()}
        />
      ) : null}

      {!meError && workspaceError ? (
        <ErrorState
          title="Personal workspace check failed"
          message={workspaceError.detail}
          onRetry={() => void refreshAll()}
        />
      ) : null}

      <section aria-labelledby="overview-areas-heading" className="space-y-4">
        <SectionHeading
          id="overview-areas-heading"
          title="Workspace Summary Areas"
          description="Projects reflects live GET /api/v1/projects responses without estimating unpaginated totals; Governance, Datasets, and Reports remain unavailable until later phases."
        />

        <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
          {/* Live Projects Summary Card */}
          <Card className="flex flex-col justify-between">
            <div>
              <CardHeader className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span
                    aria-hidden="true"
                    className="flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--color-accent-primary)]/35 bg-[var(--color-accent-primary)]/15 text-[var(--color-accent-primary)]"
                  >
                    <FolderKanban className="h-4 w-4" />
                  </span>
                  <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
                    Projects
                  </h3>
                </div>
                <StatusLabel
                  tone={hasActiveSessionAndWorkspace && !projectsPreviewQuery.isError ? "info" : "warning"}
                  label={projectSummaryLabel}
                />
              </CardHeader>

              <CardContent className="space-y-3">
                {!hasActiveSessionAndWorkspace ? (
                  <p className="text-sm text-[var(--color-text-secondary)]">
                    {meLoading || workspaceLoading
                      ? "Resolving development user and personal workspace ownership..."
                      : "Active user and personal workspace required before loading projects."}
                  </p>
                ) : projectsPreviewQuery.isPending ? (
                  <p className="text-sm text-[var(--color-text-secondary)]">
                    Loading workspace projects from backend...
                  </p>
                ) : projectsPreviewQuery.isError ? (
                  <p className="text-sm text-[var(--color-status-critical-text)]">
                    {projectsPreviewQuery.error instanceof ApiClientError
                      ? projectsPreviewQuery.error.detail
                      : "Failed to load projects."}
                  </p>
                ) : projectItems.length === 0 ? (
                  <p className="text-sm text-[var(--color-text-secondary)]">
                    No persisted projects in this personal workspace yet.
                  </p>
                ) : (
                  <div className="space-y-2">
                    <p className="text-xs text-[var(--color-text-secondary)]">
                      Displayed projects: <strong>{projectItems.length}</strong>{" "}
                      {projectHasMore
                        ? "(additional pages available in Projects)"
                        : "(all loaded from current workspace)"}
                    </p>
                    <ul className="space-y-1.5 text-xs">
                      {projectItems.slice(0, 3).map((proj) => (
                        <li
                          key={proj.id}
                          className="flex items-center justify-between gap-2 rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-2.5 py-1.5"
                        >
                          <Link
                            href={`/projects/${encodeURIComponent(proj.id)}/analyst`}
                            className="truncate font-medium text-[var(--color-text-primary)] hover:underline"
                          >
                            {proj.name}
                          </Link>
                          <span className="shrink-0 font-mono text-[var(--color-text-muted)]">
                            {proj.domain}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </CardContent>
            </div>

            <CardFooter className="flex items-center justify-between gap-2">
              <span className="text-[var(--color-text-muted)]">
                Source: BFF /api/v1/projects
              </span>
              <Link
                href="/projects"
                className="inline-flex items-center gap-1.5 font-medium text-[#C7D2FE] hover:text-[var(--color-text-primary)]"
              >
                <span>Manage Projects</span>
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Link>
            </CardFooter>
          </Card>

          {/* Review Center (Not Connected Yet) */}
          <Card className="flex flex-col justify-between">
            <div>
              <CardHeader className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span
                    aria-hidden="true"
                    className="flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--color-accent-primary)]/35 bg-[var(--color-accent-primary)]/15 text-[var(--color-accent-primary)]"
                  >
                    <ShieldCheck className="h-4 w-4" />
                  </span>
                  <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
                    Review Center (Gates G1–G4)
                  </h3>
                </div>
                <StatusLabel tone="neutral" label="Not connected" />
              </CardHeader>

              <CardContent className="space-y-3">
                <p className="text-sm text-[var(--color-text-secondary)]">
                  Mandatory human approval checkpoints across analytical plans, preparation
                  proposals, validation, and publication.
                </p>
                <p className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-xs text-[var(--color-text-muted)]">
                  Governance workflow endpoints scheduled for Phase 5.
                </p>
              </CardContent>
            </div>

            <CardFooter className="flex items-center justify-between gap-2">
              <span className="text-[var(--color-text-muted)]">Live data: Unavailable</span>
              <Link
                href="/reviews"
                className="inline-flex items-center gap-1.5 font-medium text-[#C7D2FE] hover:text-[var(--color-text-primary)]"
              >
                <span>View Review Shell</span>
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Link>
            </CardFooter>
          </Card>

          {/* Datasets & Lineage (Not Connected Yet) */}
          <Card className="flex flex-col justify-between">
            <div>
              <CardHeader className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span
                    aria-hidden="true"
                    className="flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--color-accent-primary)]/35 bg-[var(--color-accent-primary)]/15 text-[var(--color-accent-primary)]"
                  >
                    <Database className="h-4 w-4" />
                  </span>
                  <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
                    Datasets & Lineage
                  </h3>
                </div>
                <StatusLabel tone="neutral" label="Not connected" />
              </CardHeader>

              <CardContent className="space-y-3">
                <p className="text-sm text-[var(--color-text-secondary)]">
                  Immutable original workbook preservation (V0), XLSX sheet selection, tabular
                  profiling, and V1+ lineage.
                </p>
                <p className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-xs text-[var(--color-text-muted)]">
                  Dataset ingestion and profiling scheduled for Phase 4.
                </p>
              </CardContent>
            </div>

            <CardFooter className="flex items-center justify-between gap-2">
              <span className="text-[var(--color-text-muted)]">Live data: Unavailable</span>
              <Link
                href="/projects"
                className="inline-flex items-center gap-1.5 font-medium text-[#C7D2FE] hover:text-[var(--color-text-primary)]"
              >
                <span>Open Projects</span>
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Link>
            </CardFooter>
          </Card>

          {/* Reports & Passports (Not Connected Yet) */}
          <Card className="flex flex-col justify-between">
            <div>
              <CardHeader className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span
                    aria-hidden="true"
                    className="flex h-9 w-9 items-center justify-center rounded-lg border border-[var(--color-accent-primary)]/35 bg-[var(--color-accent-primary)]/15 text-[var(--color-accent-primary)]"
                  >
                    <FileSpreadsheet className="h-4 w-4" />
                  </span>
                  <h3 className="text-base font-semibold text-[var(--color-text-primary)]">
                    Reports & Passports
                  </h3>
                </div>
                <StatusLabel tone="neutral" label="Not connected" />
              </CardHeader>

              <CardContent className="space-y-3">
                <p className="text-sm text-[var(--color-text-secondary)]">
                  Evidence-linked analytical deliverables and tamper-evident Analysis Passport
                  provenance records.
                </p>
                <p className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-xs text-[var(--color-text-muted)]">
                  Report staging and Gate G4 publication scheduled for Phase 7.
                </p>
              </CardContent>
            </div>

            <CardFooter className="flex items-center justify-between gap-2">
              <span className="text-[var(--color-text-muted)]">Live data: Unavailable</span>
              <Link
                href="/reports"
                className="inline-flex items-center gap-1.5 font-medium text-[#C7D2FE] hover:text-[var(--color-text-primary)]"
              >
                <span>View Reports Shell</span>
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Link>
            </CardFooter>
          </Card>
        </div>
      </section>

      <section aria-labelledby="overview-boundary-heading">
        <Card elevated>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2
                  id="overview-boundary-heading"
                  className="text-base font-semibold text-[var(--color-text-primary)]"
                >
                  Backend Availability & Identity Context
                </h2>
                <p className="text-sm text-[var(--color-text-secondary)]">
                  Live readiness from <code>/api/bff/health/ready</code>: full product capabilities
                  (analytical worker, hosted auth, AI provider) remain explicitly unready.
                </p>
              </div>
              <StatusLabel
                tone={healthReady?.payload.full_product_ready ? "success" : "info"}
                label={
                  healthReady
                    ? `Full Product: ${healthReady.payload.full_product_ready ? "Ready" : "Not Ready"}`
                    : "Readiness Unknown"
                }
              />
            </div>

            {components ? (
              <dl className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
                <div className="min-w-0 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
                  <dt className="text-[var(--color-text-muted)]">Database / Migrations</dt>
                  <dd className="mt-0.5 break-words font-mono text-[var(--color-text-primary)]">
                    {components.database} / {components.migrations}
                  </dd>
                </div>
                <div className="min-w-0 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
                  <dt className="text-[var(--color-text-muted)]">Identity / Workspace</dt>
                  <dd className="mt-0.5 break-words font-mono text-[var(--color-text-primary)]">
                    {components.auth} / {components.workspace}
                  </dd>
                </div>
                <div className="min-w-0 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
                  <dt className="text-[var(--color-text-muted)]">Hosted Auth / Worker</dt>
                  <dd className="mt-0.5 break-words font-mono text-[var(--color-text-secondary)]">
                    {components.hosted_auth} / {components.worker}
                  </dd>
                </div>
                <div className="min-w-0 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5">
                  <dt className="text-[var(--color-text-muted)]">AI Provider</dt>
                  <dd className="mt-0.5 break-words font-mono text-[var(--color-text-secondary)]">
                    {components.ai_provider}
                  </dd>
                </div>
              </dl>
            ) : null}
          </CardContent>
        </Card>
      </section>
    </div>
  );
}
