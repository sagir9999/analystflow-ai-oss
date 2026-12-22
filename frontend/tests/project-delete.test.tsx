import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DELETE as deleteProjectRoute } from "@/app/api/bff/v1/projects/[projectId]/route";
import { ProjectDeletePanel } from "@/components/projects/project-delete-panel";
import { ApiClientError } from "@/lib/api/client";
import type { ProjectDeleteResponse } from "@/types/api";
import type { ProjectRecord } from "@/types/project";

const VALID_PROJECT_ID = "11111111-1111-4111-8111-111111111111";

function makeProject(overrides: Partial<ProjectRecord> = {}): ProjectRecord {
  return {
    id: VALID_PROJECT_ID,
    workspace_id: "00000000-0000-0000-0000-000000000001",
    name: "Phase 4.15 Empty Project",
    business_objective: "Test controlled deletion UI",
    description: null,
    domain: "general",
    status: "draft",
    row_version: 2,
    created_at: "2026-12-23T00:00:00Z",
    updated_at: "2026-12-23T00:00:00Z",
    ...overrides,
  };
}

function renderWithClient(node: React.ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    queryClient,
    ...render(<QueryClientProvider client={queryClient}>{node}</QueryClientProvider>),
  };
}

describe("BFF DELETE /api/bff/v1/projects/[projectId]", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("rejects invalid UUID, row version, and Idempotency-Key parameters", async () => {
    const badUuid = new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects/bad-id", {
      method: "DELETE",
      headers: { Origin: "http://127.0.0.1:3000" },
    });
    expect((await deleteProjectRoute(badUuid, { params: Promise.resolve({ projectId: "bad-id" }) })).status).toBe(422);

    const badRv = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/projects/${VALID_PROJECT_ID}?expected_row_version=0`,
      { method: "DELETE", headers: { Origin: "http://127.0.0.1:3000" } },
    );
    expect(
      (await deleteProjectRoute(badRv, { params: Promise.resolve({ projectId: VALID_PROJECT_ID }) }))
        .status,
    ).toBe(422);

    const badKey = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/projects/${VALID_PROJECT_ID}`,
      {
        method: "DELETE",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Idempotency-Key": "invalid key with spaces",
        },
      },
    );
    expect(
      (await deleteProjectRoute(badKey, { params: Promise.resolve({ projectId: VALID_PROJECT_ID }) }))
        .status,
    ).toBe(422);
  });

  it("blocks cross-site bodyless DELETE requests via CSRF checks", async () => {
    const crossSite = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/projects/${VALID_PROJECT_ID}`,
      {
        method: "DELETE",
        headers: {
          Origin: "https://attacker.example",
          "Sec-Fetch-Site": "cross-site",
        },
      },
    );
    const resp = await deleteProjectRoute(crossSite, {
      params: Promise.resolve({ projectId: VALID_PROJECT_ID }),
    });
    expect(resp.status).toBe(403);
  });

  it("forwards valid bodyless DELETE with expected_row_version, Idempotency-Key, and no-store", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          project_id: VALID_PROJECT_ID,
          status: "deleted",
          already_deleted: false,
          pending_cleanup_count: 0,
          cleanup_status: "complete",
          released_quota_bytes: 0,
          retained_audit_events_count: 1,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const req = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/projects/${VALID_PROJECT_ID}?expected_row_version=2`,
      {
        method: "DELETE",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Idempotency-Key": "del-key-123",
        },
      },
    );
    const resp = await deleteProjectRoute(req, {
      params: Promise.resolve({ projectId: VALID_PROJECT_ID }),
    });
    expect(resp.status).toBe(200);
    expect(resp.headers.get("cache-control")).toBe("no-store, max-age=0");
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [url, init] = fetchSpy.mock.calls[0]!;
    expect(String(url)).toContain(`/api/v1/projects/${VALID_PROJECT_ID}?expected_row_version=2`);
    expect(init?.method).toBe("DELETE");
    expect((init?.headers as Record<string, string>)["Idempotency-Key"]).toBe("del-key-123");
  });
});

