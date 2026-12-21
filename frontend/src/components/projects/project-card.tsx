import Link from "next/link";
import { ArrowRight, Layers } from "lucide-react";
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card";
import { StatusLabel } from "@/components/ui/status-label";
import { getProjectDomainLabel, type ProjectRecord } from "@/types/project";

export interface ProjectCardProps {
  readonly project: ProjectRecord;
}

function formatIsoDate(iso: string): string {
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return iso;
  return new Date(parsed).toISOString().slice(0, 10);
}

/**
 * Typed card rendering persisted Core MVP backend project fields.
 */
export function ProjectCard({ project }: ProjectCardProps) {
  const statusTone = project.status === "active" ? "success" : "info";
  const statusText = project.status === "active" ? "Active" : "Draft";

  return (
    <Card className="flex flex-col justify-between">
      <div>
        <CardHeader className="flex items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <h3 className="truncate text-base font-semibold text-[var(--color-text-primary)]">
              {project.name}
            </h3>
            <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--color-text-muted)]">
              <span className="inline-flex items-center gap-1">
                <Layers aria-hidden="true" className="h-3.5 w-3.5" />
                <span>{getProjectDomainLabel(project.domain)}</span>
              </span>
              <span aria-hidden="true">•</span>
              <span className="font-mono">v{project.row_version}</span>
            </div>
          </div>
          <StatusLabel tone={statusTone} label={statusText} />
        </CardHeader>

        <CardContent className="space-y-2.5">
          <div>
            <p className="text-xs font-medium tracking-wide text-[var(--color-text-muted)] uppercase">
              Business Objective
            </p>
            <p className="mt-1 line-clamp-2 text-sm text-[var(--color-text-secondary)]">
              {project.business_objective}
            </p>
          </div>
          {project.description ? (
            <p className="line-clamp-2 text-xs text-[var(--color-text-muted)]">
              {project.description}
            </p>
          ) : null}
        </CardContent>
      </div>

      <CardFooter className="flex items-center justify-between gap-2 text-xs">
        <span className="text-[var(--color-text-muted)]">
          Updated {formatIsoDate(project.updated_at)}
        </span>
        <Link
          href={`/projects/${encodeURIComponent(project.id)}/analyst`}
          className="inline-flex items-center gap-1.5 font-medium text-[#C7D2FE] hover:text-[var(--color-text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
        >
          <span>Open Workspace</span>
          <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
        </Link>
      </CardFooter>
    </Card>
  );
}
