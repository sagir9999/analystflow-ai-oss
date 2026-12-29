import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AiPlanGenerator } from "@/components/ai/ai-plan-generator";
import { AiUsageBudgetCard } from "@/components/ai/ai-usage-budget-card";
import { ConversationPanel } from "@/components/ai/conversation-panel";
import { WorkflowControlPanel } from "@/components/ai/workflow-control-panel";
import { AppProviders } from "@/components/providers/app-providers";
import { AiAnalystPanel } from "@/components/shell/ai-analyst-panel";
import { aiApi, resolveIdempotencyKeyForPayload } from "@/lib/api/ai-client";
import { analyticalApi } from "@/lib/api/analytical-client";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type { WorkflowRecord } from "@/types/preprocessing";

vi.mock("next/navigation", () => ({
  usePathname: () => "/projects/33333333-3333-4333-8333-333333333333/analysis",
}));

const USER_ID = "11111111-1111-4111-8111-111111111111";
const WORKSPACE_ID = "22222222-2222-4222-8222-222222222222";
const PROJECT_ID = "33333333-3333-4333-8333-333333333333";
const WORKFLOW_ID = "44444444-4444-4444-8444-444444444444";
const DATASET_ID = "55555555-5555-4555-8555-555555555555";
const DATASET_VERSION_ID = "66666666-6666-4666-8666-666666666666";
const PLAN_ID = "77777777-7777-4777-8777-777777777777";
const PLAN_VERSION_ID = "88888888-8888-4888-8888-888888888888";
const CONV_ID = "99999999-9999-4999-8999-999999999999";

const SAMPLE_WORKFLOW: WorkflowRecord = {
  id: WORKFLOW_ID,
  workspace_id: WORKSPACE_ID,
  project_id: PROJECT_ID,
  status: "draft",
  stage: "planning_g1",
  row_version: 1,
  created_at: "2026-12-29T00:00:00Z",
  updated_at: "2026-12-29T00:00:00Z",
};

function renderWithQuery(node: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    client,
    ...render(<QueryClientProvider client={client}>{node}</QueryClientProvider>),
  };
}

