import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AnalyticalResultCard } from "@/components/analytical/analytical-results-view";
import { SchemaParameterEditor } from "@/components/analytical/schema-param-editor";
import { ToolPicker } from "@/components/analytical/tool-picker";
import {
  buildInitialParamsFromSchema,
  buildManualCategorySummaries,
  filterTools,
  validateParametersAgainstSchema,
  type JsonSchemaObject,
} from "@/lib/analytical/tool-catalog";
import type { AnalyticalResultRead, AnalyticalToolRead } from "@/types/analytical";
import catalogFixture from "./fixtures/analytical-schemas-56.json";

const ALL_TOOLS = catalogFixture.tools as readonly AnalyticalToolRead[];
const ALL_SCHEMAS = catalogFixture.schemas as Readonly<Record<string, JsonSchemaObject>>;

function renderWithQuery(node: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    client,
    ...render(<QueryClientProvider client={client}>{node}</QueryClientProvider>),
  };
}

function makeResult(
  toolId: string,
  values: Record<string, unknown>,
  overrides: Partial<AnalyticalResultRead> = {},
): AnalyticalResultRead {
  return {
    id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    workspace_id: "w1",
    project_id: "p1",
    workflow_id: "wf1",
    tool_execution_id: "ex1",
    plan_version_id: "pv1",
    dataset_version_id: "dv1",
    dataset_sha256: "a".repeat(64),
    tool_id: toolId,
    tool_version: "1.0.0",
    method_name: `Method for ${toolId}`,
    valid_sample_count: 10,
    values,
    units: {},
    undefined_explanations: [],
    warnings: [],
    reproducibility: { code_revision: "phase-6.6-test" },
    governance_status: "pending_gate",
    result_sha256: "b".repeat(64),
    interpretation_disclaimer: "Not a G3-approved insight.",
    created_at: "2027-01-02T00:00:00Z",
    ...overrides,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Phase 6.6 Catalogue, 56-Tool Schema Compatibility & Governance UI", () => {
  it("verifies exact 87-tool catalog breakdown and all 56 manual tools are selectable", () => {
    const manual = ALL_TOOLS.filter((t) => t.available_for_manual_plans);
    const nonPlan = ALL_TOOLS.filter((t) => !t.available_for_manual_plans);
    expect(ALL_TOOLS).toHaveLength(87);
    expect(manual).toHaveLength(56);
    expect(nonPlan).toHaveLength(31);
    expect(manual.filter((t) => t.release_scope === "Core MVP")).toHaveLength(24);
    expect(manual.filter((t) => t.release_scope === "Conditional V1")).toHaveLength(32);
    expect(ALL_TOOLS.every((t) => !t.enabled_for_ai_agents)).toBe(true);

    const summaries = buildManualCategorySummaries(ALL_TOOLS);
    expect(summaries.reduce((acc, s) => acc + s.count, 0)).toBe(56);
    expect(summaries.map((s) => s.namespace)).toEqual([
      "business",
      "correlation",
      "descriptive",
      "eda",
      "ml",
      "preprocessing",
      "regression",
      "statistics",
    ]);

    const onSelect = vi.fn();
    render(
      <ToolPicker
        tools={ALL_TOOLS}
        stepLabel="Step 1"
        selectedToolId="descriptive:summary"
        onSelectTool={onSelect}
      />,
    );

    const select = screen.getByLabelText("Step 1 tool") as HTMLSelectElement;
    const enabledOptions = Array.from(select.querySelectorAll("option:not([disabled])")).map(
      (opt) => opt.getAttribute("value"),
    );
    const disabledOptions = Array.from(select.querySelectorAll("option[disabled]"));
    expect(enabledOptions).toHaveLength(56);
    expect(disabledOptions).toHaveLength(31);
    for (const tool of manual) {
      expect(enabledOptions).toContain(tool.tool_id);
    }

    // Search & scope filter + verified-only governance metadata (no inferred gate claims)
    fireEvent.click(screen.getByRole("button", { name: /Conditional V1 \(32\)/i }));
    expect(screen.getByText(/Showing 32 of 56 manual tools/i)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Step 1 search tools"), { target: { value: "kmeans" } });
    expect(screen.getByText(/Showing 1 of 56 manual tools/i)).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "ml:kmeans" } });
    expect(onSelect).toHaveBeenCalledWith("ml:kmeans");
  });

  it("validates compatibility across ALL 56 live backend JSON schemas without fabricating required defaults", () => {
    const manualIds = Object.keys(ALL_SCHEMAS);
    expect(manualIds).toHaveLength(56);

    for (const toolId of manualIds) {
      const schema = ALL_SCHEMAS[toolId]!;
      const initial = buildInitialParamsFromSchema(schema);
      const required = schema.required ?? [];
      for (const reqKey of required) {
        const prop = schema.properties?.[reqKey];
        const hasBackendDefault = Boolean(
          prop && Object.prototype.hasOwnProperty.call(prop, "default"),
        );
        if (!hasBackendDefault) {
          // MUST NOT fabricate valid defaults for required fields without backend default!
          expect(Object.prototype.hasOwnProperty.call(initial, reqKey), `${toolId}.${reqKey}`).toBe(
            false,
          );
        }
      }
      const check = validateParametersAgainstSchema(initial, schema);
      const missingReq = required.filter(
        (k) => !Object.prototype.hasOwnProperty.call(initial, k),
      );
      if (missingReq.length > 0) {
        expect(check.valid, `${toolId} should require missing fields`).toBe(false);
        for (const k of missingReq) {
          expect(check.fieldErrors[k]).toBeDefined();
        }
      }
    }

    // Exclusive bounds enforcement (test_fraction strictly in (0.05, 0.5))
    const rfSchema = ALL_SCHEMAS["ml:random_forest"]!;
    const badBound = validateParametersAgainstSchema(
      { target_column: "y", feature_columns: ["x1"], seed: 42, test_fraction: 0.05 },
      rfSchema,
    );
    expect(badBound.valid).toBe(false);
    expect(badBound.fieldErrors.test_fraction).toContain("> 0.05");

    // Predictor vs role overlap warning
    const overlap = validateParametersAgainstSchema(
      { target_column: "y", feature_columns: ["x1", "y"], seed: 42 },
      rfSchema,
    );
    expect(overlap.warnings.some((w) => w.includes("target_column"))).toBe(true);

    // Explicit null vs omitted preservation
    const nullCheck = validateParametersAgainstSchema(
      { target_column: "y", feature_columns: ["x1"], seed: 42, group_column: null },
      rfSchema,
    );
    expect(nullCheck.fieldErrors.group_column).toBeUndefined();

    // Filtering helper respects scope & category together
    expect(
      filterTools(ALL_TOOLS, { search: "", namespace: "preprocessing", scope: "Conditional V1" }),
    ).toHaveLength(2);
  });

  it("preserves explicit null vs omit controls and prevents stale schema responses from overwriting params", async () => {
    const onChange = vi.fn();
    let resolveSlow!: (res: Response) => void;
    const slowPromise = new Promise<Response>((res) => {
      resolveSlow = res;
    });

    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = String(input);
      if (url.includes("ml%3Akmeans") || url.includes("ml:kmeans")) {
        return slowPromise;
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            tool_id: "statistics:ttest_one_sample",
            version: "1.0.0",
            available_for_manual_plans: true,
            enabled_for_ai_agents: false,
            parameters_schema: ALL_SCHEMAS["statistics:ttest_one_sample"],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const { rerender } = renderWithQuery(
      <SchemaParameterEditor
        userId="u1"
        workspaceId="w1"
        toolId="ml:kmeans"
        stepLabel="Step 1"
        paramsJson="{}"
        onChangeParamsJson={onChange}
        seedToken="t1"
        columnMetadata={[{ name: "x", dtype: "DOUBLE" }]}
      />,
    );

    // Switch immediately to ttest before kmeans resolves
    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SchemaParameterEditor
          userId="u1"
          workspaceId="w1"
          toolId="statistics:ttest_one_sample"
          stepLabel="Step 1"
          paramsJson='{"column":"x","population_mean":10}'
          onChangeParamsJson={onChange}
          seedToken={null}
          columnMetadata={[{ name: "x", dtype: "DOUBLE" }]}
        />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Schema-driven parameters/i)).toBeInTheDocument();

    // Now resolve stale kmeans response -> MUST NOT call onChange with kmeans defaults!
    resolveSlow(
      new Response(
        JSON.stringify({
          tool_id: "ml:kmeans",
          version: "1.0.0",
          available_for_manual_plans: true,
          enabled_for_ai_agents: false,
          parameters_schema: ALL_SCHEMAS["ml:kmeans"],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await waitFor(() => {
      expect(onChange).not.toHaveBeenCalled();
    });
  });

  it("renders all 7 specialized result families faithfully while keeping pending_gate/blocked explicit", () => {
    const cases: Array<{ name: string; result: AnalyticalResultRead; expected: RegExp }> = [
      {
        name: "business",
        result: makeResult("business:contribution", {
          total_value: 1000,
          unit: "USD",
          items: [{ category: "North", value: 600, contribution_share: 0.6, contribution_pct: 60 }],
        }),
        expected: /Contribution share/i,
      },
      {
        name: "statistics",
        result: makeResult("statistics:ttest_welch", {
          null_hypothesis: "Mean difference equals zero.",
          statistic: 2.5,
          p_value: 0.02,
          alpha: 0.05,
          df: 12.3,
          method_used: "welch",
          confidence_interval: { lower: 0.4, upper: 3.1, sidedness: "two-sided" },
          effect_size: { cohens_d: 0.8 },
        }),
        expected: /Mean difference equals zero/i,
      },
      {
        name: "regression",
        result: makeResult("regression:linear_simple", {
          evaluation_scope: "in_sample_inference_only",
          inference_convention: "conventional_ols_homoscedastic_normal",
          coefficients: [{ term: "x", estimate: 2.2, std_error: 0.28, t_statistic: 7.8, p_value: 0.01 }],
          fit_metrics: { r2: 0.968, adjusted_r2: 0.952 },
        }),
        expected: /in_sample_inference_only/i,
      },
      {
        name: "scaling",
        result: makeResult("preprocessing:standard_scale", {
          material_transformation_persisted: false,
          required_gates: ["G1", "G2"],
          fitted_on: "training_partition_only",
          n_train: 8,
          n_eval: 2,
          constant_features_skipped: ["const_col"],
          parameters: [{ feature: "x", status: "fitted_train_only", train_mean: 20, train_std_ddof0: 5 }],
        }),
        expected: /Backend required gates: G1, G2/i,
      },
      {
        name: "classification",
        result: makeResult("ml:random_forest", {
          n_train: 60,
          n_eval: 20,
          positive_class: "pos",
          seed: 42,
          threads_limited_to: 1,
          serialization_disabled: true,
          baseline_method: "majority_class_train_only",
          model_metrics: {
            n: 20,
            accuracy: 0.95,
            roc_auc: 0.98,
            roc_auc_status: "evaluated",
            labels: ["neg", "pos"],
            confusion_matrix: [
              [9, 1],
              [0, 10],
            ],
          },
          baseline_metrics: { n: 20, accuracy: 0.5, roc_auc: 0.5, roc_auc_status: "evaluated" },
        }),
        expected: /Actual \\ Pred/i,
      },
      {
        name: "clustering",
        result: makeResult("ml:kmeans", {
          n_samples: 80,
          n_clusters_observed: 2,
          inertia: 12.5,
          silhouette_score: 0.91,
          silhouette_subsampled: true,
          silhouette_sample_size_used: 50,
          davies_bouldin_score: 0.14,
          calinski_harabasz_score: 512.0,
          scale_features: "standard",
          labels_are_arbitrary_nominal: true,
          cluster_distribution: [
            { cluster_label: "0", count: 40, proportion: 0.5 },
            { cluster_label: "1", count: 40, proportion: 0.5 },
          ],
          cluster_centers_in_clustering_space: [{ cluster_label: "0", center: { x: -1.0 } }],
        }),
        expected: /nominal labels — not rankings/i,
      },
      {
        name: "forecasting",
        result: makeResult(
          "ml:forecast_moving_average",
          {
            n_train: 10,
            horizon: 2,
            forecast_mode: "fixed_origin",
            seasonal_period: 1,
            model_metrics: { n: 2, mae: 1.5, rmse: 1.6, mase: 0.5, mase_denominator_train_only: 3.0 },
            baseline_metrics: { n: 2, mae: 2.0, rmse: 2.1, mase: 0.67, mase_denominator_train_only: 3.0 },
            forecasts: [
              { timestamp: "2026-01-11", actual: 20, forecast: 18.5, baseline_naive: 18 },
            ],
          },
          { governance_status: "blocked" },
        ),
        expected: /mase_denominator_train_only/i,
      },
    ];

    for (const tc of cases) {
      const { unmount } = renderWithQuery(
        <AnalyticalResultCard userId="u1" workspaceId="w1" result={tc.result} />,
      );
      expect(screen.getByText(tc.expected), tc.name).toBeInTheDocument();
      const expectedBadge =
        tc.result.governance_status === "blocked"
          ? /blocked \(validation failure\)/i
          : /pending_gate \(not G3 approved\)/i;
      expect(screen.getByText(expectedBadge), tc.name).toBeInTheDocument();
      expect(screen.queryByText(/^approved$/i), tc.name).not.toBeInTheDocument();
      unmount();
    }
  });
});
