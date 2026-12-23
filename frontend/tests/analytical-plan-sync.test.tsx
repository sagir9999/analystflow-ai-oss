import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AnalyticalWorkspace } from "@/components/analytical/analytical-workspace";

const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
const WORKFLOW_ID = "22222222-2222-4222-8222-222222222222";
const DATASET_ID = "33333333-3333-4333-8333-333333333333";
const VERSION_ID = "44444444-4444-4444-8444-444444444444";
const PLAN_ID = "55555555-5555-4555-8555-555555555555";
const PV1_ID = "66666666-6666-4666-8666-666666666666";
const PV2_ID = "77777777-7777-4777-8777-777777777777";
const STEP1_ID = "88888888-8888-4888-8888-888888888888";
const REQ_ID = "99999999-9999-4999-8999-999999999999";

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makePlanSummary(status: string, rowVersion: number, activeVersionId: string) {
  return {
    id: PLAN_ID,
    workspace_id: "w1",
    project_id: PROJECT_ID,
    workflow_id: WORKFLOW_ID,
    created_by_user_id: "u1",
    title: "Revisable Plan",
    objective: "Verify G1 sync",
    active_plan_version_id: activeVersionId,
    status,
    row_version: rowVersion,
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
  };
}

function makePlanVersion(
  id: string,
  versionNumber: number,
  status: string,
  rowVersion: number,
  supersedesId: string | null = null,
) {
  return {
    id,
    workspace_id: "w1",
    project_id: PROJECT_ID,
    workflow_id: WORKFLOW_ID,
    analytical_plan_id: PLAN_ID,
    version_number: versionNumber,
    dataset_version_id: VERSION_ID,
    dataset_sha256: "a".repeat(64),
    assumptions: ["Clean synthetic data"],
    expected_outputs: ["Summary stats"],
    rationale: versionNumber === 2 ? "Switch to cost" : null,
    supersedes_plan_version_id: supersedesId,
    canonical_hash: (versionNumber === 2 ? "c" : "b").repeat(64),
    policy_version_id: "pol-1",
    status,
    created_by_user_id: "u1",
    row_version: rowVersion,
    created_at: "2026-12-23T00:00:00Z",
  };
}

function makePlanDetail(
  planStatus: string,
  planRowVersion: number,
  pvId: string,
  pvNumber: number,
  pvStatus: string,
  pvRowVersion: number,
  column = "sales",
) {
  return {
    plan: makePlanSummary(planStatus, planRowVersion, pvId),
    active_version: makePlanVersion(pvId, pvNumber, pvStatus, pvRowVersion),
    steps: [
      {
        id: STEP1_ID,
        workspace_id: "w1",
        project_id: PROJECT_ID,
        plan_version_id: pvId,
        step_index: 0,
        step_key: "step_1",
        tool_id: "descriptive:summary",
        tool_version: "1.0.0",
        parameters: { column },
        depends_on_step_keys: [],
        rationale: null,
        created_at: "2026-12-23T00:00:00Z",
      },
    ],
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function renderWorkspace(userId = "u1", workspaceId = "w1", projectId = PROJECT_ID) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <AnalyticalWorkspace projectId={projectId} userId={userId} workspaceId={workspaceId} />
      </QueryClientProvider>,
    ),
  };
}

