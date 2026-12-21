import Link from "next/link";
import { Plus } from "lucide-react";
import { ProjectCard } from "@/components/projects/project-card";
import { buttonClasses } from "@/components/ui/button";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  UnavailableState,
} from "@/components/ui/state-views";
import type { BackendViewState, ProjectRecord } from "@/types/project";

export interface ProjectListProps {
  readonly viewState?: BackendViewState;
  readonly projects?: readonly ProjectRecord[];
  readonly errorTitle?: string;
  readonly errorMessage?: string;
  readonly onRetry?: () => void;
  readonly canCreate?: boolean;
}

/**
 * Reusable project listing layout supporting loading, empty, error, unavailable, and populated states.
 */
export function ProjectList({
  viewState = "not-connected",
  projects = [],
  errorTitle = "Unable to load projects",
  errorMessage,
  onRetry,
  canCreate = true,
}: ProjectListProps) {
  const newProjectAction = canCreate ? (
    <Link href="/projects/new" className={buttonClasses("primary", "sm")}>
      <Plus aria-hidden="true" className="h-3.5 w-3.5" />
      <span>New Project</span>
    </Link>
  ) : undefined;

  if (viewState === "loading") {
    return (
      <LoadingState
        label="Loading projects from workspace"
        detail="Awaiting GET /api/v1/projects response."
      />
    );
  }

  if (viewState === "error") {
    return (
      <ErrorState
        title={errorTitle}
        message={errorMessage ?? "Backend project request failed."}
        onRetry={onRetry}
      />
    );
  }

  if (viewState === "not-connected") {
    return (
      <UnavailableState
        badgeLabel="Unavailable"
        title="Active workspace session required"
        description="Backend identity and an active personal workspace are required before projects can be loaded."
        action={newProjectAction}
      />
    );
  }

  if (projects.length === 0 || viewState === "empty") {
    return (
      <EmptyState
        badgeLabel="No projects"
        title="No analytical projects in this workspace"
        description="Create a project with a name, analytical domain, and structured business objective to start a governed workflow."
        action={newProjectAction}
      />
    );
  }

  return (
    <div aria-label="Project list" className="grid grid-cols-1 gap-5 md:grid-cols-2">
      {projects.map((project) => (
        <ProjectCard key={project.id} project={project} />
      ))}
    </div>
  );
}
