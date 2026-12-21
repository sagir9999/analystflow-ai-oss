import { ProjectCreateForm } from "@/components/projects/project-create-form";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { StatusLabel } from "@/components/ui/status-label";
import { PROJECT_DOMAINS } from "@/types/project";

export default function NewProjectPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumbs={[
          { label: "Overview", href: "/overview" },
          { label: "Projects", href: "/projects" },
          { label: "New Project" },
        ]}
        title="New Project Foundation"
        description="Typed project intake schema matching the backend Core MVP project contract."
        status={<StatusLabel tone="warning" label="Not connected yet" />}
      />

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="xl:col-span-2">
          <ProjectCreateForm />
        </div>

        <Card className="h-fit">
          <CardHeader>
            <h2 className="text-sm font-semibold text-[var(--color-text-primary)]">
              Allowlisted Domains
            </h2>
            <p className="text-xs text-[var(--color-text-secondary)]">
              9 domain values enforced on both client form validation and FastAPI Pydantic schemas.
            </p>
          </CardHeader>
          <CardContent>
            <ul className="space-y-2.5 text-xs">
              {PROJECT_DOMAINS.map((item) => (
                <li
                  key={item.value}
                  className="rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-2.5"
                >
                  <p className="font-medium text-[var(--color-text-primary)]">
                    {item.label}{" "}
                    <code className="ml-1 text-[11px] text-[var(--color-text-muted)]">
                      {item.value}
                    </code>
                  </p>
                  <p className="mt-0.5 text-[var(--color-text-muted)]">{item.description}</p>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