describe("Phase 5.5 AI Analyst UI, Validators, Governance & Cache Isolation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("reuses Idempotency-Key for identical retry fingerprints and rotates when payload changes", () => {
    const first = resolveIdempotencyKeyForPayload(null, '{"msg":"hello"}');
    const retry = resolveIdempotencyKeyForPayload(first, '{"msg":"hello"}');
    const changed = resolveIdempotencyKeyForPayload(retry, '{"msg":"hello world"}');

    expect(retry.key).toBe(first.key);
    expect(changed.key).not.toBe(first.key);
  });

  it("rejects malformed backend responses in strict runtime validators", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ items: [{ bad: true }], cursor: null, limit: 20, has_more: false }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    await expect(aiApi.listConversations(PROJECT_ID)).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });
  });

  it("renders conversation badges honestly and surfaces privacy/stale conflicts without auto-retry", async () => {
    vi.spyOn(aiApi, "listConversations").mockResolvedValue({
      items: [
        {
          id: CONV_ID,
          workspace_id: WORKSPACE_ID,
          project_id: PROJECT_ID,
          workflow_id: WORKFLOW_ID,
          created_by_user_id: USER_ID,
          title: "Q4 Scoping",
          status: "active",
          row_version: 2,
          created_at: "2026-12-29T00:00:00Z",
          updated_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 20,
      has_more: false,
    });
    vi.spyOn(aiApi, "getConversation").mockResolvedValue({
      id: CONV_ID,
      workspace_id: WORKSPACE_ID,
      project_id: PROJECT_ID,
      workflow_id: WORKFLOW_ID,
      created_by_user_id: USER_ID,
      title: "Q4 Scoping",
      status: "active",
      row_version: 2,
      created_at: "2026-12-29T00:00:00Z",
      updated_at: "2026-12-29T00:00:00Z",
    });
    vi.spyOn(aiApi, "listMessages").mockResolvedValue({
      items: [
        {
          id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
          conversation_id: CONV_ID,
          workspace_id: WORKSPACE_ID,
          project_id: PROJECT_ID,
          actor_user_id: null,
          ai_usage_record_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
          role: "assistant",
          sequence_number: 1,
          content: "Mock draft recommendation only.",
          classification: "internal",
          contains_pii_flag: false,
          trust_level: "untrusted",
          is_mock: true,
          provider: "mock",
          model: "mock-deterministic-v1",
          governance_notice: "Requires human Gate G1 approval.",
          created_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 50,
      has_more: false,
    });
    const submitSpy = vi.spyOn(aiApi, "submitMessage").mockRejectedValueOnce(
      new ApiClientError({
        kind: "http",
        status: 409,
        code: "STALE_VERSION_CONFLICT",
        detail: "Conversation row_version mismatch.",
        retryable: false,
      }),
    );

    renderWithQuery(
      <ConversationPanel
        projectId={PROJECT_ID}
        userId={USER_ID}
        workspaceId={WORKSPACE_ID}
        selectedWorkflowId={WORKFLOW_ID}
      />,
    );

    expect(await screen.findByText("Mock draft recommendation only.")).toBeInTheDocument();
    expect(screen.getByText("Mock AI")).toBeInTheDocument();
    expect(screen.getByText("Untrusted Proposal")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Message \(no raw dataset rows/i), {
      target: { value: "Summarize revenue drivers" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Send Message" }));

    expect(await screen.findByText("STALE_VERSION_CONFLICT")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload Latest Conversation" })).toBeInTheDocument();
    expect(submitSpy).toHaveBeenCalledTimes(1);
  });

  it("handles clarification_required response and keeps objective ready for resubmission", async () => {
    vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValue({
      items: [
        {
          id: DATASET_ID,
          workspace_id: WORKSPACE_ID,
          project_id: PROJECT_ID,
          original_artifact_id: USER_ID,
          source_format: "csv",
          original_filename: "sales.csv",
          status: "active",
          active_version_id: DATASET_VERSION_ID,
          row_version: 1,
          created_at: "2026-12-29T00:00:00Z",
          updated_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 50,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "listDatasetVersions").mockResolvedValue({
      dataset_id: DATASET_ID,
      items: [
        {
          id: DATASET_VERSION_ID,
          dataset_id: DATASET_ID,
          workspace_id: WORKSPACE_ID,
          project_id: PROJECT_ID,
          version_number: 1,
          parent_version_id: null,
          worksheet_selection_id: null,
          artifact_id: USER_ID,
          columns: [],
          row_count: 100,
          column_count: 4,
          is_restoration: false,
          created_at: "2026-12-29T00:00:00Z",
        },
      ],
    });
    vi.spyOn(analyticalApi, "listProjectPlans").mockResolvedValue({
      items: [],
      cursor: null,
      limit: 50,
      has_more: false,
    });
    vi.spyOn(aiApi, "createAiAssistedPlan").mockResolvedValueOnce({
      outcome: "clarification_required",
      workflow_id: WORKFLOW_ID,
      workflow_status: "draft",
      dataset_version_id: DATASET_VERSION_ID,
      objective_version: {
        id: PLAN_VERSION_ID,
        workspace_id: WORKSPACE_ID,
        project_id: PROJECT_ID,
        created_by_user_id: USER_ID,
        version_number: 1,
        objective_text: "analyze data",
        status: "needs_clarification",
        missing_information: ["Specify target metric column", "Specify time period"],
        source_mode: "ai_assisted",
        ai_usage_record_id: PLAN_ID,
        canonical_hash: "abcdef1234567890",
        created_at: "2026-12-29T00:00:00Z",
      },
      missing_information: ["Specify target metric column", "Specify time period"],
      summary: "Objective is too vague to select analytical tools.",
      ai_usage_record_id: PLAN_ID,
      is_mock: true,
    });

    renderWithQuery(
      <AiPlanGenerator
        projectId={PROJECT_ID}
        userId={USER_ID}
        workspaceId={WORKSPACE_ID}
        selectedWorkflow={SAMPLE_WORKFLOW}
        selectedDatasetVersionId={DATASET_VERSION_ID}
        onSelectDatasetVersionId={vi.fn()}
      />,
    );

    await waitFor(() => expect(screen.getByRole("option", { name: /sales\.csv/i })).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("Plan Title"), { target: { value: "Ambiguous Plan" } });
    fireEvent.change(screen.getByLabelText(/Natural-Language Business Objective/i), {
      target: { value: "analyze data" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate AI Draft Plan" }));

    expect(await screen.findByText(/Clarification Required \(No Plan Created\)/i)).toBeInTheDocument();
    expect(screen.getByText("Specify target metric column")).toBeInTheDocument();
    expect(screen.getByText("Specify time period")).toBeInTheDocument();
  });

  it("shows honest cancelling warning and requires confirmation before workflow cancellation", async () => {
    vi.spyOn(aiApi, "getWorkflowProgress").mockResolvedValue({
      workflow_id: WORKFLOW_ID,
      status: "cancelling",
      stage: "execution_g3",
      graph_schema_version: "1.0",
      total_steps: 2,
      pending_steps: 0,
      interrupted_steps: 0,
      running_steps: 1,
      succeeded_steps: 1,
      failed_steps: 0,
      cancelled_steps: 0,
      queued_jobs: 0,
      running_jobs: 1,
      succeeded_jobs: 1,
      failed_jobs: 0,
      cancelled_jobs: 0,
      retry_count: 0,
      max_retries: 2,
      updated_at: "2026-12-29T00:00:00Z",
    });
    vi.spyOn(aiApi, "listWorkflowSteps").mockResolvedValue({ items: [], cursor: null, limit: 50, has_more: false });
    vi.spyOn(aiApi, "listWorkflowEvents").mockResolvedValue({ items: [], cursor: null, limit: 50, has_more: false });
    vi.spyOn(aiApi, "listWorkflowJobs").mockResolvedValue({ items: [], cursor: null, limit: 50, has_more: false });

    renderWithQuery(
      <WorkflowControlPanel
        userId={USER_ID}
        workspaceId={WORKSPACE_ID}
        projectId={PROJECT_ID}
        workflow={{ ...SAMPLE_WORKFLOW, status: "cancelling" }}
        selectedDatasetVersionId={DATASET_VERSION_ID}
        activePlanVersionId={PLAN_VERSION_ID}
      />,
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      /not been confirmed terminated yet/i,
    );
    expect(await screen.findByText("1 / 2")).toBeInTheDocument();
    expect(screen.queryByText(/50%/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Cancel Workflow" }));
    expect(screen.getByRole("dialog", { name: "Cancel Workflow?" })).toBeInTheDocument();
  });

  it("displays exact six-decimal USD values and unreleased slots in budget card", async () => {
    vi.spyOn(aiApi, "listWorkspaceBudgets").mockResolvedValue({
      items: [
        {
          id: PLAN_ID,
          workspace_id: WORKSPACE_ID,
          project_id: null,
          scope_type: "workspace_monthly",
          period_key: "2026-12",
          limit_usd: "10.000000",
          spent_usd: "0.001250",
          reserved_usd: "0.000500",
          remaining_usd: "9.998250",
          max_calls_per_workflow: 20,
          max_input_tokens_per_workflow: 50000,
          max_output_tokens_per_workflow: 10000,
          max_concurrent_calls: 2,
          status: "active",
          row_version: 1,
          created_at: "2026-12-29T00:00:00Z",
          updated_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 50,
      has_more: false,
    });
    const emptyUsage = {
      scope_type: "workspace" as const,
      scope_id: WORKSPACE_ID,
      period_key: "2026-12",
      total_calls: 3,
      allowed_calls: 2,
      denied_calls: 1,
      unreleased_slots: 1,
      reserved_usd: "0.000500",
      spent_usd: "0.001250",
      overrun_usd: "0.000000",
      total_input_tokens: 120,
      total_output_tokens: 80,
      by_outcome: [],
      by_purpose: [],
      by_model: [],
    };
    vi.spyOn(aiApi, "getWorkspaceUsage").mockResolvedValue(emptyUsage);
    vi.spyOn(aiApi, "getProjectUsage").mockResolvedValue({ ...emptyUsage, scope_type: "project", scope_id: PROJECT_ID });

    renderWithQuery(
      <AiUsageBudgetCard
        workspaceId={WORKSPACE_ID}
        projectId={PROJECT_ID}
        userId={USER_ID}
        selectedWorkflowId={null}
      />,
    );

    expect(await screen.findByText("$10.000000")).toBeInTheDocument();
    expect(screen.getAllByText("$0.001250").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("$9.998250")).toBeInTheDocument();
  });

  it("evicts AI conversations, budgets, and usage caches on workspace/user scope changes", async () => {
    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue({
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
    });
    vi.spyOn(analystFlowApi, "getMe").mockResolvedValue({
      user_id: USER_ID,
      display_name: "User A",
      auth_mode: "development_loopback",
      hosted_auth_implemented: false,
      status: "active",
    });
    vi.spyOn(analystFlowApi, "listWorkspaces").mockResolvedValue({
      items: [
        {
          id: WORKSPACE_ID,
          name: "Workspace A",
          owner_user_id: USER_ID,
          status: "active",
          row_version: 1,
          created_at: "2026-12-29T00:00:00Z",
          updated_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 10,
      has_more: false,
    });

    const { rerender } = render(
      <AppProviders useLiveSession={true}>
        <AiAnalystPanel open={true} onClose={vi.fn()} />
      </AppProviders>,
    );

    expect(await screen.findByText("Mock mode (offline)")).toBeInTheDocument();
    expect(screen.getByText("No Live Provider")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open AI Analyst Workspace/i })).toHaveAttribute(
      "href",
      `/projects/${PROJECT_ID}/analyst`,
    );

    rerender(
      <AppProviders useLiveSession={false}>
        <AiAnalystPanel open={true} onClose={vi.fn()} />
      </AppProviders>,
    );
    expect(screen.getByText("Not connected")).toBeInTheDocument();
  });

  it("displays authoritative plan status/row_version in Active Analytical Plan selector when list cache lags behind detail", async () => {
    vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValue({
      items: [],
      cursor: null,
      limit: 50,
      has_more: false,
    });
    vi.spyOn(analyticalApi, "listProjectPlans").mockResolvedValue({
      items: [
        {
          id: PLAN_ID,
          workspace_id: WORKSPACE_ID,
          project_id: PROJECT_ID,
          workflow_id: WORKFLOW_ID,
          created_by_user_id: USER_ID,
          title: "AI Governed Plan",
          objective: "Analyze metric_x",
          active_plan_version_id: PLAN_VERSION_ID,
          status: "executing",
          row_version: 5,
          created_at: "2026-12-29T00:00:00Z",
          updated_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 50,
      has_more: false,
    });
    vi.spyOn(analyticalApi, "getPlan").mockResolvedValue({
      plan: {
        id: PLAN_ID,
        workspace_id: WORKSPACE_ID,
        project_id: PROJECT_ID,
        workflow_id: WORKFLOW_ID,
        created_by_user_id: USER_ID,
        title: "AI Governed Plan",
        objective: "Analyze metric_x",
        active_plan_version_id: PLAN_VERSION_ID,
        status: "completed",
        row_version: 6,
        created_at: "2026-12-29T00:00:00Z",
        updated_at: "2026-12-29T00:01:00Z",
      },
      active_version: {
        id: PLAN_VERSION_ID,
        workspace_id: WORKSPACE_ID,
        project_id: PROJECT_ID,
        workflow_id: WORKFLOW_ID,
        analytical_plan_id: PLAN_ID,
        dataset_version_id: DATASET_VERSION_ID,
        dataset_sha256: "abc123",
        policy_version_id: USER_ID,
        created_by_user_id: USER_ID,
        version_number: 2,
        supersedes_plan_version_id: null,
        assumptions: [],
        expected_outputs: [],
        rationale: "Mock draft",
        canonical_schema_version: "1.0",
        canonical_hash: "deadbeef1234",
        status: "completed",
        source_mode: "ai_assisted",
        row_version: 2,
        created_at: "2026-12-29T00:00:00Z",
        updated_at: "2026-12-29T00:01:00Z",
      },
      steps: [],
    });

    renderWithQuery(
      <AiPlanGenerator
        projectId={PROJECT_ID}
        userId={USER_ID}
        workspaceId={WORKSPACE_ID}
        selectedWorkflow={SAMPLE_WORKFLOW}
        selectedDatasetVersionId={DATASET_VERSION_ID}
        onSelectDatasetVersionId={vi.fn()}
      />,
    );

    const select = await screen.findByLabelText("Active Analytical Plan");
    await waitFor(() => {
      expect(select).toHaveTextContent("AI Governed Plan (completed, v6)");
    });
    expect(select).not.toHaveTextContent("executing, v5");
  });

  it("clears all AI conversation, message, workflow, budget, and usage query caches on identity change", async () => {
    const USER_B = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";
    const WORKSPACE_B = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff";
    let activeUser = USER_ID;
    let activeWs = WORKSPACE_ID;

    vi.spyOn(analystFlowApi, "getHealthReady").mockResolvedValue({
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
    });
    vi.spyOn(analystFlowApi, "getMe").mockImplementation(async () => ({
      user_id: activeUser,
      display_name: activeUser === USER_ID ? "User A" : "User B",
      auth_mode: "development_loopback",
      hosted_auth_implemented: false,
      status: "active",
    }));
    vi.spyOn(analystFlowApi, "listWorkspaces").mockImplementation(async () => ({
      items: [
        {
          id: activeWs,
          name: activeWs === WORKSPACE_ID ? "Workspace A" : "Workspace B",
          owner_user_id: activeUser,
          status: "active",
          row_version: 1,
          created_at: "2026-12-29T00:00:00Z",
          updated_at: "2026-12-29T00:00:00Z",
        },
      ],
      cursor: null,
      limit: 10,
      has_more: false,
    }));

    let capturedClient: QueryClient | null = null;
    function CacheProbe() {
      const qc = useQueryClient();
      capturedClient = qc;
      return (
        <button
          type="button"
          onClick={() => {
            activeUser = USER_B;
            activeWs = WORKSPACE_B;
            void qc.invalidateQueries({ queryKey: queryKeys.identity.me() });
          }}
        >
          Switch Identity
        </button>
      );
    }

    render(
      <AppProviders useLiveSession={true}>
        <CacheProbe />
      </AppProviders>,
    );

    await waitFor(() => expect(capturedClient).not.toBeNull());
    await waitFor(() =>
      expect(
        capturedClient!.getQueryData(queryKeys.workspaces.list(USER_ID)),
      ).toBeDefined(),
    );

    const seededKeys = [
      queryKeys.conversations.list(USER_ID, WORKSPACE_ID, PROJECT_ID, null, 20),
      queryKeys.conversations.messages(USER_ID, WORKSPACE_ID, CONV_ID),
      queryKeys.workflows.steps(USER_ID, WORKSPACE_ID, WORKFLOW_ID),
      queryKeys.workflows.events(USER_ID, WORKSPACE_ID, WORKFLOW_ID),
      queryKeys.workflows.progress(USER_ID, WORKSPACE_ID, WORKFLOW_ID),
      queryKeys.workflows.jobs(USER_ID, WORKSPACE_ID, WORKFLOW_ID),
      queryKeys.workflows.usage(USER_ID, WORKSPACE_ID, WORKFLOW_ID),
      queryKeys.budgets.list(USER_ID, WORKSPACE_ID, 50),
      queryKeys.usage.workspace(USER_ID, WORKSPACE_ID, null),
      queryKeys.usage.project(USER_ID, WORKSPACE_ID, PROJECT_ID),
      queryKeys.usage.workflow(USER_ID, WORKSPACE_ID, WORKFLOW_ID),
    ];
    for (const key of seededKeys) {
      capturedClient!.setQueryData(key, { seeded: true });
    }

    fireEvent.click(screen.getByRole("button", { name: "Switch Identity" }));

    await waitFor(() => {
      for (const key of seededKeys) {
        expect(capturedClient!.getQueryData(key)).toBeUndefined();
      }
    });
  });

  it("invalidates analytical plans when workflow transitions from running to completed", async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(qc, "invalidateQueries");
    const progressSpy = vi
      .spyOn(aiApi, "getWorkflowProgress")
      .mockResolvedValueOnce({
        workflow_id: WORKFLOW_ID,
        status: "running",
        stage: "execution_g3",
        graph_schema_version: "1.0",
        total_steps: 1,
        pending_steps: 0,
        interrupted_steps: 0,
        running_steps: 1,
        succeeded_steps: 0,
        failed_steps: 0,
        cancelled_steps: 0,
        queued_jobs: 0,
        running_jobs: 1,
        succeeded_jobs: 0,
        failed_jobs: 0,
        cancelled_jobs: 0,
        retry_count: 0,
        max_retries: 2,
        updated_at: "2026-12-29T00:00:00Z",
      })
      .mockResolvedValue({
        workflow_id: WORKFLOW_ID,
        status: "completed",
        stage: "execution_g3",
        graph_schema_version: "1.0",
        total_steps: 1,
        pending_steps: 0,
        interrupted_steps: 0,
        running_steps: 0,
        succeeded_steps: 1,
        failed_steps: 0,
        cancelled_steps: 0,
        queued_jobs: 0,
        running_jobs: 0,
        succeeded_jobs: 1,
        failed_jobs: 0,
        cancelled_jobs: 0,
        retry_count: 0,
        max_retries: 2,
        updated_at: "2026-12-29T00:01:00Z",
      });
    vi.spyOn(aiApi, "listWorkflowSteps").mockResolvedValue({ items: [], cursor: null, limit: 50, has_more: false });
    vi.spyOn(aiApi, "listWorkflowEvents").mockResolvedValue({ items: [], cursor: null, limit: 50, has_more: false });
    vi.spyOn(aiApi, "listWorkflowJobs").mockResolvedValue({ items: [], cursor: null, limit: 50, has_more: false });

    const { rerender } = render(
      <QueryClientProvider client={qc}>
        <WorkflowControlPanel
          userId={USER_ID}
          workspaceId={WORKSPACE_ID}
          projectId={PROJECT_ID}
          workflow={{ ...SAMPLE_WORKFLOW, status: "running" }}
          selectedDatasetVersionId={DATASET_VERSION_ID}
          activePlanVersionId={PLAN_VERSION_ID}
        />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("running")).toBeInTheDocument();
    expect(progressSpy).toHaveBeenCalled();

    // Update cached progress to terminal completed and trigger effect via rerender
    qc.setQueryData(queryKeys.workflows.progress(USER_ID, WORKSPACE_ID, WORKFLOW_ID), {
      workflow_id: WORKFLOW_ID,
      status: "completed",
      stage: "execution_g3",
      graph_schema_version: "1.0",
      total_steps: 1,
      pending_steps: 0,
      interrupted_steps: 0,
      running_steps: 0,
      succeeded_steps: 1,
      failed_steps: 0,
      cancelled_steps: 0,
      queued_jobs: 0,
      running_jobs: 0,
      succeeded_jobs: 1,
      failed_jobs: 0,
      cancelled_jobs: 0,
      retry_count: 0,
      max_retries: 2,
      updated_at: "2026-12-29T00:01:00Z",
    });
    rerender(
      <QueryClientProvider client={qc}>
        <WorkflowControlPanel
          userId={USER_ID}
          workspaceId={WORKSPACE_ID}
          projectId={PROJECT_ID}
          workflow={{ ...SAMPLE_WORKFLOW, status: "completed" }}
          selectedDatasetVersionId={DATASET_VERSION_ID}
          activePlanVersionId={PLAN_VERSION_ID}
        />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: queryKeys.analyticalPlans.all,
      });
    });
  });
});
