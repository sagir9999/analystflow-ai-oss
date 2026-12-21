import {
  LiveProjectDetailContainer,
  ProjectDetailShell,
} from "@/components/projects/project-detail-shell";
import { isValidProjectSectionSlug, type ProjectSectionSlug } from "@/types/project";

interface ProjectDetailPageProps {
  readonly params: Promise<{
    id: string;
    section?: string[];
  }>;
}

export default async function ProjectDetailPage({ params }: ProjectDetailPageProps) {
  const { id, section } = await params;
  const requestedSection = section?.[0] ?? "analyst";
  const isSingleValidSection =
    (!section || section.length <= 1) && isValidProjectSectionSlug(requestedSection);

  const activeSection: ProjectSectionSlug = isSingleValidSection ? requestedSection : "analyst";

  if (!isSingleValidSection) {
    return (
      <ProjectDetailShell
        projectId={id}
        activeSection={activeSection}
        viewState="not-found"
      />
    );
  }

  return (
    <LiveProjectDetailContainer
      projectId={id}
      activeSection={activeSection}
      invalidSection={false}
    />
  );
}
