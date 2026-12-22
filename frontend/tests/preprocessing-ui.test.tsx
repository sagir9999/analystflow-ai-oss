import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { AppProviders } from "@/components/providers/app-providers";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { G2ApprovalPanel } from "@/components/preprocessing/g2-approval-panel";
import {
  ENABLED_PREPROCESSING_TOOLS,
  PREPROCESSING_TOOL_CATALOG,
} from "@/components/preprocessing/tool-catalog";
import { TransformationPreviewPanel } from "@/components/preprocessing/transformation-preview-panel";
import { queryKeys } from "@/lib/query/keys";
import type {
  ApprovalRequestRecord,
  TransformationPreview,
  TransformationProposal,
} from "@/types/preprocessing";

function makeClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
}

describe("Phase 4.9 Preprocessing & G2 Governance Components", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("exposes exactly 12 enabled Core MVP tools and disables Conditional V1 scaling tools", () => {
    expect(ENABLED_PREPROCESSING_TOOLS).toHaveLength(12);
    const disabled = PREPROCESSING_TOOL_CATALOG.filter((t) => !t.enabled).map((t) => t.tool_id);
    expect(disabled).toEqual(["preprocessing:standard_scale", "preprocessing:minmax_scale"]);
  });

  it("scopes TanStack Query keys by userId and workspaceId", () => {
    const a = queryKeys.workflows.list("u1", "w1", "p1", null, 20);
    const b = queryKeys.workflows.list("u2", "w1", "p1", null, 20);
    const c = queryKeys.approvalRequests.list("u1", "w2");
    const d = queryKeys.approvalRequests.list("u1", "w1");
    expect(a).not.toEqual(b);
    expect(c).not.toEqual(d);
  });

  it("differentiates exact full-dataset impacts from sample-only rows in preview panel", () => {
    const proposal: TransformationProposal = {
      id: "prop-1",
      workspace_id: "w-1",
      project_id: "p-1",
      workflow_id: "wf-1",
      dataset_id: "ds-1",
      parent_dataset_version_id: "ver-1",
      proposal_version: 2,
      supersedes_proposal_id: null,
      recipe: [{ tool_id: "preprocessing:impute_mean", column: "amount" }],
      materiality_tier: "R3",
      requires_g2: true,
      g2_skip_justification: null,
      canonical_schema_version: "1.0",
      canonical_hash: "a".repeat(64),
      policy_version_id: "pol-1",
      status: "draft",
      row_version: 1,
      created_at: "2026-12-22T00:00:00Z",
      updated_at: "2026-12-22T00:00:00Z",
    };
    const preview: TransformationPreview = {
      proposal_id: "prop-1",
      source_dataset_version_id: "ver-1",
      ordered_recipe: proposal.recipe,
      schema_before: [{ name: "amount", dtype: "DOUBLE", nullable: true }],
      schema_after: [{ name: "amount", dtype: "DOUBLE", nullable: false }],
      rows_before: 100,
      rows_after: 100,
      rows_removed: 0,
      total_cells_changed: 5,
      total_nulls_before: 5,
      total_nulls_after: 0,
      is_exact_full_dataset: true,
      representative_before: [[10], [null]],
      representative_after: [[10], [20]],
      sample_row_count: 2,
      is_sample_representative_only: true,
      step_impacts: [
        {
          step_index: 0,
          tool_id: "preprocessing:impute_mean",
          rows_before: 100,
          rows_after: 100,
          rows_removed: 0,
          cells_changed: 5,
          nulls_before: 5,
          nulls_after: 0,
          materiality_tier: "R3",
          requires_g2: true,
          warnings: ["Imputed 5 missing value(s)."],
          data_loss_detected: false,
          is_exact_full_dataset: true,
        },
      ],
      warnings: ["Imputed 5 missing value(s)."],
      potential_data_loss: false,
      materiality_tier: "R3",
      requires_g2: true,
      g2_skip_justification: null,
      source_modified: false,
    };

    render(<TransformationPreviewPanel proposal={proposal} preview={preview} />);
    expect(screen.getByText("Exact (not sampled)")).toBeInTheDocument();
    expect(screen.getByText("Sample only (not full dataset)")).toBeInTheDocument();
    expect(screen.getByText("Source Modified: No")).toBeInTheDocument();
    expect(screen.getByText("R3 · G2 Required")).toBeInTheDocument();
    expect(screen.getByText("NULL")).toBeInTheDocument();
    expect(screen.getByText("20")).toBeInTheDocument();
  });

  it("renders all 7 G2 decision outcomes and sends Idempotency-Key on decision submit", async () => {
    const req: ApprovalRequestRecord = {
      id: "11111111-1111-4111-8111-111111111111",
      workspace_id: "w-1",
      project_id: "p-1",
      workflow_id: "wf-1",
      gate: "G2",
      target_type: "transformation_proposal",
      target_id: "prop-1",
      proposal_version: 1,
      canonical_hash: "b".repeat(64),
      dependency_refs: {},
      policy_version_id: "pol-1",
      status: "pending",
      rationale: "Review mean imputation",
      row_version: 1,
      created_at: "2026-12-22T00:00:00Z",
      updated_at: "2026-12-22T00:00:00Z",
    };

    let postedIdemKey = "";
    let postedDecision = "";
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/decisions") && init?.method === "POST") {
        const hdrs = (init.headers ?? {}) as Record<string, string>;
        postedIdemKey = hdrs["Idempotency-Key"] ?? "";
        const body = JSON.parse(String(init.body ?? "{}")) as { decision: string };
        postedDecision = body.decision;
        return new Response(
          JSON.stringify({
            id: "dec-1",
            approval_request_id: req.id,
            workspace_id: "w-1",
            project_id: "p-1",
            actor_user_id: "u-1",
            decision: body.decision,
            comments: "Reviewed",
            canonical_hash: req.canonical_hash,
            policy_version_id: "pol-1",
            created_at: "2026-12-22T00:01:00Z",
          }),
          { status: 201, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({ approval_request_id: req.id, items: [] }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    const qc = makeClient();
    render(
      <QueryClientProvider client={qc}>
        <G2ApprovalPanel userId="u-1" workspaceId="w-1" approvalRequest={req} />
      </QueryClientProvider>,
    );

    const select = screen.getByLabelText("Decision Outcome");
    expect(select.querySelectorAll("option")).toHaveLength(7);
    fireEvent.change(select, { target: { value: "reject" } });
    fireEvent.change(screen.getByLabelText(/Reviewer Comments/i), { target: { value: "Reviewed" } });
    fireEvent.click(screen.getByRole("button", { name: "Record G2 Decision" }));

    await waitFor(() => expect(postedDecision).toBe("reject"));
    expect(postedIdemKey.length).toBeGreaterThan(8);
  });

  it("clears workflows, transformations, and approvalRequests caches when scope drops", async () => {
    let activeUser = true;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/health/ready")) {
        return new Response(
          JSON.stringify({
            status: "ready",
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
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/v1/me")) {
        if (!activeUser) {
          return new Response(
            JSON.stringify({
              code: "UNAUTHORIZED",
              detail: "No session",
              request_id: "r1",
              retryable: false,
            }),
            { status: 401, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(
          JSON.stringify({
            user_id: "00000000-0000-0000-0000-000000000001",
            display_name: "Dev",
            status: "active",
            auth_mode: "development_loopback",
            hosted_auth_implemented: false,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/v1/workspaces")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: "00000000-0000-0000-0000-000000000010",
                owner_user_id: "00000000-0000-0000-0000-000000000001",
                name: "Dev WS",
                status: "active",
                row_version: 1,
                created_at: "2026-12-22T00:00:00Z",
                updated_at: "2026-12-22T00:00:00Z",
              },
            ],
            cursor: null,
            limit: 10,
            has_more: false,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    let qcRef: QueryClient | null = null;
    function Probe() {
      const qc = useQueryClient();
      qcRef = qc;
      return (
        <button type="button" onClick={() => void qc.invalidateQueries({ queryKey: queryKeys.identity.me() })}>
          reload-me
        </button>
      );
    }

    render(
      <AppProviders useLiveSession={true}>
        <Probe />
      </AppProviders>,
    );

    await waitFor(() =>
      expect(qcRef?.getQueryData(queryKeys.workspaces.list("00000000-0000-0000-0000-000000000001"))).toBeTruthy(),
    );

    // Seed scoped workflow, transformation preview, and approval caches
    const uid = "00000000-0000-0000-0000-000000000001";
    const wid = "00000000-0000-0000-0000-000000000010";
    qcRef!.setQueryData(queryKeys.workflows.list(uid, wid, "p1", null, 20), { secret: true });
    qcRef!.setQueryData(queryKeys.transformations.preview(uid, wid, "prop1"), { secret: true });
    qcRef!.setQueryData(queryKeys.approvalRequests.list(uid, wid), { secret: true });

    activeUser = false;
    fireEvent.click(screen.getByRole("button", { name: "reload-me" }));

    await waitFor(() => {
      expect(qcRef!.getQueryData(queryKeys.workflows.list(uid, wid, "p1", null, 20))).toBeUndefined();
      expect(qcRef!.getQueryData(queryKeys.transformations.preview(uid, wid, "prop1"))).toBeUndefined();
      expect(qcRef!.getQueryData(queryKeys.approvalRequests.list(uid, wid))).toBeUndefined();
    });
  });
});