function setupCommonFetch(
  handler: (url: string, init?: RequestInit) => Promise<Response> | Response | null,
) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const custom = await handler(url, init);
    if (custom) return custom;
    if (url.includes("/workflows?") || url.endsWith("/workflows")) {
      return jsonResp({
        items: [
          {
            id: WORKFLOW_ID,
            workspace_id: "w1",
            project_id: PROJECT_ID,
            created_by_user_id: "u1",
            status: "draft",
            stage: "planning_g1",
            row_version: 1,
            created_at: "2026-12-23T00:00:00Z",
            updated_at: "2026-12-23T00:00:00Z",
          },
        ],
        cursor: null,
        limit: 20,
        has_more: false,
      });
    }
    if (url.includes("/datasets?")) {
      return jsonResp({
        items: [
          {
            id: DATASET_ID,
            workspace_id: "w1",
            project_id: PROJECT_ID,
            original_filename: "rev_data.csv",
            source_format: "csv",
            status: "active",
            active_version_id: VERSION_ID,
            row_version: 1,
            created_at: "2026-12-23T00:00:00Z",
            updated_at: "2026-12-23T00:00:00Z",
          },
        ],
        cursor: null,
        limit: 50,
        has_more: false,
      });
    }
    if (url.includes(`/datasets/${DATASET_ID}/versions`)) {
      return jsonResp({
        dataset_id: DATASET_ID,
        items: [
          {
            id: VERSION_ID,
            dataset_id: DATASET_ID,
            workspace_id: "w1",
            project_id: PROJECT_ID,
            version_number: 1,
            parent_version_id: null,
            worksheet_selection_id: null,
            artifact_id: "art-1",
            columns: [{ name: "sales", dtype: "float64", nullable: false }],
            row_count: 4,
            column_count: 2,
            is_restoration: false,
            created_at: "2026-12-23T00:00:00Z",
          },
        ],
      });
    }
    if (url.includes("/schema")) {
      return jsonResp({
        dataset_version_id: VERSION_ID,
        columns: [
          { name: "sales", dtype: "float64", nullable: false },
          { name: "cost", dtype: "float64", nullable: false },
        ],
      });
    }
    if (url.includes("/analytical-tools/")) {
      return jsonResp({
        tool_id: "descriptive:summary",
        version: "1.0.0",
        available_for_manual_plans: true,
        enabled_for_ai_agents: false,
        parameters_schema: {
          type: "object",
          required: ["column"],
          properties: { column: { type: "string" } },
        },
      });
    }
    if (url.endsWith("/analytical-tools")) {
      return jsonResp({
        items: [
          {
            tool_id: "descriptive:summary",
            namespace: "descriptive",
            version: "1.0.0",
            release_scope: "Core MVP",
            materiality_tier: "R1",
            available_for_manual_plans: true,
            enabled_for_ai_agents: false,
            description: "Summary stats",
          },
        ],
        core_mvp_manual_count: 1,
        conditional_v1_disabled_count: 0,
        ai_enabled_count: 0,
      });
    }
    if (url.includes("/executions") || url.includes("/results")) {
      return jsonResp({ items: [], cursor: null, limit: 50, has_more: false });
    }
    return jsonResp({ code: "NOT_FOUND", detail: `Unmocked ${url}`, retryable: false }, 404);
  });
}

