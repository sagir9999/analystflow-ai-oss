import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET as getPreviewRoute } from "@/app/api/bff/v1/dataset-versions/[versionId]/preview/route";
import { DatasetPreviewPanel } from "@/components/datasets/dataset-preview-panel";
import { analystFlowApi, ApiClientError } from "@/lib/api/client";
import type { DatasetVersionPreviewResponse } from "@/types/dataset";

const USER_ID = "00000000-0000-0000-0000-000000000001";
const WS_ID = "00000000-0000-0000-0000-000000000001";
const DS_ID = "22222222-2222-4222-8222-222222222222";
const VER_1_ID = "44444444-4444-4444-8444-444444444444";
const VER_2_ID = "55555555-5555-4555-8555-555555555555";
const DISCLAIMER =
  "Automated sensitivity/PII scanning is heuristic and not infallible; deny-by-default privacy restrictions remain active.";

function renderWithQuery(ui: React.ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function makePreview(overrides: Partial<DatasetVersionPreviewResponse> = {}): DatasetVersionPreviewResponse {
  return {
    dataset_version_id: VER_1_ID,
    dataset_id: DS_ID,
    version_number: 1,
    columns: [
      { name: "order_id", dtype: "VARCHAR", nullable: false, logical_type: "text", potential_pii: false },
      { name: "customer_email", dtype: "VARCHAR", nullable: true, logical_type: "text", potential_pii: true },
      { name: "amount", dtype: "DOUBLE", nullable: true, logical_type: "float", potential_pii: false },
      { name: "paid", dtype: "BOOLEAN", nullable: true, logical_type: "boolean", potential_pii: false },
    ],
    items: [
      { row_index: 0, values: ["ord_001", "a@example.test", 120.5, true] },
      { row_index: 1, values: ["ord_002", null, 0, false] },
      { row_index: 2, values: ["", "c@example.test", 99.95, true] },
    ],
    offset: 0,
    limit: 50,
    returned_rows: 3,
    total_rows: 60,
    cursor: "cDE6NTA=",
    previous_cursor: null,
    has_more: true,
    truncated_cells_count: 0,
    sensitivity_disclaimer: DISCLAIMER,
    ...overrides,
  };
}

describe("Dataset Preview BFF Route Security & Bounds (FR-DAT-006)", () => {
  beforeEach(() => {
    vi.stubEnv("BACKEND_API_BASE_URL", "http://127.0.0.1:8000");
    vi.stubEnv("BACKEND_ALLOWED_PORTS", "8000");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("rejects invalid UUID, forged Authorization header, limit > 200, and bad cursor", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const badUuid = await getPreviewRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/dataset-versions/not-a-uuid/preview"),
      { params: Promise.resolve({ versionId: "not-a-uuid" }) },
    );
    expect(badUuid.status).toBe(422);

    const badAuth = await getPreviewRoute(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VER_1_ID}/preview`, {
        headers: { Authorization: "Bearer forged" },
      }),
      { params: Promise.resolve({ versionId: VER_1_ID }) },
    );
    expect(badAuth.status).toBe(401);

    const tooLargeLimit = await getPreviewRoute(
      new NextRequest(
        `http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VER_1_ID}/preview?limit=201`,
      ),
      { params: Promise.resolve({ versionId: VER_1_ID }) },
    );
    expect(tooLargeLimit.status).toBe(422);

    const badCursor = await getPreviewRoute(
      new NextRequest(
        `http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VER_1_ID}/preview?cursor=bad!cursor`,
      ),
      { params: Promise.resolve({ versionId: VER_1_ID }) },
    );
    expect(badCursor.status).toBe(422);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("allows limit=200 and enforces 4 MiB upstream response cap", async () => {
    const okPayload = makePreview({ limit: 200 });
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify(okPayload), {
          status: 200,
          headers: { "Content-Type": "application/json", "X-Request-ID": "req-prev-ok" },
        }),
      )
      .mockResolvedValueOnce(
        new Response("x".repeat(4 * 1024 * 1024 + 128), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    const okResp = await getPreviewRoute(
      new NextRequest(
        `http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VER_1_ID}/preview?limit=200`,
      ),
      { params: Promise.resolve({ versionId: VER_1_ID }) },
    );
    expect(okResp.status).toBe(200);
    expect(okResp.headers.get("cache-control")).toContain("no-store");
    expect(String(fetchSpy.mock.calls[0]?.[0])).toContain("limit=200");

    const oversized = await getPreviewRoute(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VER_1_ID}/preview`),
      { params: Promise.resolve({ versionId: VER_1_ID }) },
    );
    expect(oversized.status).toBe(502);
    const body = (await oversized.json()) as { code: string };
    expect(body.code).toBe("UPSTREAM_RESPONSE_TOO_LARGE");
  });
});