describe("ProjectDeletePanel", () => {
  it("requires explicit confirmation and preserves stable Idempotency-Key across manual retries", async () => {
    const seenKeys: string[] = [];
    const onDeleted = vi.fn();
    const onDelete = vi.fn(async (opts: { expectedRowVersion: number; idempotencyKey: string }) => {
      seenKeys.push(opts.idempotencyKey);
      if (seenKeys.length === 1) {
        throw new ApiClientError({
          kind: "network",
          code: "NETWORK_ERROR",
          detail: "Connection dropped.",
        });
      }
      return {
        project_id: VALID_PROJECT_ID,
        status: "deleted",
        already_deleted: false,
        pending_cleanup_count: 0,
        cleanup_status: "complete",
        released_quota_bytes: 0,
        retained_audit_events_count: 1,
      } satisfies ProjectDeleteResponse;
    });

    renderWithClient(
      <ProjectDeletePanel
        project={makeProject()}
        userId="u1"
        workspaceId="w1"
        onDelete={onDelete}
        onDeleted={onDeleted}
      />,
    );

    const deleteBtn = screen.getByRole("button", { name: /delete project/i });
    expect(deleteBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox"));
    expect(deleteBtn).toBeEnabled();

    fireEvent.click(deleteBtn);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/NETWORK_ERROR/i));
    expect(onDeleted).not.toHaveBeenCalled();

    fireEvent.click(deleteBtn);
    await waitFor(() => expect(onDeleted).toHaveBeenCalledTimes(1));
    expect(seenKeys).toHaveLength(2);
    expect(seenKeys[0]).toBe(seenKeys[1]);
  });

  it("surfaces PROJECT_REFERENCED, STALE_VERSION_CONFLICT reload recovery, and pending_reconciliation honesty", async () => {
    const onReloadLatest = vi.fn(async () => undefined);
    const onDeleted = vi.fn();
    const onDelete = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiClientError({
          kind: "http",
          status: 409,
          code: "PROJECT_REFERENCED",
          detail: "Project cannot be deleted while references remain (workflows=1).",
        }),
      )
      .mockRejectedValueOnce(
        new ApiClientError({
          kind: "http",
          status: 409,
          code: "STALE_VERSION_CONFLICT",
          detail: "Project row_version mismatch.",
        }),
      )
      .mockResolvedValueOnce({
        project_id: VALID_PROJECT_ID,
        status: "deleted",
        already_deleted: false,
        pending_cleanup_count: 2,
        cleanup_status: "pending_reconciliation",
        released_quota_bytes: 0,
        retained_audit_events_count: 3,
      } satisfies ProjectDeleteResponse);

    renderWithClient(
      <ProjectDeletePanel
        project={makeProject()}
        userId="u1"
        workspaceId="w1"
        onReloadLatest={onReloadLatest}
        onDelete={onDelete}
        onDeleted={onDeleted}
      />,
    );

    const checkbox = screen.getByRole("checkbox");
    const deleteBtn = screen.getByRole("button", { name: /delete project/i });
    fireEvent.click(checkbox);

    // 1. Reference conflict
    fireEvent.click(deleteBtn);
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/PROJECT_REFERENCED/i),
    );
    expect(onDeleted).not.toHaveBeenCalled();

    // 2. Stale conflict with reload action
    fireEvent.click(deleteBtn);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /reload latest project/i })).toBeVisible(),
    );
    fireEvent.click(screen.getByRole("button", { name: /reload latest project/i }));
    expect(onReloadLatest).toHaveBeenCalledTimes(1);

    // 3. Pending reconciliation feedback
    fireEvent.click(checkbox);
    fireEvent.click(deleteBtn);
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(/pending_reconciliation/i),
    );
    expect(screen.getByRole("status")).toHaveTextContent(/not complete/i);
  });
});
