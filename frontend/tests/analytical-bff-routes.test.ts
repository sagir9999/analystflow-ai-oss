import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as getToolSchema } from "@/app/api/bff/v1/analytical-tools/[toolId]/schema/route";
import { GET as downloadResult } from "@/app/api/bff/v1/analytical-results/[resultId]/download/route";
import { POST as createPlan } from "@/app/api/bff/v1/projects/[projectId]/analytical-plans/route";
import { POST as createG1Review } from "@/app/api/bff/v1/plan-versions/[planVersionId]/review-requests/route";

const VALID_UUID = "11111111-1111-4111-8111-111111111111";

describe("Phase 4.12 Analytical BFF Route Security & Contract Guards", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("rejects invalid toolId format and custom Authorization headers before calling backend", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const badReq = new NextRequest("http://127.0.0.1:3000/api/bff/v1/analytical-tools/bad/schema");
    const badRes = await getToolSchema(badReq, { params: Promise.resolve({ toolId: "../../etc" }) });
    expect(badRes.status).toBe(422);
    expect(fetchSpy).not.toHaveBeenCalled();

    const authReq = new NextRequest(
      "http://127.0.0.1:3000/api/bff/v1/analytical-tools/descriptive:summary/schema",
      { headers: { Authorization: "Bearer forged" } },
    );
    const authRes = await getToolSchema(authReq, {
      params: Promise.resolve({ toolId: "descriptive:summary" }),
    });
    expect(authRes.status).toBe(401);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("preserves raw duplicate JSON keys and forwards Idempotency-Key on G1 review requests", async () => {
    let forwardedPlanBody = "";
    let forwardedIdem = "";
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/analytical-plans")) {
        forwardedPlanBody = String(init?.body ?? "");
        return new Response(JSON.stringify({ code: "VALIDATION_ERROR", detail: "dup", request_id: "r1", retryable: false }), {
          status: 422,
          headers: { "Content-Type": "application/json" },
        });
      }
      const hdrs = new Headers(init?.headers);
      forwardedIdem = hdrs.get("Idempotency-Key") ?? "";
      return new Response(JSON.stringify({ id: VALID_UUID, gate: "G1" }), {
        status: 201,
        headers: { "Content-Type": "application/json" },
      });
    });

    const rawDup = '{"title":"a","title":"b"}';
    const planReq = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/projects/${VALID_UUID}/analytical-plans`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Origin: "http://127.0.0.1:3000",
        },
        body: rawDup,
      },
    );
    const planRes = await createPlan(planReq, { params: Promise.resolve({ projectId: VALID_UUID }) });
    expect(planRes.status).toBe(422);
    expect(forwardedPlanBody).toBe(rawDup);

    const g1Req = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/plan-versions/${VALID_UUID}/review-requests`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Origin: "http://127.0.0.1:3000",
          "Idempotency-Key": "g1-idem-key-1",
        },
        body: JSON.stringify({ rationale: "ok" }),
      },
    );
    const g1Res = await createG1Review(g1Req, {
      params: Promise.resolve({ planVersionId: VALID_UUID }),
    });
    expect(g1Res.status).toBe(201);
    expect(forwardedIdem).toBe("g1-idem-key-1");
  });

  it("enforces attachment, no-store, and nosniff headers on result JSON download", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          export_format: "analystflow_analytical_result_v1",
          approved_for_publication: false,
          result: { id: VALID_UUID, governance_status: "pending_gate" },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    const req = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/analytical-results/${VALID_UUID}/download`,
    );
    const res = await downloadResult(req, { params: Promise.resolve({ resultId: VALID_UUID }) });
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store, max-age=0");
    expect(res.headers.get("x-content-type-options")).toBe("nosniff");
    expect(res.headers.get("content-disposition")).toContain("attachment;");
  });
});
