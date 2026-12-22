import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DatasetWorkspace } from "@/components/datasets/dataset-workspace";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import type {
  DatasetProfile,
  DatasetQualityReport,
  DatasetRecord,
  DatasetVersionRecord,
  JobRecord,
} from "@/types/dataset";

const USER_ID = "00000000-0000-0000-0000-000000000001";
const WS_ID = "00000000-0000-0000-0000-000000000001";
const PROJ_ID = "11111111-1111-4111-8111-111111111111";
const DS_CSV_ID = "22222222-2222-4222-8222-222222222222";
const DS_XLSX_ID = "33333333-3333-4333-8333-333333333333";
const VER_1_ID = "44444444-4444-4444-8444-444444444444";
const ART_0_ID = "55555555-5555-4555-8555-555555555555";
const ART_1_ID = "66666666-6666-4666-8666-666666666666";
const JOB_ID = "77777777-7777-4777-8777-777777777777";

function renderWithQuery(ui: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const SAMPLE_CSV_DS: DatasetRecord = {
  id: DS_CSV_ID,
  workspace_id: WS_ID,
  project_id: PROJ_ID,
  original_artifact_id: ART_0_ID,
  source_format: "csv",
  original_filename: "sales_synth.csv",
  status: "active",
  active_version_id: VER_1_ID,
  row_version: 2,
  created_at: "2026-12-21T10:00:00Z",
  updated_at: "2026-12-21T10:00:00Z",
};

const SAMPLE_VERSION: DatasetVersionRecord = {
  id: VER_1_ID,
  dataset_id: DS_CSV_ID,
  workspace_id: WS_ID,
  project_id: PROJ_ID,
  version_number: 1,
  parent_version_id: null,
  worksheet_selection_id: null,
  artifact_id: ART_1_ID,
  columns: [
    { name: "revenue_usd", dtype: "DOUBLE", nullable: true },
    { name: "customer_email", dtype: "VARCHAR", nullable: true },
  ],
  row_count: 6,
  column_count: 2,
  is_restoration: false,
  created_at: "2026-12-21T10:00:00Z",
};

const DISCLAIMER =
  "Automated sensitivity/PII scanning is heuristic and not infallible; deny-by-default privacy restrictions remain active.";

const SAMPLE_PROFILE: DatasetProfile = {
  id: "88888888-8888-4888-8888-888888888888",
  workspace_id: WS_ID,
  project_id: PROJ_ID,
  dataset_id: DS_CSV_ID,
  dataset_version_id: VER_1_ID,
  job_id: JOB_ID,
  row_count: 6,
  column_count: 2,
  exact_duplicate_rows: 1,
  duplicate_row_rate: 0.1667,
  rows_with_missing_count: 1,
  total_missing_cells: 1,
  constant_column_count: 0,
  empty_column_count: 0,
  potential_pii_column_count: 1,
  quality_status: "warnings",
  sensitivity_disclaimer: DISCLAIMER,
  computed_at: "2026-12-21T10:01:00Z",
  columns: [
    {
      name: "revenue_usd",
      duckdb_dtype: "DOUBLE",
      logical_type: "float",
      nullable: true,
      non_null_count: 5,
      missing_count: 1,
      missing_rate: 0.1667,
      distinct_count: 4,
      distinct_ratio: 0.8,
      is_empty: false,
      is_constant: false,
      is_all_unique: false,
      is_high_cardinality: false,
      type_ambiguity_flag: false,
      potential_pii: false,
      pii_categories: [],
      pii_detection_basis: "none",
      count: 5,
      sum: 10285.5,
      mean: 2057.1,
      median: 125,
      min_value: 115,
      max_value: 9800,
      range: 9685,
      q25: 120.5,
      q75: 125,
      iqr: 4.5,
      population_variance: 14981140.44,
      sample_variance: 18726425.55,
      population_std_dev: 3870.55,
      sample_std_dev: 4327.4,
      skewness: 1.5,
      outlier_count_iqr: 1,
      outlier_count_zscore: 0,
      histogram: [{ lower: 115, upper: 9800, count: 5 }],
      top_values: [],
      top_values_redacted: false,
      min_timestamp: null,
      max_timestamp: null,
      undefined_explanations: {},
    },
    {
      name: "customer_email",
      duckdb_dtype: "VARCHAR",
      logical_type: "text",
      nullable: true,
      non_null_count: 6,
      missing_count: 0,
      missing_rate: 0,
      distinct_count: 5,
      distinct_ratio: 0.833,
      is_empty: false,
      is_constant: false,
      is_all_unique: false,
      is_high_cardinality: false,
      type_ambiguity_flag: false,
      potential_pii: true,
      pii_categories: ["email"],
      pii_detection_basis: "both",
      count: 6,
      sum: null,
      mean: null,
      median: null,
      min_value: null,
      max_value: null,
      range: null,
      q25: null,
      q75: null,
      iqr: null,
      population_variance: null,
      sample_variance: null,
      population_std_dev: null,
      sample_std_dev: null,
      skewness: null,
      outlier_count_iqr: null,
      outlier_count_zscore: null,
      histogram: [],
      top_values: [],
      top_values_redacted: true,
      min_timestamp: null,
      max_timestamp: null,
      undefined_explanations: {},
    },
  ],
};

const SAMPLE_QUALITY: DatasetQualityReport = {
  dataset_version_id: VER_1_ID,
  dataset_id: DS_CSV_ID,
  job_id: JOB_ID,
  quality_status: "warnings",
  row_count: 6,
  column_count: 2,
  exact_duplicate_rows: 1,
  duplicate_row_rate: 0.1667,
  rows_with_missing_count: 1,
  total_missing_cells: 1,
  empty_columns: [],
  constant_columns: [],
  high_missingness_columns: [],
  any_missingness_columns: ["revenue_usd"],
  outlier_iqr_columns: ["revenue_usd"],
  outlier_zscore_columns: [],
  type_ambiguity_columns: [],
  potential_pii_columns: ["customer_email"],
  flags: [
    {
      code: "POTENTIAL_PII",
      severity: "warning",
      column: "customer_email",
      detail: "Column 'customer_email' flagged for potential sensitivity/PII (email); sample values masked.",
    },
  ],
  sensitivity_disclaimer: DISCLAIMER,
  computed_at: "2026-12-21T10:01:00Z",
};

describe("DatasetWorkspace UI Integration (UI-008 subset)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows honest empty state and rejects unsupported file extension client-side", async () => {
    vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValueOnce({
      items: [],
      cursor: null,
      limit: 10,
      has_more: false,
    });

    renderWithQuery(
      <DatasetWorkspace projectId={PROJ_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );

    expect(await screen.findByText("No datasets uploaded yet")).toBeInTheDocument();

    const input = screen.getByLabelText("Dataset file");
    const badFile = new File(["binary"], "malware.exe", { type: "application/octet-stream" });
    fireEvent.change(input, { target: { files: [badFile] } });

    expect(
      screen.getByText(/Only \.csv and \.xlsx tabular files are supported/i),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Upload Dataset/i })).toBeDisabled();
  });

  it("renders backend upload ProblemDetails error with code and request_id", async () => {
    vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValueOnce({
      items: [],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "uploadDataset").mockRejectedValueOnce(
      new ApiClientError({
        kind: "http",
        status: 422,
        code: "DATASET_INVALID_FORMAT",
        detail: "Macro-enabled workbook rejected.",
        requestId: "req-up-422",
      }),
    );

    renderWithQuery(
      <DatasetWorkspace projectId={PROJ_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );
    await screen.findByText("No datasets uploaded yet");

    const file = new File(["a,b\n1,2\n"], "bad.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    fireEvent.change(screen.getByLabelText("Dataset file"), { target: { files: [file] } });
    fireEvent.click(screen.getByRole("button", { name: /Upload Dataset/i }));

    expect(await screen.findByText(/DATASET_INVALID_FORMAT/)).toBeInTheDocument();
    expect(screen.getByText("Macro-enabled workbook rejected.")).toBeInTheDocument();
    expect(screen.getByText(/req-up-422/)).toBeInTheDocument();
  });

  it("supports XLSX worksheet inspection and selection while preserving V0 note", async () => {
    const xlsxDs: DatasetRecord = {
      ...SAMPLE_CSV_DS,
      id: DS_XLSX_ID,
      source_format: "xlsx",
      original_filename: "workbook.xlsx",
      status: "pending",
      active_version_id: null,
    };

    vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValue({
      items: [xlsxDs],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "listDatasetVersions").mockResolvedValue({
      dataset_id: DS_XLSX_ID,
      items: [],
    });
    vi.spyOn(analystFlowApi, "listDatasetWorksheets").mockResolvedValueOnce({
      dataset_id: DS_XLSX_ID,
      source_format: "xlsx",
      items: [
        { sheet_name: "Summary", sheet_index: 0, estimated_rows: 10, estimated_columns: 4 },
        { sheet_name: "Transactions", sheet_index: 1, estimated_rows: 50, estimated_columns: 8 },
      ],
    });
    const selectSpy = vi.spyOn(analystFlowApi, "selectDatasetWorksheet").mockResolvedValueOnce({
      selection: {
        id: "99999999-9999-4999-8999-999999999999",
        dataset_id: DS_XLSX_ID,
        workspace_id: WS_ID,
        project_id: PROJ_ID,
        sheet_name: "Transactions",
        sheet_index: 1,
        header_row_index: 2,
        parser_summary_json: null,
        created_at: "2026-12-21T10:02:00Z",
      },
      dataset: { ...xlsxDs, status: "active", active_version_id: VER_1_ID },
      version: { ...SAMPLE_VERSION, dataset_id: DS_XLSX_ID, row_count: 47, column_count: 8 },
    });

    renderWithQuery(
      <DatasetWorkspace projectId={PROJ_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );

    expect(await screen.findByText("Transactions")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Select worksheet Transactions"));
    fireEvent.change(screen.getByLabelText(/Header row index/i), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: /Confirm Worksheet & Ingest V1/i }));

    await waitFor(() => {
      expect(selectSpy).toHaveBeenCalledWith(DS_XLSX_ID, {
        sheet_index: 1,
        sheet_name: "Transactions",
        header_row_index: 2,
      });
    });
  });

  it("shows loading state rather than stale empty versions while post-selection refetch is pending", async () => {
    const xlsxDs: DatasetRecord = {
      ...SAMPLE_CSV_DS,
      id: DS_XLSX_ID,
      source_format: "xlsx",
      original_filename: "workbook.xlsx",
      status: "pending",
      active_version_id: null,
    };

    let resolveRefetchVersions!: (value: { dataset_id: string; items: DatasetVersionRecord[] }) => void;
    const listDatasetsSpy = vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValue({
      items: [xlsxDs],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    const listVersionsSpy = vi
      .spyOn(analystFlowApi, "listDatasetVersions")
      .mockResolvedValueOnce({ dataset_id: DS_XLSX_ID, items: [] })
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveRefetchVersions = resolve;
          }),
      );
    vi.spyOn(analystFlowApi, "listDatasetWorksheets").mockResolvedValueOnce({
      dataset_id: DS_XLSX_ID,
      source_format: "xlsx",
      items: [{ sheet_name: "Orders", sheet_index: 0, estimated_rows: 5, estimated_columns: 3 }],
    });
    vi.spyOn(analystFlowApi, "selectDatasetWorksheet").mockResolvedValueOnce({
      selection: {
        id: "99999999-9999-4999-8999-999999999999",
        dataset_id: DS_XLSX_ID,
        workspace_id: WS_ID,
        project_id: PROJ_ID,
        sheet_name: "Orders",
        sheet_index: 0,
        header_row_index: 0,
        parser_summary_json: null,
        created_at: "2026-12-21T10:02:00Z",
      },
      dataset: { ...xlsxDs, status: "active", active_version_id: VER_1_ID },
      version: { ...SAMPLE_VERSION, dataset_id: DS_XLSX_ID, row_count: 4, column_count: 3 },
    });

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");

    render(
      <QueryClientProvider client={queryClient}>
        <DatasetWorkspace projectId={PROJ_ID} userId={USER_ID} workspaceId={WS_ID} />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Orders")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Confirm Worksheet & Ingest V1/i }));

    // While the versions refetch is still pending, stale empty state must not be shown.
    expect(await screen.findByText("Loading dataset versions")).toBeInTheDocument();
    expect(screen.queryByText("No materialized V1 versions yet")).not.toBeInTheDocument();

    // Ensure no broad redundant `queryKeys.datasets.all` invalidation was issued.
    const invalidatedKeys = invalidateSpy.mock.calls.map((args) => args[0]?.queryKey);
    expect(invalidatedKeys).not.toContainEqual(["datasets"]);

    listDatasetsSpy.mockResolvedValue({
      items: [{ ...xlsxDs, status: "active", active_version_id: VER_1_ID }],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    resolveRefetchVersions({
      dataset_id: DS_XLSX_ID,
      items: [{ ...SAMPLE_VERSION, dataset_id: DS_XLSX_ID, row_count: 4, column_count: 3 }],
    });

    expect(await screen.findByText("4 × 3")).toBeInTheDocument();
    expect(listVersionsSpy).toHaveBeenCalledTimes(2);
  });

  it("renders schema, profiling job status/attempts, PII redaction, quality flags, and honest row-preview note", async () => {
    const queuedJob: JobRecord = {
      id: JOB_ID,
      workspace_id: WS_ID,
      project_id: PROJ_ID,
      workflow_id: null,
      dataset_version_id: VER_1_ID,
      job_type: "profile_dataset_version",
      status: "queued",
      fencing_token: 1,
      attempt_count: 0,
      max_attempts: 3,
      error_code: null,
      error_detail: null,
      status_url: `/api/v1/jobs/${JOB_ID}`,
      created_at: "2026-12-21T10:00:30Z",
      started_at: null,
      completed_at: null,
      updated_at: "2026-12-21T10:00:30Z",
    };

    vi.spyOn(analystFlowApi, "listProjectDatasets").mockResolvedValue({
      items: [SAMPLE_CSV_DS],
      cursor: null,
      limit: 10,
      has_more: false,
    });
    vi.spyOn(analystFlowApi, "listDatasetVersions").mockResolvedValue({
      dataset_id: DS_CSV_ID,
      items: [SAMPLE_VERSION],
    });
    vi.spyOn(analystFlowApi, "getDatasetVersionSchema").mockResolvedValue({
      dataset_version_id: VER_1_ID,
      dataset_id: DS_CSV_ID,
      version_number: 1,
      row_count: 6,
      column_count: 2,
      profiled: true,
      columns: [
        {
          name: "revenue_usd",
          dtype: "DOUBLE",
          nullable: true,
          logical_type: "float",
          type_ambiguity_flag: false,
          potential_pii: false,
        },
        {
          name: "customer_email",
          dtype: "VARCHAR",
          nullable: true,
          logical_type: "text",
          type_ambiguity_flag: false,
          potential_pii: true,
        },
      ],
    });
    vi.spyOn(analystFlowApi, "getDatasetVersionProfile").mockResolvedValue(SAMPLE_PROFILE);
    vi.spyOn(analystFlowApi, "getDatasetVersionQuality").mockResolvedValue(SAMPLE_QUALITY);
    vi.spyOn(analystFlowApi, "enqueueProfileJob").mockResolvedValue({
      job: queuedJob,
      profile_url: `/api/v1/dataset-versions/${VER_1_ID}/profile`,
      quality_url: `/api/v1/dataset-versions/${VER_1_ID}/quality`,
    });
    vi.spyOn(analystFlowApi, "getJob").mockResolvedValue({
      ...queuedJob,
      status: "succeeded",
      fencing_token: 2,
      attempt_count: 1,
    });
    vi.spyOn(analystFlowApi, "listJobAttempts").mockResolvedValue({
      job_id: JOB_ID,
      items: [
        {
          id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
          job_id: JOB_ID,
          attempt_number: 1,
          fencing_token: 2,
          status: "succeeded",
          error_code: null,
          error_detail: null,
          started_at: "2026-12-21T10:00:31Z",
          completed_at: "2026-12-21T10:00:32Z",
        },
      ],
    });

    renderWithQuery(
      <DatasetWorkspace projectId={PROJ_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );

    expect(await screen.findByRole("heading", { name: "sales_synth.csv" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Data Preview" })).toBeInTheDocument();
    expect(screen.queryByText(/pending backend endpoint support/i)).not.toBeInTheDocument();

    // Schema tab
    fireEvent.click(screen.getByRole("tab", { name: "Schema" }));
    expect(await screen.findByText("revenue_usd")).toBeInTheDocument();
    expect(screen.getAllByText("Potential PII").length).toBeGreaterThanOrEqual(2);

    // Profile tab -> PII redaction + run profiling + attempts
    fireEvent.click(screen.getByRole("tab", { name: "Profile" }));
    expect(await screen.findByText(/Values redacted \(potential PII\)/i)).toBeInTheDocument();
    expect(screen.getByText(DISCLAIMER)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Re-run Profiling/i }));
    expect(await screen.findByText(`Job: ${JOB_ID}`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /View Attempts/i }));
    expect(await screen.findByText(/#1 · token 2 · succeeded/)).toBeInTheDocument();

    // Data Quality tab
    fireEvent.click(screen.getByRole("tab", { name: "Data Quality" }));
    expect(await screen.findByText("Data Quality Summary")).toBeInTheDocument();
    expect(screen.getByText("POTENTIAL_PII")).toBeInTheDocument();
    expect(screen.getByText("Warnings")).toBeInTheDocument();
  });

  it("stops profiling job polling cleanly when panel unmounts", async () => {
    vi.useFakeTimers();
    const runningJob: JobRecord = {
      id: JOB_ID,
      workspace_id: WS_ID,
      project_id: PROJ_ID,
      workflow_id: null,
      dataset_version_id: VER_1_ID,
      job_type: "profile_dataset_version",
      status: "running",
      fencing_token: 2,
      attempt_count: 1,
      max_attempts: 3,
      error_code: null,
      error_detail: null,
      status_url: `/api/v1/jobs/${JOB_ID}`,
      created_at: "2026-12-21T10:00:30Z",
      started_at: "2026-12-21T10:00:31Z",
      completed_at: null,
      updated_at: "2026-12-21T10:00:31Z",
    };

    const { DatasetProfilePanel } = await import("@/components/datasets/dataset-profile-panel");
    vi.spyOn(analystFlowApi, "getDatasetVersionProfile").mockRejectedValue(
      new ApiClientError({
        kind: "http",
        status: 404,
        code: "NOT_FOUND",
        detail: "Not profiled yet.",
      }),
    );
    vi.spyOn(analystFlowApi, "enqueueProfileJob").mockResolvedValueOnce({
      job: runningJob,
      profile_url: `/api/v1/dataset-versions/${VER_1_ID}/profile`,
      quality_url: `/api/v1/dataset-versions/${VER_1_ID}/quality`,
    });
    const getJobSpy = vi.spyOn(analystFlowApi, "getJob").mockResolvedValue(runningJob);

    const view = renderWithQuery(
      <DatasetProfilePanel versionId={VER_1_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Run Profiling/i }));
    await vi.advanceTimersByTimeAsync(100);
    const callsBeforeUnmount = getJobSpy.mock.calls.length;

    view.unmount();
    await vi.advanceTimersByTimeAsync(5000);
    expect(getJobSpy.mock.calls.length).toBe(callsBeforeUnmount);
    vi.useRealTimers();
  });
});
