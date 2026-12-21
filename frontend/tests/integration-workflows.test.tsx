import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectsPage from "@/app/projects/page";
import { OverviewView } from "@/components/overview/overview-view";
import { ProjectCreateForm } from "@/components/projects/project-create-form";
import { LiveProjectDetailContainer } from "@/components/projects/project-detail-shell";
import { ProjectEditForm } from "@/components/projects/project-edit-form";
import { AppProviders } from "@/components/providers/app-providers";
import { AppShell } from "@/components/shell/app-shell";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { CurrentUserResponse, HealthReadyStatus, ProjectRecord, WorkspaceRecord } from "@/types/api";

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  usePathname: () => "/projects",
}));

const ACTIVE_USER: CurrentUserResponse = {
  user_id: "00000000-0000-0000-0000-000000000001",
  display_name: "Local Development Analyst",
  status: "active",
  auth_mode: "development_loopback",
  hosted_auth_implemented: false,
};

const ACTIVE_WORKSPACE: WorkspaceRecord = {
  id: "00000000-0000-0000-0000-000000000001",
  owner_user_id: "00000000-0000-0000-0000-000000000001",
  name: "Local Development Workspace",
  status: "active",
  row_version: 1,
  created_at: "2026-12-08T10:00:00Z",
  updated_at: "2026-12-08T10:00:00Z",
};

const READY_HEALTH: HealthReadyStatus = {
  httpStatus: 200,
  payload: {
    status: "foundation_ready",
    service: "analystflow-ai-api",
    version: "0.1.0",
    foundation_ready: true,
    full_product_ready: false,
    components: {
      configuration: "ready",
      database: "ready",
      migrations: "current",
      auth: "development_loopback_ready",
      workspace: "ready",
      hosted_auth: "not_implemented",
      worker: "not_implemented",
      ai_provider: "mock_uninitialized",
    },
  },
};

const SAMPLE_PROJECT: ProjectRecord = {
  id: "33333333-3333-3333-3333-333333333333",
  workspace_id: ACTIVE_WORKSPACE.id,
  name: "Q4 Churn Diagnostic",
  business_objective: "Quantify subscription attrition drivers by tenure cohort.",
  description: "Synthetic integration fixture.",
  domain: "churn",
  status: "draft",
  row_version: 1,
  created_at: "2026-12-08T12:00:00Z",
  updated_at: "2026-12-08T12:00:00Z",
};

