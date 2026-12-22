import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as createWorkflowPost } from "@/app/api/bff/v1/projects/[projectId]/workflows/route";
import { GET as getPreviewGet } from "@/app/api/bff/v1/transformations/[proposalId]/preview/route";
import { POST as submitDecisionPost } from "@/app/api/bff/v1/approval-requests/[requestId]/decisions/route";

const VALID_PID = "11111111-1111-4111-8111-111111111111";
const VALID_PROPID = "22222222-2222-4222-8222-222222222222";
const VALID_REQID = "33333333-3333-4333-8333-333333333333";

describe("Phase 4.9 Preprocessing & G2 BFF Routes (Security & Raw JSON Preservation)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("preserves exact raw JSON body (including duplicate keys) and forwards Idempotency-Key", async () => {
    let forwardedBody = "";
    let forwardedIdemKey = "";
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      forwardedBody = String(init?.body ?? "");
      const hdrs = (init?.headers ?? {}) as Record<string, string>;
      forwardedIdemKey = hdrs["Idempotency-Key"] ?? "";
      return new Response(
        JSON.stringify({
          code: "VALIDATION_ERROR",
          detail: "Duplicate JSON object key rejected: 'stage'.",
          request_id: "req-dup",
          retryable: false,
        }),
        { status: 422, headers: { "Content-Type": "application/json" } },
      );
    });

    const rawDupJson = '{"stage":"planning_g1","stage":"preparation_g2"}';
    const req = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_PID}/workflows`, {
      method: "POST",
      headers: {
        Origin: "http://127.0.0.1:3000",
        "Content-Type": "application/json",
        "Idempotency-Key": "idem-raw-key-1",
      },
      body: rawDupJson,
    });

    const res = await createWorkflowPost(req, { params: Promise.resolve({ projectId: VALID_PID }) });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(forwardedBody).toBe(rawDupJson);
    expect(forwardedIdemKey).toBe("idem-raw-key-1");
    expect(res.status).toBe(422);
    const body = (await res.json()) as { code: string; detail: string };
    expect(body.code).toBe("VALIDATION_ERROR");
    expect(body.detail).toContain("Duplicate");
  });

  it("rejects missing Idempotency-Key, forged Authorization, cross-site CSRF, and invalid UUIDs", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    const badUuidReq = new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects/not-a-uuid/workflows", {
      method: "POST",
      headers: { Origin: "http://127.0.0.1:3000", "Content-Type": "application/json" },
      body: '{"stage":"preparation_g2"}',
    });
    expect((await createWorkflowPost(badUuidReq, { params: Promise.resolve({ projectId: "not-a-uuid" }) })).status).toBe(422);

    const noKeyReq = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_PID}/workflows`, {
      method: "POST",
      headers: { Origin: "http://127.0.0.1:3000", "Content-Type": "application/json" },
      body: '{"stage":"preparation_g2"}',
    });
    expect((await createWorkflowPost(noKeyReq, { params: Promise.resolve({ projectId: VALID_PID }) })).status).toBe(422);

    const authReq = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/approval-requests/${VALID_REQID}/decisions`, {
      method: "POST",
      headers: {
        Origin: "http://127.0.0.1:3000",
        "Content-Type": "application/json",
        "Idempotency-Key": "k1",
        Authorization: "Bearer forged-token",
      },
      body: '{"decision":"approve"}',
    });
    expect((await submitDecisionPost(authReq, { params: Promise.resolve({ requestId: VALID_REQID }) })).status).toBe(401);

    const csrfReq = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/approval-requests/${VALID_REQID}/decisions`, {
      method: "POST",
      headers: {
        Origin: "http://127.0.0.1:3000",
        "Sec-Fetch-Site": "cross-site",
        "Content-Type": "application/json",
        "Idempotency-Key": "k2",
      },
      body: '{"decision":"approve"}',
    });
    expect((await submitDecisionPost(csrfReq, { params: Promise.resolve({ requestId: VALID_REQID }) })).status).toBe(403);

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("enforces bounded preview response size on transformation previews", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response("x".repeat(4 * 1024 * 1024 + 32), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const req = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/transformations/${VALID_PROPID}/preview`,
    );
    const res = await getPreviewGet(req, { params: Promise.resolve({ proposalId: VALID_PROPID }) });
    expect(res.status).toBe(502);
    expect(((await res.json()) as { code: string }).code).toBe("UPSTREAM_RESPONSE_TOO_LARGE");
  });
});
