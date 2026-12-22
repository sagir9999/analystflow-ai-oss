import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnalyticalResultCard } from "@/components/analytical/analytical-results-view";
import { SchemaParameterEditor } from "@/components/analytical/schema-param-editor";
import { G2ApprovalPanel } from "@/components/preprocessing/g2-approval-panel";
import type { AnalyticalResultRead } from "@/types/analytical";
import type { ApprovalRequestRecord } from "@/types/preprocessing";

const SAMPLE_RESULT: AnalyticalResultRead = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  workspace_id: "00000000-0000-0000-0000-000000000001",
  project_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  workflow_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
  tool_execution_id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
  plan_version_id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
  dataset_version_id: "ffffffff-ffff-4fff-8fff-ffffffffffff",
  dataset_sha256: "a".repeat(64),
  tool_id: "correlation:pearson",
  tool_version: "1.0.0",
  method_name: "Pearson Product-Moment Correlation",
  valid_sample_count: 5,
  values: { pearson_r: 1.0, paired_count: 5, excluded_rows: 0 },
  units: {},
  undefined_explanations: [{ metric_name: "slope", reason: "Not part of correlation output." }],
  warnings: [
    {
      code: "CORRELATION_NOT_CAUSATION",
      message: "Association does not establish causation.",
      non_dismissible: true,
    },
  ],
  reproducibility: { code_revision: "phase-4.11-local" },
  governance_status: "pending_gate",
  result_sha256: "b".repeat(64),
  interpretation_disclaimer: "Not a G3-approved insight.",
  created_at: "2026-12-22T00:00:00Z",
};

const G1_REQUEST: ApprovalRequestRecord = {
  id: "12121212-1212-4212-8212-121212121212",
  workspace_id: "00000000-0000-0000-0000-000000000001",
  project_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  workflow_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
  gate: "G1",
  target_type: "plan_version",
  target_id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
  proposal_version: 1,
  canonical_hash: "c".repeat(64),
  dependency_refs: { step_count: 2 },
  policy_version_id: "34343434-3434-4434-8434-343434343434",
  status: "pending",
  rationale: "Review plan v1",
  row_version: 1,
  created_at: "2026-12-22T00:00:00Z",
  updated_at: "2026-12-22T00:00:00Z",
};

function renderWithQuery(node: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

describe("Phase 4.12 Analytical Results & Gate G1 UI", () => {
  it("renders pending_gate governance badge, non-dismissible warning, undefined metric, and JSON export link", () => {
    renderWithQuery(
      <AnalyticalResultCard userId="u1" workspaceId="w1" result={SAMPLE_RESULT} />,
    );
    expect(screen.getByText(/pending_gate \(not G3 approved\)/i)).toBeInTheDocument();
    expect(screen.getByText(/CORRELATION_NOT_CAUSATION/i)).toBeInTheDocument();
    expect(screen.getByText(/Not a G3-approved insight/i)).toBeInTheDocument();
    expect(screen.getByText(/Not part of correlation output/i)).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /JSON Export/i });
    expect(link).toHaveAttribute(
      "href",
      `/api/bff/v1/analytical-results/${SAMPLE_RESULT.id}/download`,
    );
  });

  it("renders blocked status for critical validation failures", () => {
    renderWithQuery(
      <AnalyticalResultCard
        userId="u1"
        workspaceId="w1"
        result={{ ...SAMPLE_RESULT, governance_status: "blocked" }}
      />,
    );
    expect(screen.getByText(/blocked \(validation failure\)/i)).toBeInTheDocument();
  });

  it("requires explicit confirmation checkbox before approving Gate G1", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ approval_request_id: G1_REQUEST.id, items: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    renderWithQuery(
      <G2ApprovalPanel userId="u1" workspaceId="w1" approvalRequest={G1_REQUEST} />,
    );
    expect(
      screen.getByText(/Approving Gate G1 authorizes and atomically queues/i),
    ).toBeInTheDocument();
    const submitBtn = screen.getByRole("button", { name: /Record G1 Decision/i });
    expect(submitBtn).toBeDisabled();

    const checkbox = screen.getByRole("checkbox");
    fireEvent.click(checkbox);
    expect(submitBtn).not.toBeDisabled();
  });

  it("renders schema-driven parameter controls and toggles raw JSON mode", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          tool_id: "eda:correlation_matrix",
          version: "1.0.0",
          available_for_manual_plans: true,
          enabled_for_ai_agents: false,
          parameters_schema: {
            type: "object",
            required: ["columns"],
            properties: {
              columns: { type: "array", items: { type: "string" } },
              method: { type: "string", enum: ["pearson", "spearman"], default: "pearson" },
              include_diag: { type: "boolean", default: true },
              min_pairs: { type: "integer", minimum: 2, maximum: 1000 },
            },
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    const onChange = vi.fn();
    renderWithQuery(
      <SchemaParameterEditor
        userId="u1"
        workspaceId="w1"
        toolId="eda:correlation_matrix"
        stepLabel="Step 1"
        paramsJson='{"columns": ["x", "y"], "method": "pearson", "include_diag": true, "min_pairs": 5}'
        onChangeParamsJson={onChange}
        columnSuggestions={["x", "y", "z"]}
      />,
    );

    expect(await screen.findByText(/Schema-driven parameters \(4 fields\)/i)).toBeInTheDocument();
    const methodSelect = screen.getByLabelText(/method/i) as HTMLSelectElement;
    fireEvent.change(methodSelect, { target: { value: "spearman" } });
    expect(onChange).toHaveBeenCalledWith(expect.stringContaining('"method": "spearman"'));

    const minPairsInput = screen.getByLabelText(/min_pairs/i) as HTMLInputElement;
    fireEvent.change(minPairsInput, { target: { value: "10" } });
    expect(onChange).toHaveBeenCalledWith(expect.stringContaining('"min_pairs": 10'));

    const checkbox = screen.getByLabelText(/include_diag/i) as HTMLInputElement;
    fireEvent.click(checkbox);
    expect(onChange).toHaveBeenCalledWith(expect.stringContaining('"include_diag": false'));

    fireEvent.click(screen.getByRole("button", { name: /Edit Raw JSON/i }));
    expect(screen.getByLabelText("Step 1 parameters JSON")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Use Schema Controls/i }));
    expect(screen.getByText(/Schema-driven parameters \(4 fields\)/i)).toBeInTheDocument();
  });

  it("renders non-executable notice for superseded G1 approval request", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ approval_request_id: G1_REQUEST.id, items: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    renderWithQuery(
      <G2ApprovalPanel
        userId="u1"
        workspaceId="w1"
        approvalRequest={{ ...G1_REQUEST, status: "superseded" }}
      />,
    );
    expect(screen.getAllByText("superseded").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/no longer accepts decisions/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Record G1 Decision/i })).not.toBeInTheDocument();
  });
});