describe("AnalyticalWorkspace G1 submission -> revision sync regression (CI #12)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("blocks Revise Active Plan while post-G1 refresh is pending, then submits v2 with updated expected_row_version=2", async () => {
    let stage: "draft" | "pending_review" | "revised" = "draft";
    const delayedRefresh = deferred<Response>();
    let holdNextDetail = false;
    const revisionPayloads: Record<string, unknown>[] = [];

    setupCommonFetch((url, init) => {
      if (url.includes(`/projects/${PROJECT_ID}/analytical-plans`)) {
        return jsonResp({
          items: [
            makePlanSummary(
              stage === "draft" ? "draft" : "pending_review",
              stage === "draft" ? 1 : stage === "pending_review" ? 2 : 3,
              stage === "revised" ? PV2_ID : PV1_ID,
            ),
          ],
          cursor: null,
          limit: 50,
          has_more: false,
        });
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}`)) {
        if (holdNextDetail) {
          holdNextDetail = false;
          return delayedRefresh.promise;
        }
        if (stage === "draft") {
          return jsonResp(makePlanDetail("draft", 1, PV1_ID, 1, "draft", 1));
        }
        if (stage === "pending_review") {
          return jsonResp(makePlanDetail("pending_review", 2, PV1_ID, 1, "pending_review", 2));
        }
        return jsonResp(makePlanDetail("draft", 3, PV2_ID, 2, "draft", 1, "cost"));
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}/versions`)) {
        if (stage === "revised") {
          return jsonResp({
            items: [
              makePlanVersion(PV2_ID, 2, "draft", 1, PV1_ID),
              makePlanVersion(PV1_ID, 1, "superseded", 3, null),
            ],
          });
        }
        return jsonResp({
          items: [
            makePlanVersion(
              PV1_ID,
              1,
              stage === "draft" ? "draft" : "pending_review",
              stage === "draft" ? 1 : 2,
            ),
          ],
        });
      }
      if (url.endsWith(`/plan-versions/${PV1_ID}/review-requests`) && init?.method === "POST") {
        stage = "pending_review";
        holdNextDetail = true;
        return jsonResp(
          {
            id: REQ_ID,
            workspace_id: "w1",
            project_id: PROJECT_ID,
            workflow_id: WORKFLOW_ID,
            gate: "G1",
            target_type: "plan_version",
            target_id: PV1_ID,
            proposal_version: 2,
            canonical_hash: "b".repeat(64),
            dependency_refs: {},
            policy_version_id: "pol-1",
            status: "pending",
            rationale: null,
            row_version: 1,
            created_at: "2026-12-23T00:00:00Z",
            updated_at: "2026-12-23T00:00:00Z",
          },
          201,
        );
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}/revisions`) && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        revisionPayloads.push(body);
        expect(body.expected_row_version).toBe(2);
        stage = "revised";
        return jsonResp(makePlanVersion(PV2_ID, 2, "draft", 1, PV1_ID), 201);
      }
      return null;
    });

    renderWorkspace();

    await waitFor(() =>
      expect(screen.getByText(/Immutable v1 · row_version 1/i)).toBeInTheDocument(),
    );

    // Submit v1 for Gate G1; backend transitions row_version 1 -> 2, refresh is held open.
    fireEvent.click(screen.getByRole("button", { name: /Submit for Gate G1 Review/i }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Syncing Plan…/i })).toBeDisabled(),
    );
    expect(screen.queryByText(/Submitted Gate G1 review request/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Revision Mode:/i)).not.toBeInTheDocument();

    // Release delayed authoritative plan refresh returning row_version=2.
    delayedRefresh.resolve(jsonResp(makePlanDetail("pending_review", 2, PV1_ID, 1, "pending_review", 2)));

    await waitFor(() =>
      expect(screen.getByText(/Submitted Gate G1 review request/i)).toBeInTheDocument(),
    );
    await waitFor(() =>
      expect(screen.getByText(/Immutable v1 · row_version 2/i)).toBeInTheDocument(),
    );

    const reviseBtn = screen.getByRole("button", { name: /Revise Active Plan/i });
    expect(reviseBtn).toBeEnabled();
    fireEvent.click(reviseBtn);

    expect(screen.getByText(/based on immutable v1, row_version 2/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Save Immutable Revision v2/i }));

    await waitFor(() =>
      expect(screen.getByText(/Created immutable revision v2/i)).toBeInTheDocument(),
    );
    expect(revisionPayloads).toHaveLength(1);
    expect(revisionPayloads[0]?.expected_row_version).toBe(2);
    expect(screen.getByText(/superseded \(non-executable\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Immutable v2 · row_version 3/i)).toBeInTheDocument();
  });

  it("blocks revision editing when post-G1 refresh fails until Reload Latest Plan succeeds without resubmitting G1", async () => {
    let stage: "draft" | "pending_review" = "draft";
    let failNextDetail = false;
    let g1PostCalls = 0;

    setupCommonFetch((url, init) => {
      if (url.includes(`/projects/${PROJECT_ID}/analytical-plans`)) {
        return jsonResp({
          items: [makePlanSummary(stage, stage === "draft" ? 1 : 2, PV1_ID)],
          cursor: null,
          limit: 50,
          has_more: false,
        });
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}`)) {
        if (failNextDetail) {
          failNextDetail = false;
          return jsonResp({ code: "SERVER_ERROR", detail: "Transient outage", retryable: true }, 500);
        }
        return jsonResp(
          makePlanDetail(
            stage,
            stage === "draft" ? 1 : 2,
            PV1_ID,
            1,
            stage,
            stage === "draft" ? 1 : 2,
          ),
        );
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}/versions`)) {
        return jsonResp({
          items: [makePlanVersion(PV1_ID, 1, stage, stage === "draft" ? 1 : 2)],
        });
      }
      if (url.endsWith(`/plan-versions/${PV1_ID}/review-requests`) && init?.method === "POST") {
        g1PostCalls += 1;
        stage = "pending_review";
        failNextDetail = true;
        return jsonResp(
          {
            id: REQ_ID,
            workspace_id: "w1",
            project_id: PROJECT_ID,
            workflow_id: WORKFLOW_ID,
            gate: "G1",
            target_type: "plan_version",
            target_id: PV1_ID,
            proposal_version: 2,
            canonical_hash: "b".repeat(64),
            dependency_refs: {},
            policy_version_id: "pol-1",
            status: "pending",
            rationale: null,
            row_version: 1,
            created_at: "2026-12-23T00:00:00Z",
            updated_at: "2026-12-23T00:00:00Z",
          },
          201,
        );
      }
      return null;
    });

    renderWorkspace();
    await waitFor(() =>
      expect(screen.getByText(/Immutable v1 · row_version 1/i)).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: /Submit for Gate G1 Review/i }));

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/Sync Error/i));
    expect(screen.getByRole("button", { name: /Revise Active Plan/i })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /Reload Latest Plan/i }));

    await waitFor(() =>
      expect(screen.getByText(/Immutable v1 · row_version 2/i)).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: /Revise Active Plan/i })).toBeEnabled();
    expect(g1PostCalls).toBe(1);
  });

  it("refreshes results once when initial empty results GET races ahead of terminal succeeded execution", async () => {
    const EXEC_ID = "abababab-abab-4aba-8aba-abababababab";
    const RESULT_ID = "cdcdcdcd-cdcd-4cdc-8cdc-cdcdcdcdcdcd";
    const JOB_ID = "efefefef-efef-4efe-8efe-efefefefefef";
    const OTHER_PROJECT_ID = "12121212-1212-4121-8121-121212121212";
    let resultsCallsForWorkflow = 0;

    setupCommonFetch((url) => {
      if (url.includes(`/projects/${PROJECT_ID}/analytical-plans`)) {
        return jsonResp({
          items: [makePlanSummary("completed", 4, PV1_ID)],
          cursor: null,
          limit: 50,
          has_more: false,
        });
      }
      if (url.includes(`/projects/${OTHER_PROJECT_ID}/analytical-plans`)) {
        return jsonResp({ items: [], cursor: null, limit: 50, has_more: false });
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}`)) {
        return jsonResp(makePlanDetail("completed", 4, PV1_ID, 1, "completed", 4));
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}/versions`)) {
        return jsonResp({ items: [makePlanVersion(PV1_ID, 1, "completed", 4)] });
      }
      if (url.endsWith(`/workflows/${WORKFLOW_ID}/executions`)) {
        return jsonResp({
          items: [
            {
              id: EXEC_ID,
              workspace_id: "w1",
              project_id: PROJECT_ID,
              workflow_id: WORKFLOW_ID,
              job_id: JOB_ID,
              plan_version_id: PV1_ID,
              plan_step_id: STEP1_ID,
              dataset_version_id: VERSION_ID,
              approval_request_id: REQ_ID,
              created_by_user_id: "u1",
              tool_id: "descriptive:summary",
              tool_version: "1.0.0",
              parameters: { column: "sales" },
              status: "succeeded",
              fencing_token: 2,
              error_code: null,
              error_detail: null,
              created_at: "2026-12-23T00:00:00Z",
              started_at: "2026-12-23T00:00:01Z",
              completed_at: "2026-12-23T00:00:02Z",
            },
          ],
        });
      }
      if (url.endsWith(`/workflows/${WORKFLOW_ID}/results`)) {
        resultsCallsForWorkflow += 1;
        if (resultsCallsForWorkflow === 1) {
          return jsonResp({ items: [] });
        }
        return jsonResp({
          items: [
            {
              id: RESULT_ID,
              workspace_id: "w1",
              project_id: PROJECT_ID,
              workflow_id: WORKFLOW_ID,
              tool_execution_id: EXEC_ID,
              plan_version_id: PV1_ID,
              dataset_version_id: VERSION_ID,
              dataset_sha256: "a".repeat(64),
              tool_id: "descriptive:summary",
              tool_version: "1.0.0",
              method_name: "Descriptive Summary",
              valid_sample_count: 4,
              values: { mean: 250 },
              units: {},
              undefined_explanations: [],
              warnings: [],
              reproducibility: { code_revision: "phase-4.15-local" },
              governance_status: "pending_gate",
              result_sha256: "d".repeat(64),
              interpretation_disclaimer: "Not a G3-approved insight.",
              created_at: "2026-12-23T00:00:02Z",
            },
          ],
        });
      }
      if (url.includes(`/projects/${OTHER_PROJECT_ID}/workflows`)) {
        return jsonResp({ items: [], cursor: null, limit: 20, has_more: false });
      }
      if (url.includes(`/projects/${OTHER_PROJECT_ID}/datasets`)) {
        return jsonResp({ items: [], cursor: null, limit: 50, has_more: false });
      }
      return null;
    });

    const { rerender, client } = renderWorkspace("u1", "w1", PROJECT_ID);

    await waitFor(() =>
      expect(screen.getByText(/pending_gate \(not G3 approved\)/i)).toBeInTheDocument(),
    );
    expect(screen.getByText("250")).toBeInTheDocument();
    // Wait briefly to ensure the one-shot terminal invalidation does not loop.
    await new Promise((r) => setTimeout(r, 80));
    expect(resultsCallsForWorkflow).toBe(2);

    // Switching project scope isolates cached results cleanly.
    rerender(
      <QueryClientProvider client={client}>
        <AnalyticalWorkspace projectId={OTHER_PROJECT_ID} userId="u1" workspaceId="w1" />
      </QueryClientProvider>,
    );
    await waitFor(() =>
      expect(screen.queryByText(/pending_gate \(not G3 approved\)/i)).not.toBeInTheDocument(),
    );
    await waitFor(() =>
      expect(screen.getByText(/No analytical results yet/i)).toBeInTheDocument(),
    );
  });

  it("retains 409 STALE_VERSION_CONFLICT recovery without auto-retry and clears state on scope change", async () => {
    let revisionCalls = 0;

    setupCommonFetch((url, init) => {
      if (url.includes(`/projects/${PROJECT_ID}/analytical-plans`)) {
        return jsonResp({
          items: [makePlanSummary("pending_review", 2, PV1_ID)],
          cursor: null,
          limit: 50,
          has_more: false,
        });
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}`)) {
        return jsonResp(makePlanDetail("pending_review", 2, PV1_ID, 1, "pending_review", 2));
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}/versions`)) {
        return jsonResp({ items: [makePlanVersion(PV1_ID, 1, "pending_review", 2)] });
      }
      if (url.endsWith(`/analytical-plans/${PLAN_ID}/revisions`) && init?.method === "POST") {
        revisionCalls += 1;
        return jsonResp(
          {
            code: "STALE_VERSION_CONFLICT",
            detail: "Analytical plan row_version mismatch; reload latest plan state.",
            retryable: false,
          },
          409,
        );
      }
      if (url.includes("/projects/")) {
        return jsonResp({ items: [], cursor: null, limit: 50, has_more: false });
      }
      return null;
    });

    const { rerender, client } = renderWorkspace("u1", "w1", PROJECT_ID);
    await waitFor(() =>
      expect(screen.getByText(/Immutable v1 · row_version 2/i)).toBeInTheDocument(),
    );

    fireEvent.click(screen.getByRole("button", { name: /Revise Active Plan/i }));
    expect(screen.getByText(/Revision Mode:/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Save Immutable Revision v2/i }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/STALE_VERSION_CONFLICT/i),
    );
    expect(revisionCalls).toBe(1);
    expect(screen.getByRole("button", { name: /Reload Latest Plan/i })).toBeVisible();

    // Switching identity/workspace scope clears open revision and conflict state cleanly.
    rerender(
      <QueryClientProvider client={client}>
        <AnalyticalWorkspace projectId="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" userId="u2" workspaceId="w2" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.queryByText(/Revision Mode:/i)).not.toBeInTheDocument());
    expect(screen.queryByText(/STALE_VERSION_CONFLICT/i)).not.toBeInTheDocument();
  });
});