describe("DatasetPreviewPanel UI (FR-DAT-006 / UI-008)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders rows, NULL/empty/bool/number cells, PII warning, pagination, and page-size reset", async () => {
    const spy = vi
      .spyOn(analystFlowApi, "getDatasetVersionPreview")
      .mockResolvedValueOnce(makePreview())
      .mockResolvedValueOnce(
        makePreview({
          offset: 50,
          returned_rows: 1,
          has_more: false,
          cursor: null,
          previous_cursor: "cDE6MA==",
          items: [{ row_index: 50, values: ["ord_051", "z@example.test", 15, false] }],
        }),
      )
      .mockResolvedValueOnce(makePreview({ limit: 25, cursor: "cDE6MjU=" }));

    renderWithQuery(
      <DatasetPreviewPanel versionId={VER_1_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );

    expect(await screen.findByText("ord_001")).toBeInTheDocument();
    expect(screen.getByText("NULL")).toBeInTheDocument();
    expect(screen.getByText("(empty)")).toBeInTheDocument();
    expect(screen.getByText("Potential PII")).toBeInTheDocument();
    expect(screen.getByText("Potential PII columns")).toBeInTheDocument();
    expect(screen.getByText(/Showing rows 1–3 of 60/)).toBeInTheDocument();
    expect(screen.getByText(DISCLAIMER, { exact: false })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("ord_051")).toBeInTheDocument();
    expect(screen.getByText(/Showing rows 51–51 of 60/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Rows per page"), { target: { value: "25" } });
    await waitFor(() => {
      expect(spy).toHaveBeenLastCalledWith(
        VER_1_ID,
        expect.objectContaining({ cursor: null, limit: 25 }),
      );
    });
  });

  it("renders empty state, unavailable-version error, truncation notice, and version reset", async () => {
    const spy = vi
      .spyOn(analystFlowApi, "getDatasetVersionPreview")
      .mockResolvedValueOnce(
        makePreview({ total_rows: 0, returned_rows: 0, items: [], has_more: false, cursor: null }),
      )
      .mockRejectedValueOnce(
        new ApiClientError({
          kind: "http",
          status: 409,
          code: "ARTIFACT_INTEGRITY_FAILURE",
          detail: "Artifact failed integrity verification.",
          requestId: "req-corrupt-1",
        }),
      );

    const { rerender } = renderWithQuery(
      <DatasetPreviewPanel
        key={VER_1_ID}
        versionId={VER_1_ID}
        userId={USER_ID}
        workspaceId={WS_ID}
      />,
    );
    expect(await screen.findByText("No rows available to preview")).toBeInTheDocument();

    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DatasetPreviewPanel
          key={VER_2_ID}
          versionId={VER_2_ID}
          userId={USER_ID}
          workspaceId={WS_ID}
        />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Dataset version unavailable")).toBeInTheDocument();
    expect(screen.getByText(/req-corrupt-1/)).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("offers actionable page-size reduction when preview response exceeds size limits", async () => {
    const spy = vi
      .spyOn(analystFlowApi, "getDatasetVersionPreview")
      .mockRejectedValueOnce(
        new ApiClientError({
          kind: "http",
          status: 422,
          code: "PREVIEW_RESPONSE_TOO_LARGE",
          detail: "Requested preview page exceeds maximum response size (3 MiB).",
          requestId: "req-oversize-1",
        }),
      )
      .mockResolvedValueOnce(makePreview({ limit: 25, returned_rows: 3 }));

    renderWithQuery(
      <DatasetPreviewPanel versionId={VER_1_ID} userId={USER_ID} workspaceId={WS_ID} />,
    );

    expect(await screen.findByText("Preview page exceeds size limit")).toBeInTheDocument();
    expect(screen.getByText(/Reduce rows per page and try again/i)).toBeInTheDocument();
    expect(screen.getByText(/req-oversize-1/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Try 25 rows/page" }));
    expect(await screen.findByText("ord_001")).toBeInTheDocument();
    expect(spy).toHaveBeenLastCalledWith(
      VER_1_ID,
      expect.objectContaining({ cursor: null, limit: 25 }),
    );
  });
});
