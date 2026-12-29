import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GET as getConversation } from "@/app/api/bff/v1/conversations/[conversationId]/route";
import {
  GET as listMessages,
  POST as submitMessage,
} from "@/app/api/bff/v1/conversations/[conversationId]/messages/route";
import { POST as cancelJob } from "@/app/api/bff/v1/jobs/[jobId]/cancel/route";
import { POST as createPlan } from "@/app/api/bff/v1/projects/[projectId]/analytical-plans/route";
import {
  GET as listConversations,
  POST as createConversation,
} from "@/app/api/bff/v1/projects/[projectId]/conversations/route";
import { GET as getProjectUsage } from "@/app/api/bff/v1/projects/[projectId]/usage/route";
import { POST as cancelWorkflow } from "@/app/api/bff/v1/workflows/[workflowId]/cancel/route";
import { GET as listWorkflowEvents } from "@/app/api/bff/v1/workflows/[workflowId]/events/route";
import { GET as listWorkflowJobs } from "@/app/api/bff/v1/workflows/[workflowId]/jobs/route";
import { POST as pauseWorkflow } from "@/app/api/bff/v1/workflows/[workflowId]/pause/route";
import { GET as getWorkflowProgress } from "@/app/api/bff/v1/workflows/[workflowId]/progress/route";
import { POST as resumeWorkflow } from "@/app/api/bff/v1/workflows/[workflowId]/resume/route";
import { POST as retryWorkflow } from "@/app/api/bff/v1/workflows/[workflowId]/retry/route";
import { POST as startWorkflow } from "@/app/api/bff/v1/workflows/[workflowId]/start/route";
import { GET as listWorkflowSteps } from "@/app/api/bff/v1/workflows/[workflowId]/steps/route";
import { GET as getWorkflowUsage } from "@/app/api/bff/v1/workflows/[workflowId]/usage/route";
import { GET as listBudgets } from "@/app/api/bff/v1/workspaces/[workspaceId]/budgets/route";
import { GET as getWorkspaceUsage } from "@/app/api/bff/v1/workspaces/[workspaceId]/usage/route";

const VALID_UUID = "11111111-1111-4111-8111-111111111111";
const ORIGIN = "http://127.0.0.1:3000";

