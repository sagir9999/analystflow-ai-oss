import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DatasetDeleteOutcomeBanner,
  DatasetDeletePanel,
  DatasetEditForm,
  DatasetRestoreDialog,
} from "@/components/datasets/dataset-lifecycle-controls";
import type { DatasetRecord, DatasetVersionRecord } from "@/types/dataset";

const SAMPLE_DS: DatasetRecord = {
  id: "11111111-1111-4111-8111-111111111111",
  workspace_id: "00000000-0000-0000-0000-000000000001",
  project_id: "22222222-2222-4222-8222-222222222222",
  original_artifact_id: "33333333-3333-4333-8333-333333333333",
  source_format: "csv",
  original_filename: "sales.csv",
  status: "active",
  active_version_id: "55555555-5555-4555-8555-555555555555",
  row_version: 2,
  created_at: "2026-12-22T00:00:00Z",
  updated_at: "2026-12-22T00:00:00Z",
};

const V1: DatasetVersionRecord = {
  id: "44444444-4444-4444-8444-444444444444",
  dataset_id: SAMPLE_DS.id,
  workspace_id: SAMPLE_DS.workspace_id,
  project_id: SAMPLE_DS.project_id,
  version_number: 1,
  parent_version_id: null,
  worksheet_selection_id: null,
  artifact_id: "66666666-6666-4666-8666-666666666666",
  columns: [{ name: "x", dtype: "DOUBLE", nullable: true }],
  row_count: 5,
  column_count: 1,
  is_restoration: false,
  created_at: "2026-12-22T00:00:00Z",
};

const V2: DatasetVersionRecord = {
  ...V1,
  id: "55555555-5555-4555-8555-555555555555",
  version_number: 2,
  parent_version_id: V1.id,
  row_count: 4,
};

function renderWithQuery(node: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

describe("Phase 4.14 Dataset Lifecycle UI Controls", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("validates filename rules in DatasetEditForm and handles stale 409 conflict recovery", async () => {
    const onReload = vi.fn();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          code: "STALE_VERSION_CONFLICT",
          detail: "Dataset row_version mismatch.",
          request_id: "r1",
          retryable: false,
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );

    renderWithQuery(
      <DatasetEditForm
        dataset={SAMPLE_DS}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
        onReloadRequested={onReload}
      />,
    );

    const input = screen.getByLabelText(/Display Filename/i);
    fireEvent.change(input, { target: { value: "../bad.csv" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Dataset Metadata/i }));
    expect(screen.getByText(/must not contain path separators/i)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "renamed.xlsx" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Dataset Metadata/i }));
    expect(await screen.findByText(/must keep the '\.csv' extension/i)).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "renamed.csv" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Dataset Metadata/i }));
    expect(await screen.findByText(/STALE_VERSION_CONFLICT/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Reload Latest Dataset/i }));
    expect(onReload).toHaveBeenCalledTimes(1);
  });

  it("requires explicit confirmation before restoring historical version", () => {
    renderWithQuery(
      <DatasetRestoreDialog
        dataset={SAMPLE_DS}
        targetVersion={V1}
        activeVersion={V2}
        userId="u1"
        workspaceId="w1"
        onRestored={vi.fn()}
        onCancel={vi.fn()}
        onReloadRequested={vi.fn()}
      />,
    );

    expect(screen.getByText(/Restore Historical Version V1/i)).toBeInTheDocument();
    expect(screen.getByText(/superseded or invalidated/i)).toBeInTheDocument();
    const confirmBtn = screen.getByRole("button", { name: /Confirm Restore V1/i });
    expect(confirmBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox"));
    expect(confirmBtn).not.toBeDisabled();
  });

  it("renders DATASET_REFERENCED errors and requires checkbox before delete", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          code: "DATASET_REFERENCED",
          detail: "Blocked (transformation_proposals=1).",
          request_id: "r2",
          retryable: false,
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );

    renderWithQuery(
      <DatasetDeletePanel dataset={SAMPLE_DS} onDeleted={vi.fn()} onReloadRequested={vi.fn()} />,
    );
    const deleteBtn = screen.getByRole("button", { name: /Delete Dataset/i });
    expect(deleteBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox"));
    expect(deleteBtn).not.toBeDisabled();
    fireEvent.click(deleteBtn);
    expect(await screen.findByText(/DATASET_REFERENCED/i)).toBeInTheDocument();
  });

  it("never claims physical deletion completed when cleanup_status is pending_reconciliation", () => {
    render(
      <DatasetDeleteOutcomeBanner
        outcome={{
          dataset_id: SAMPLE_DS.id,
          status: "deleted",
          already_deleted: false,
          deleted_artifacts_count: 2,
          preserved_shared_artifacts_count: 0,
          released_quota_bytes: 2048,
          pending_cleanup_count: 2,
          cleanup_status: "pending_reconciliation",
        }}
        onDismiss={vi.fn()}
      />,
    );
    expect(screen.getByText(/physical storage cleanup pending reconciliation/i)).toBeInTheDocument();
    expect(screen.getByText(/Physical disk reclamation is/i)).toBeInTheDocument();
    expect(screen.getByText(/not yet complete/i)).toBeInTheDocument();
    expect(screen.queryByText(/unshared artifacts removed/i)).not.toBeInTheDocument();
  });
});