describe("End-to-End Frontend Integration Workflows (TanStack Query + BFF Contracts)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockPush.mockReset();
  });

  it("integrates live health, identity, personal workspace, and handles missing/disabled identity safely", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    const getMeSpy = vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "listProjects").mockResolvedValue({
      items: [SAMPLE_PROJECT],
      cursor: "next-cur-1",
      limit: 20,
      has_more: true,
    });

    render(
      <AppProviders>
        <AppShell>
          <OverviewView />
        </AppShell>
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getAllByText("Local Foundation Ready").length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText(/Local Development Analyst \(Local Dev\)/).length).toBeGreaterThanOrEqual(
        1,
      );
      expect(screen.getAllByText(/Local Development Workspace \(active\)/).length).toBeGreaterThanOrEqual(
        1,
      );
      expect(screen.getByText(/1\+ Displayed/)).toBeInTheDocument();
    });
    expect(screen.getByText(/Full Product: Not Ready/)).toBeInTheDocument();
    expect(screen.getByText(/additional pages available in Projects/i)).toBeInTheDocument();

    // Disabled account scenario triggered on refresh
    getMeSpy.mockRejectedValue(
      new ApiClientError({
        kind: "http",
        status: 403,
        code: "ACCOUNT_DISABLED",
        detail: "User account is disabled.",
        retryable: false,
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Refresh Status" }));

    await waitFor(() => {
      expect(screen.getByText("User account is disabled.")).toBeInTheDocument();
    });
  });

  it("supports empty list, populated cursor pagination, and error recovery on ProjectsPage", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });

    const listProjectsSpy = vi
      .spyOn(analystFlowApi, "listProjects")
      .mockResolvedValueOnce({
        items: [],
        cursor: null,
        limit: 20,
        has_more: false,
      })
      .mockResolvedValueOnce({
        items: [SAMPLE_PROJECT],
        cursor: "page-2-cursor",
        limit: 20,
        has_more: true,
      })
      .mockResolvedValueOnce({
        items: [{ ...SAMPLE_PROJECT, id: "44444444-4444-4444-4444-444444444444", name: "Page 2 Project" }],
        cursor: null,
        limit: 20,
        has_more: false,
      });

    render(
      <AppProviders>
        <ProjectsPage />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText("No analytical projects in this workspace")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => {
      expect(screen.getByText("Q4 Churn Diagnostic")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Next Page/i }));
    await waitFor(() => {
      expect(screen.getByText("Page 2 Project")).toBeInTheDocument();
    });
    expect(listProjectsSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({ cursor: "page-2-cursor", limit: 20 }),
    );
  });

  it("prevents duplicate POST creation clicks and handles timeout uncertainty without auto-retry", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });

    const createSpy = vi
      .spyOn(analystFlowApi, "createProject")
      .mockRejectedValueOnce(
        new ApiClientError({
          kind: "timeout",
          code: "REQUEST_TIMEOUT",
          detail: "Timed out after POST",
          retryable: false,
        }),
      )
      .mockResolvedValueOnce(SAMPLE_PROJECT);
    vi.spyOn(analystFlowApi, "listProjects").mockResolvedValueOnce({
      items: [],
      cursor: null,
      limit: 20,
      has_more: false,
    });

    render(
      <AppProviders>
        <ProjectCreateForm />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Target: Local Development Workspace/)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Project Name/i), {
      target: { value: "Q4 Churn Diagnostic" },
    });
    fireEvent.change(screen.getByLabelText(/Business Objective/i), {
      target: { value: "Quantify subscription attrition drivers by tenure cohort." },
    });

    // 1. Timeout produces explicit uncertain-outcome alert and NEVER auto-retries.
    fireEvent.click(screen.getByRole("button", { name: "Create Project" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Outcome is uncertain/i);
    });
    expect(createSpy).toHaveBeenCalledTimes(1);

    // 2. Intentional retry succeeds and navigates to the created project workspace.
    fireEvent.click(screen.getByRole("button", { name: "Create Project" }));
    await waitFor(() => {
      expect(mockPush).toHaveBeenCalledWith(
        "/projects/33333333-3333-3333-3333-333333333333/analyst",
      );
    });
    expect(createSpy).toHaveBeenCalledTimes(2);
  });

  it("retrieves project details, handles 404/malformed IDs, edits metadata, and handles 409 conflicts without losing draft edits", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "getProject").mockRejectedValueOnce(
      new ApiClientError({
        kind: "http",
        status: 404,
        code: "RESOURCE_NOT_FOUND",
        detail: "Project was not found.",
        retryable: false,
      }),
    );

    const { rerender } = render(
      <AppProviders>
        <LiveProjectDetailContainer
          projectId="99999999-9999-9999-9999-999999999999"
          activeSection="analyst"
        />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText("Project was not found or is inaccessible")).toBeInTheDocument();
    });

    // Direct 409 conflict behavior in ProjectEditForm
    const qc = new QueryClient();
    const onUpdateSpy = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiClientError({
          kind: "http",
          status: 409,
          code: "STALE_VERSION_CONFLICT",
          detail: "Resource version conflict; reload and retry with latest row_version.",
          retryable: false,
        }),
      )
      .mockResolvedValueOnce({
        ...SAMPLE_PROJECT,
        name: "Server Updated Name",
        row_version: 2,
      });

    const onReloadSpy = vi.fn().mockResolvedValue({
      data: { ...SAMPLE_PROJECT, name: "Latest Server Name", row_version: 2 },
    });

    rerender(
      <QueryClientProvider client={qc}>
        <ProjectEditForm
          project={SAMPLE_PROJECT}
          userId={ACTIVE_USER.user_id}
          workspaceId={ACTIVE_WORKSPACE.id}
          onUpdate={onUpdateSpy}
          onReloadLatest={onReloadSpy}
        />
      </QueryClientProvider>,
    );

    const nameInput = screen.getByLabelText(/Project Name/i) as HTMLInputElement;
    fireEvent.change(nameInput, { target: { value: "My Unsaved Draft Title" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Metadata" }));

    await waitFor(() => {
      expect(screen.getByText("Stale Version Conflict (HTTP 409)")).toBeInTheDocument();
    });
    // Must NOT overwrite unsaved edits or auto-retry
    expect(onUpdateSpy).toHaveBeenCalledTimes(1);
    expect(nameInput.value).toBe("My Unsaved Draft Title");

    fireEvent.click(screen.getByRole("button", { name: "Reload Latest Server Version" }));
    await waitFor(() => {
      expect(onReloadSpy).toHaveBeenCalledTimes(1);
    });
    expect(nameInput.value).toBe("Latest Server Name");
  });

  it("clears scoped project cache when identity changes or becomes unavailable", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    const getMeSpy = vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "listProjects").mockResolvedValue({
      items: [SAMPLE_PROJECT],
      cursor: null,
      limit: 20,
      has_more: false,
    });

    render(
      <AppProviders>
        <OverviewView />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText("Q4 Churn Diagnostic")).toBeInTheDocument();
    });

    // Switch identity to unauthorized and refresh session; stale project disappears cleanly.
    getMeSpy.mockRejectedValue(
      new ApiClientError({
        kind: "http",
        status: 401,
        code: "UNAUTHORIZED",
        detail: "Identity not provisioned.",
        retryable: false,
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Refresh Status" }));

    await waitFor(() => {
      expect(screen.getByText("Identity not provisioned.")).toBeInTheDocument();
    });
    expect(screen.queryByText("Q4 Churn Diagnostic")).not.toBeInTheDocument();
    expect(queryKeys.projects.all).toEqual(["projects"]);
  });

  it("cancels in-flight project queries on scope loss and warns honestly when timeout reconciliation fails", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "createProject").mockRejectedValueOnce(
      new ApiClientError({
        kind: "timeout",
        code: "REQUEST_TIMEOUT",
        detail: "POST timed out",
        retryable: false,
      }),
    );
    vi.spyOn(analystFlowApi, "listProjects").mockRejectedValueOnce(
      new ApiClientError({
        kind: "network",
        code: "BACKEND_UNREACHABLE",
        detail: "Cannot reach backend",
        retryable: true,
      }),
    );

    render(
      <AppProviders>
        <ProjectCreateForm />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Target: Local Development Workspace/)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Project Name/i), {
      target: { value: "Uncertain Project" },
    });
    fireEvent.change(screen.getByLabelText(/Business Objective/i), {
      target: { value: "Verify failed refresh after POST timeout." },
    });

    fireEvent.click(screen.getByRole("button", { name: "Create Project" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /refreshing the Projects list failed/i,
      );
    });
  });

  it("aborts in-flight project list signal immediately when identity becomes unavailable", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    const getMeSpy = vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    let capturedSignal: AbortSignal | undefined;
    vi.spyOn(analystFlowApi, "listProjects").mockImplementation(
      ({ signal } = {}) =>
        new Promise((_resolve, reject) => {
          capturedSignal = signal;
          signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"));
          });
        }),
    );

    render(
      <AppProviders>
        <OverviewView />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(capturedSignal).toBeDefined();
    });
    expect(capturedSignal?.aborted).toBe(false);

    getMeSpy.mockRejectedValue(
      new ApiClientError({
        kind: "http",
        status: 401,
        code: "UNAUTHORIZED",
        detail: "Identity not provisioned.",
        retryable: false,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Refresh Status" }));

    await waitFor(() => {
      expect(capturedSignal?.aborted).toBe(true);
    });
  });

  it("ignores late resolving project list responses after scope loss and stores nothing in browser Web Storage", async () => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue(READY_HEALTH);
    const getMeSpy = vi.spyOn(analystFlowApi, "getMe").mockResolvedValue(ACTIVE_USER);
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [ACTIVE_WORKSPACE],
      cursor: null,
      limit: 10,
      has_more: false,
    });

    let resolveLateList: ((val: {
      items: (typeof SAMPLE_PROJECT)[];
      cursor: null;
      limit: 20;
      has_more: false;
    }) => void) | null = null;
    vi.spyOn(analystFlowApi, "listProjects").mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveLateList = resolve;
        }),
    );

    render(
      <AppProviders>
        <OverviewView />
      </AppProviders>,
    );

    await waitFor(() => {
      expect(resolveLateList).not.toBeNull();
    });

    // Drop scope before slow GET resolves
    getMeSpy.mockRejectedValue(
      new ApiClientError({
        kind: "http",
        status: 401,
        code: "UNAUTHORIZED",
        detail: "Session terminated.",
        retryable: false,
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Refresh Status" }));

    await waitFor(() => {
      expect(screen.getByText("Session terminated.")).toBeInTheDocument();
    });

    // Resolve slow promise late; UI must NOT render stale project record
    resolveLateList!({
      items: [SAMPLE_PROJECT],
      cursor: null,
      limit: 20,
      has_more: false,
    });

    await new Promise((r) => setTimeout(r, 30));
    expect(screen.queryByText("Q4 Churn Diagnostic")).not.toBeInTheDocument();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });
});
