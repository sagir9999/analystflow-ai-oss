import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { G2ApprovalPanel } from "@/components/preprocessing/g2-approval-panel";
import type { ApprovalRequestRecord } from "@/types/preprocessing";

const UNRELATED_REQ_ID = "10000000-0000-4000-8000-000000000001";
const V1_REQ_ID = "20000000-0000-4000-8000-000000000002";
const V2_REQ_ID = "30000000-0000-4000-8000-000000000003";
const OTHER_PROJECT_ID = "40000000-0000-4000-8000-000000000004";
const TARGET_PROJECT_ID = "50000000-0000-4000-8000-000000000005";
const V1_TARGET_ID = "60000000-0000-4000-8000-000000000006";
const V2_TARGET_ID = "70000000-0000-4000-8000-000000000007";

function makeReq(overrides: Partial<ApprovalRequestRecord>): ApprovalRequestRecord {
  return {
    id: V2_REQ_ID,
    workspace_id: "w1",
    project_id: TARGET_PROJECT_ID,
    workflow_id: "80000000-0000-4000-8000-000000000008",
    gate: "G1",
    target_type: "plan_version",
    target_id: V2_TARGET_ID,
    proposal_version: 2,
    canonical_hash: "c".repeat(64),
    dependency_refs: {},
    policy_version_id: "pol-1",
    status: "pending",
    rationale: null,
    row_version: 1,
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

function jsonResp(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Review Center multi-request G1 approval scoping regression (CI #13)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("targets only the pending V2 request when an unrelated approved G1 and superseded V1 appear earlier in DOM order", async () => {
    const delayedV2Decision = deferred<Response>();
    const decisionUrls: string[] = [];
    const decisionPayloads: Record<string, unknown>[] = [];
    let v2Status: ApprovalRequestRecord["status"] = "pending";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/decisions") && init?.method === "POST") {
        decisionUrls.push(url);
        decisionPayloads.push(JSON.parse(String(init.body)) as Record<string, unknown>);
        return delayedV2Decision.promise;
      }
      if (url.includes("/decisions") || url.includes("/invalidations")) {
        return jsonResp({ approval_request_id: V2_REQ_ID, items: [] });
      }
      return jsonResp({ code: "NOT_FOUND", detail: url, retryable: false }, 404);
    });

    const unrelatedApproved = makeReq({
      id: UNRELATED_REQ_ID,
      project_id: OTHER_PROJECT_ID,
      target_id: "90000000-0000-4000-8000-000000000009",
      canonical_hash: "a".repeat(64),
      status: "approved",
      proposal_version: 1,
    });
    const supersededV1 = makeReq({
      id: V1_REQ_ID,
      project_id: TARGET_PROJECT_ID,
      target_id: V1_TARGET_ID,
      canonical_hash: "b".repeat(64),
      status: "superseded",
      proposal_version: 1,
    });
    const pendingV2 = makeReq({
      id: V2_REQ_ID,
      project_id: TARGET_PROJECT_ID,
      target_id: V2_TARGET_ID,
      canonical_hash: "c".repeat(64),
      status: v2Status,
      proposal_version: 2,
      row_version: 1,
    });

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    const { rerender } = render(
      <QueryClientProvider client={client}>
        <G2ApprovalPanel userId="u1" workspaceId="w1" approvalRequest={unrelatedApproved} />
        <G2ApprovalPanel userId="u1" workspaceId="w1" approvalRequest={supersededV1} />
        <G2ApprovalPanel userId="u1" workspaceId="w1" approvalRequest={pendingV2} />
      </QueryClientProvider>,
    );

    const unrelatedCard = document.querySelector(
      `[data-approval-request-id="${UNRELATED_REQ_ID}"][data-status="approved"]`,
    );
    const v1Card = document.querySelector(
      `[data-approval-request-id="${V1_REQ_ID}"][data-status="superseded"]`,
    );
    const v2Card = document.querySelector(
      `[data-approval-request-id="${V2_REQ_ID}"][data-project-id="${TARGET_PROJECT_ID}"][data-target-id="${V2_TARGET_ID}"][data-gate="G1"]`,
    );

    expect(unrelatedCard).not.toBeNull();
    expect(v1Card).not.toBeNull();
    expect(v2Card).not.toBeNull();
    expect(v1Card?.querySelector("button")).toBeNull();

    const v2Checkbox = v2Card!.querySelector('input[type="checkbox"]') as HTMLInputElement;
    const v2Submit = v2Card!.querySelector('button[type="submit"]') as HTMLButtonElement;
    expect(v2Submit.disabled).toBe(true);

    fireEvent.click(v2Checkbox);
    expect(v2Submit.disabled).toBe(false);
    fireEvent.click(v2Submit);

    // While V2's decision POST is in flight, V2 stays pending despite unrelated approved card!
    await waitFor(() => expect(v2Submit.textContent).toMatch(/Submitting Decision/i));
    expect(v2Card?.getAttribute("data-status")).toBe("pending");
    expect(decisionUrls).toEqual([`/api/bff/v1/approval-requests/${V2_REQ_ID}/decisions`]);
    expect(decisionPayloads[0]?.canonical_hash).toBe("c".repeat(64));
    expect(decisionPayloads[0]?.expected_row_version).toBe(1);
    expect(decisionPayloads[0]?.proposal_version).toBe(2);

    v2Status = "approved";
    delayedV2Decision.resolve(
      jsonResp(
        {
          id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
          workspace_id: "w1",
          project_id: TARGET_PROJECT_ID,
          approval_request_id: V2_REQ_ID,
          actor_user_id: "u1",
          decision: "approve",
          proposal_version: 2,
          canonical_hash: "c".repeat(64),
          comments: null,
          created_at: "2026-12-23T00:00:01Z",
        },
        201,
      ),
    );

    rerender(
      <QueryClientProvider client={client}>
        <G2ApprovalPanel userId="u1" workspaceId="w1" approvalRequest={unrelatedApproved} />
        <G2ApprovalPanel userId="u1" workspaceId="w1" approvalRequest={supersededV1} />
        <G2ApprovalPanel
          userId="u1"
          workspaceId="w1"
          approvalRequest={{ ...pendingV2, status: v2Status }}
        />
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(
        document
          .querySelector(`[data-approval-request-id="${V2_REQ_ID}"]`)
          ?.getAttribute("data-status"),
      ).toBe("approved"),
    );
    expect(
      document
        .querySelector(`[data-approval-request-id="${V1_REQ_ID}"]`)
        ?.getAttribute("data-status"),
    ).toBe("superseded");
    expect(screen.getAllByText("approved").length).toBeGreaterThanOrEqual(2);
  });
});