function mockJsonOk(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Phase 5.5 AI & Workflow BFF Route Security & Contract Guards", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("rejects invalid UUID params across AI and workflow routes before calling backend", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const req = new NextRequest(`${ORIGIN}/api/bff/v1/projects/bad/conversations`);

    expect((await listConversations(req, { params: Promise.resolve({ projectId: "bad" }) })).status).toBe(422);
    expect((await getConversation(req, { params: Promise.resolve({ conversationId: "bad" }) })).status).toBe(422);
    expect((await listMessages(req, { params: Promise.resolve({ conversationId: "bad" }) })).status).toBe(422);
    expect((await listBudgets(req, { params: Promise.resolve({ workspaceId: "bad" }) })).status).toBe(422);
    expect((await getWorkspaceUsage(req, { params: Promise.resolve({ workspaceId: "bad" }) })).status).toBe(422);
    expect((await getProjectUsage(req, { params: Promise.resolve({ projectId: "bad" }) })).status).toBe(422);
    expect((await getWorkflowUsage(req, { params: Promise.resolve({ workflowId: "bad" }) })).status).toBe(422);
    expect((await listWorkflowSteps(req, { params: Promise.resolve({ workflowId: "bad" }) })).status).toBe(422);
    expect((await listWorkflowEvents(req, { params: Promise.resolve({ workflowId: "bad" }) })).status).toBe(422);
    expect((await getWorkflowProgress(req, { params: Promise.resolve({ workflowId: "bad" }) })).status).toBe(422);
    expect((await listWorkflowJobs(req, { params: Promise.resolve({ workflowId: "bad" }) })).status).toBe(422);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("rejects forged Authorization headers and cross-site mutations", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const authReq = new NextRequest(`${ORIGIN}/api/bff/v1/projects/${VALID_UUID}/conversations`, {
      headers: { Authorization: "Bearer forged-token" },
    });
    expect((await listConversations(authReq, { params: Promise.resolve({ projectId: VALID_UUID }) })).status).toBe(401);

    const csrfReq = new NextRequest(`${ORIGIN}/api/bff/v1/projects/${VALID_UUID}/conversations`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: ORIGIN,
        "Sec-Fetch-Site": "cross-site",
        "Idempotency-Key": "conv-key-1",
      },
      body: JSON.stringify({ title: "Cross-site attempt" }),
    });
    expect((await createConversation(csrfReq, { params: Promise.resolve({ projectId: VALID_UUID }) })).status).toBe(403);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("requires Idempotency-Key on AI conversation, message, workflow control, and job cancel routes", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const mkReq = (path: string, body: unknown) =>
      new NextRequest(`${ORIGIN}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Origin: ORIGIN },
        body: JSON.stringify(body),
      });

    expect((await createConversation(mkReq(`/api/bff/v1/projects/${VALID_UUID}/conversations`, { title: "T" }), { params: Promise.resolve({ projectId: VALID_UUID }) })).status).toBe(422);
    expect((await submitMessage(mkReq(`/api/bff/v1/conversations/${VALID_UUID}/messages`, { content: "hi", expected_row_version: 1 }), { params: Promise.resolve({ conversationId: VALID_UUID }) })).status).toBe(422);
    expect((await startWorkflow(mkReq(`/api/bff/v1/workflows/${VALID_UUID}/start`, { expected_row_version: 1 }), { params: Promise.resolve({ workflowId: VALID_UUID }) })).status).toBe(422);
    expect((await pauseWorkflow(mkReq(`/api/bff/v1/workflows/${VALID_UUID}/pause`, { expected_row_version: 1 }), { params: Promise.resolve({ workflowId: VALID_UUID }) })).status).toBe(422);
    expect((await resumeWorkflow(mkReq(`/api/bff/v1/workflows/${VALID_UUID}/resume`, { expected_row_version: 1 }), { params: Promise.resolve({ workflowId: VALID_UUID }) })).status).toBe(422);
    expect((await cancelWorkflow(mkReq(`/api/bff/v1/workflows/${VALID_UUID}/cancel`, { expected_row_version: 1 }), { params: Promise.resolve({ workflowId: VALID_UUID }) })).status).toBe(422);
    expect((await retryWorkflow(mkReq(`/api/bff/v1/workflows/${VALID_UUID}/retry`, { expected_row_version: 1 }), { params: Promise.resolve({ workflowId: VALID_UUID }) })).status).toBe(422);
    expect((await cancelJob(mkReq(`/api/bff/v1/jobs/${VALID_UUID}/cancel`, { expected_row_version: 1 }), { params: Promise.resolve({ jobId: VALID_UUID }) })).status).toBe(422);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("forwards optional Idempotency-Key on analytical plan creation while keeping manual plans backward compatible", async () => {
    const seenKeys: Array<string | null> = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      const hdrs = new Headers(init?.headers);
      seenKeys.push(hdrs.get("Idempotency-Key"));
      return mockJsonOk({ ok: true }, 201);
    });

    const aiReq = new NextRequest(`${ORIGIN}/api/bff/v1/projects/${VALID_UUID}/analytical-plans`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: ORIGIN,
        "Idempotency-Key": "ai-plan-key-123",
      },
      body: JSON.stringify({ mode: "ai_assisted", title: "AI Plan" }),
    });
    expect((await createPlan(aiReq, { params: Promise.resolve({ projectId: VALID_UUID }) })).status).toBe(201);

    const manualReq = new NextRequest(`${ORIGIN}/api/bff/v1/projects/${VALID_UUID}/analytical-plans`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Origin: ORIGIN },
      body: JSON.stringify({ mode: "manual", title: "Manual Plan" }),
    });
    expect((await createPlan(manualReq, { params: Promise.resolve({ projectId: VALID_UUID }) })).status).toBe(201);

    const badKeyReq = new NextRequest(`${ORIGIN}/api/bff/v1/projects/${VALID_UUID}/analytical-plans`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: ORIGIN,
        "Idempotency-Key": "bad key with spaces",
      },
      body: JSON.stringify({ mode: "ai_assisted", title: "Bad Key" }),
    });
    expect((await createPlan(badKeyReq, { params: Promise.resolve({ projectId: VALID_UUID }) })).status).toBe(422);

    expect(seenKeys).toEqual(["ai-plan-key-123", null]);
  });

  it("preserves raw duplicate JSON keys and sets no-store/nosniff headers", async () => {
    const capturedBodies: string[] = [];
    const capturedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init) => {
      capturedUrls.push(String(url));
      if (init?.body) capturedBodies.push(String(init.body));
      return mockJsonOk({ items: [], cursor: null, limit: 20, has_more: false }, 200);
    });

    const dupPayload = '{"content":"a","content":"b","expected_row_version":1}';
    const msgReq = new NextRequest(`${ORIGIN}/api/bff/v1/conversations/${VALID_UUID}/messages`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: ORIGIN,
        "Idempotency-Key": "msg-dup-key",
      },
      body: dupPayload,
    });
    const msgRes = await submitMessage(msgReq, { params: Promise.resolve({ conversationId: VALID_UUID }) });
    expect(msgRes.headers.get("cache-control")).toBe("no-store, max-age=0");
    expect(msgRes.headers.get("x-content-type-options")).toBe("nosniff");
    expect(capturedBodies).toEqual([dupPayload]);

    const badPeriod = new NextRequest(`${ORIGIN}/api/bff/v1/workspaces/${VALID_UUID}/usage?period_key=2026/12`);
    expect((await getWorkspaceUsage(badPeriod, { params: Promise.resolve({ workspaceId: VALID_UUID }) })).status).toBe(422);

    const goodPeriod = new NextRequest(`${ORIGIN}/api/bff/v1/workspaces/${VALID_UUID}/usage?period_key=2026-12`);
    expect((await getWorkspaceUsage(goodPeriod, { params: Promise.resolve({ workspaceId: VALID_UUID }) })).status).toBe(200);
    expect(capturedUrls.at(-1)).toContain("period_key=2026-12");
  });
});
