import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DELETE, PATCH } from "@/app/api/bff/v1/datasets/[datasetId]/route";
import { POST as RESTORE } from "@/app/api/bff/v1/datasets/[datasetId]/restorations/route";

const VALID_ID = "11111111-1111-4111-8111-111111111111";

describe("Phase 4.14 Dataset Lifecycle BFF Routes", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("preserves raw duplicate JSON keys verbatim on PATCH and POST /restorations", async () => {
    const sentBodies: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      sentBodies.push(String(init?.body ?? ""));
      return new Response(
        JSON.stringify({ code: "VALIDATION_ERROR", detail: "Duplicate key", retryable: false }),
        { status: 422, headers: { "Content-Type": "application/json" } },
      );
    });

    const dupPatch = '{"original_filename":"a.csv","original_filename":"b.csv","expected_row_version":1}';
    const patchReq = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}`, {
      method: "PATCH",
      headers: {
        Origin: "http://127.0.0.1:3000",
        "Content-Type": "application/json",
      },
      body: dupPatch,
    });
    const patchResp = await PATCH(patchReq, { params: Promise.resolve({ datasetId: VALID_ID }) });
    expect(patchResp.status).toBe(422);
    expect(sentBodies[0]).toBe(dupPatch);

    const dupRestore = `{"target_version_id":"${VALID_ID}","target_version_id":"${VALID_ID}","expected_row_version":1}`;
    const restoreReq = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}/restorations`,
      {
        method: "POST",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "application/json",
          "Idempotency-Key": "idem-restore-1",
        },
        body: dupRestore,
      },
    );
    const restoreResp = await RESTORE(restoreReq, { params: Promise.resolve({ datasetId: VALID_ID }) });
    expect(restoreResp.status).toBe(422);
    expect(sentBodies[1]).toBe(dupRestore);
  });

  it("enforces required Idempotency-Key on restorations and validates DELETE params/CSRF", async () => {
    const missingKeyReq = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}/restorations`,
      {
        method: "POST",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ target_version_id: VALID_ID, expected_row_version: 1 }),
      },
    );
    const missingKeyResp = await RESTORE(missingKeyReq, {
      params: Promise.resolve({ datasetId: VALID_ID }),
    });
    expect(missingKeyResp.status).toBe(422);

    const crossSiteDelete = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}`, {
      method: "DELETE",
      headers: { "Sec-Fetch-Site": "cross-site" },
    });
    expect(
      (await DELETE(crossSiteDelete, { params: Promise.resolve({ datasetId: VALID_ID }) })).status,
    ).toBe(403);

    const badRvDelete = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}?expected_row_version=0`,
      { method: "DELETE", headers: { Origin: "http://127.0.0.1:3000" } },
    );
    expect(
      (await DELETE(badRvDelete, { params: Promise.resolve({ datasetId: VALID_ID }) })).status,
    ).toBe(422);

    const authDelete = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}`, {
      method: "DELETE",
      headers: { Origin: "http://127.0.0.1:3000", Authorization: "Bearer spoofed" },
    });
    expect(
      (await DELETE(authDelete, { params: Promise.resolve({ datasetId: VALID_ID }) })).status,
    ).toBe(401);
  });

  it("passes pending_reconciliation DELETE outcome with no-store headers", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          dataset_id: VALID_ID,
          status: "deleted",
          already_deleted: false,
          deleted_artifacts_count: 2,
          preserved_shared_artifacts_count: 0,
          released_quota_bytes: 512,
          pending_cleanup_count: 2,
          cleanup_status: "pending_reconciliation",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const req = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}?expected_row_version=2`,
      {
        method: "DELETE",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Idempotency-Key": "del-key-1",
        },
      },
    );
    const resp = await DELETE(req, { params: Promise.resolve({ datasetId: VALID_ID }) });
    expect(resp.status).toBe(200);
    expect(resp.headers.get("cache-control")).toBe("no-store, max-age=0");
    const json = await resp.json();
    expect(json.cleanup_status).toBe("pending_reconciliation");
    expect(json.pending_cleanup_count).toBe(2);
  });
});
