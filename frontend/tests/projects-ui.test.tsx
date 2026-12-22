import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ProjectCreateForm } from "@/components/projects/project-create-form";
import { ProjectDetailShell } from "@/components/projects/project-detail-shell";
import { ProjectList } from "@/components/projects/project-list";
import { AppProviders } from "@/components/providers/app-providers";
import { PROJECT_DOMAINS, PROJECT_SECTIONS, type ProjectRecord } from "@/types/project";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/projects",
}));

const SYNTHETIC_PROJECT: ProjectRecord = {
  id: "11111111-1111-1111-1111-111111111111",
  workspace_id: "22222222-2222-2222-2222-222222222222",
  name: "Synthetic Margin Study",
  business_objective: "Assess product-line unit margin variance using clean fixture data.",
  description: "Deterministic UI unit-test fixture.",
  domain: "profitability",
  status: "draft",
  row_version: 2,
  created_at: "2026-12-08T12:00:00Z",
  updated_at: "2026-12-08T13:30:00Z",
};

describe("Project Interfaces & Form Validation (FR-PRJ-001..005 UI Foundations)", () => {
  it("renders ProjectList states accurately across not-connected, loading, empty, error, and populated", () => {
    const retrySpy = vi.fn();

    const { rerender } = render(<ProjectList viewState="not-connected" />);
    expect(screen.getByText("Active workspace session required")).toBeInTheDocument();

    rerender(<ProjectList viewState="loading" />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading projects from workspace");
    expect(screen.queryByText(/\d+%/)).not.toBeInTheDocument();

    rerender(<ProjectList viewState="empty" projects={[]} />);
    expect(screen.getByText("No analytical projects in this workspace")).toBeInTheDocument();

    rerender(<ProjectList viewState="error" errorMessage="Gateway timeout" onRetry={retrySpy} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Gateway timeout");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(retrySpy).toHaveBeenCalledTimes(1);

    rerender(<ProjectList viewState="populated" projects={[SYNTHETIC_PROJECT]} />);
    expect(screen.getByText("Synthetic Margin Study")).toBeInTheDocument();
    expect(screen.getByText("Profitability & Margin")).toBeInTheDocument();
    expect(screen.getByText("Draft")).toBeInTheDocument();
    expect(screen.getByText("v2")).toBeInTheDocument();
    expect(screen.getByText(/Updated 2026-12-08/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open Workspace/i })).toHaveAttribute(
      "href",
      "/projects/11111111-1111-1111-1111-111111111111/analyst",
    );
  });

  it("renders all 7 approved ProjectDetailShell sections and state boundaries cleanly", () => {
    const { rerender } = render(
      <AppProviders useLiveSession={false}>
        <ProjectDetailShell projectId={SYNTHETIC_PROJECT.id} activeSection="dataset" />
      </AppProviders>,
    );

    const sectionNav = screen.getByRole("navigation", { name: "Project sections" });
    for (const section of PROJECT_SECTIONS) {
      const link = within(sectionNav).getByRole("link", { name: section.label });
      expect(link).toHaveAttribute("href", `/projects/${SYNTHETIC_PROJECT.id}/${section.slug}`);
    }
    expect(within(sectionNav).getByRole("link", { name: "Dataset" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByText(/Dataset requires active workspace identity/i)).toBeInTheDocument();

    rerender(
      <AppProviders useLiveSession={false}>
        <ProjectDetailShell
          projectId={SYNTHETIC_PROJECT.id}
          activeSection="validation"
          viewState="not-found"
        />
      </AppProviders>,
    );
    expect(screen.getByText("Project was not found or is inaccessible")).toBeInTheDocument();

    rerender(
      <AppProviders useLiveSession={false}>
        <ProjectDetailShell
          projectId={SYNTHETIC_PROJECT.id}
          activeSection="insights"
          viewState="populated"
          project={SYNTHETIC_PROJECT}
        />
      </AppProviders>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Synthetic Margin Study" })).toBeVisible();
    expect(screen.getByText(/Section Workflow Pending/i)).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /Danger Zone — Controlled Project Deletion/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Delete Project/i })).toBeDisabled();
  });

  it("validates ProjectCreateForm fields against backend contract without touching localStorage", async () => {
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");
    const onSubmitSpy = vi.fn().mockResolvedValue(undefined);

    render(
      <AppProviders useLiveSession={false}>
        <ProjectCreateForm onSubmit={onSubmitSpy} />
      </AppProviders>,
    );

    const domainSelect = screen.getByLabelText(/Business Domain/i);
    const options = within(domainSelect).getAllByRole("option");
    expect(options.map((opt) => (opt as HTMLOptionElement).value)).toEqual(
      PROJECT_DOMAINS.map((d) => d.value),
    );

    const submitBtn = screen.getByRole("button", { name: "Create Project" });
    fireEvent.click(submitBtn);

    const alerts = screen.getAllByRole("alert");
    expect(alerts).toHaveLength(2);
    expect(screen.getByText(/Project name is required/i)).toBeInTheDocument();
    expect(screen.getByText(/Business objective is required/i)).toBeInTheDocument();
    expect(onSubmitSpy).not.toHaveBeenCalled();
    expect(setItemSpy).not.toHaveBeenCalled();

    setItemSpy.mockRestore();
  });

  it("passes trimmed typed payload to controlled callback without whitespace artifacts", async () => {
    const onSubmitSpy = vi.fn().mockResolvedValue(undefined);
    render(
      <AppProviders useLiveSession={false}>
        <ProjectCreateForm onSubmit={onSubmitSpy} />
      </AppProviders>,
    );

    fireEvent.change(screen.getByLabelText(/Project Name/i), {
      target: { value: "  Regional Sales Review  " },
    });
    fireEvent.change(screen.getByLabelText(/Business Domain/i), {
      target: { value: "sales" },
    });
    fireEvent.change(screen.getByLabelText(/Business Objective/i), {
      target: { value: "  Identify top channel variance.  " },
    });
    fireEvent.change(screen.getByLabelText(/Description/i), {
      target: { value: "   " },
    });

    fireEvent.click(screen.getByRole("button", { name: "Create Project" }));

    await waitFor(() => {
      expect(onSubmitSpy).toHaveBeenCalledWith({
        name: "Regional Sales Review",
        business_objective: "Identify top channel variance.",
        description: null,
        domain: "sales",
      });
    });
  });
});
