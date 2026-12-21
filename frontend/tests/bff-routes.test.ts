import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET as getHealthReady } from "@/app/api/bff/health/ready/route";
import { GET as getMeRoute } from "@/app/api/bff/v1/me/route";
import { GET as getProjectRoute, PATCH as patchProjectRoute } from "@/app/api/bff/v1/projects/[projectId]/route";
import { GET as listProjectsRoute, POST as createProjectRoute } from "@/app/api/bff/v1/projects/route";
import { GET as getWorkspaceRoute } from "@/app/api/bff/v1/workspaces/[workspaceId]/route";

describe("Controlled Next.js BFF Route Handlers & Security Boundaries", () => {
  const originalBackendUrl = process.env.BACKEND_API_BASE_URL;

  beforeEach(() => {
    process.env.BACKEND_API_BASE_URL = "http://127.0.0.1:8000";
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (originalBackendUrl === undefined) {
      delete process.env.BACKEND_API_BASE_URL;
    } else {
      process.env.BACKEND_API_BASE_URL = originalBackendUrl;
    }
  });

  it("strips untrusted cookie/identity headers while rejecting unexpected Authorization headers with 401", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          user_id: "00000000-0000-0000-0000-000000000001",
          display_name: "Local Development Analyst",
          status: "active",
          auth_mode: "development_loopback",
          hosted_auth_implemented: false,
        }),
        {
          status: 200,
          headers: { "Content-Type": "application/json", "X-Request-ID": "trace-me-9" },
        },
      ),
    );

    const req = new NextRequest("http://127.0.0.1:3000/api/bff/v1/me", {
      method: "GET",
      headers: {
        Cookie: "session=secret-cookie",
        "X-User-ID": "99999999-9999-9999-9999-999999999999",
        "X-Workspace-ID": "88888888-8888-8888-8888-888888888888",
        "X-Role": "admin",
        "X-Forwarded-For": "10.0.0.1",
      },
    });

    const res = await getMeRoute(req);
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store, max-age=0");
    expect(res.headers.get("x-request-id")).toBe("trace-me-9");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [calledUrl, calledInit] = fetchMock.mock.calls[0]!;
    expect(calledUrl).toBe("http://127.0.0.1:8000/api/v1/me");
    const sentHeaders = calledInit?.headers as Record<string, string>;
    expect(sentHeaders).not.toHaveProperty("Cookie");
    expect(sentHeaders).not.toHaveProperty("Authorization");
    expect(sentHeaders).not.toHaveProperty("X-User-ID");
    expect(sentHeaders).not.toHaveProperty("X-Workspace-ID");
    expect(sentHeaders).not.toHaveProperty("X-Role");
    expect(sentHeaders).not.toHaveProperty("X-Forwarded-For");
    expect(calledInit?.redirect).toBe("manual");

    // Unexpected Authorization header MUST fail with 401 rather than falling back to dev user.
    const bearerReq = new NextRequest("http://127.0.0.1:3000/api/bff/v1/me", {
      method: "GET",
      headers: { Authorization: "Bearer forged-token" },
    });
    const bearerRes = await getMeRoute(bearerReq);
    expect(bearerRes.status).toBe(401);
    expect((await bearerRes.json()).code).toBe("UNAUTHORIZED");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("rejects non-loopback hosts, unapproved ports, and URL query/path suffixes (SSRF protection)", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    for (const badTarget of [
      "https://evil.example.com",
      "http://127.0.0.1:5432",
      "http://127.0.0.1:8000/extra?foo=bar",
      "http://user:pass@127.0.0.1:8000",
    ]) {
      process.env.BACKEND_API_BASE_URL = badTarget;
      const req = new NextRequest("http://127.0.0.1:3000/api/bff/v1/me");
      const res = await getMeRoute(req);
      expect(res.status).toBe(500);
      expect((await res.json()).code).toBe("BFF_CONFIGURATION_ERROR");
    }
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects invalid UUID route parameters and invalid query parameters with 422 before upstream call", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    const wsRes = await getWorkspaceRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/workspaces/..%2Fetc"),
      { params: Promise.resolve({ workspaceId: "../etc" }) },
    );
    expect(wsRes.status).toBe(422);

    const projRes = await getProjectRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects/not-a-uuid"),
      { params: Promise.resolve({ projectId: "not-a-uuid" }) },
    );
    expect(projRes.status).toBe(422);

    const listBadLimit = await listProjectsRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects?limit=999"),
    );
    expect(listBadLimit.status).toBe(422);

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("enforces BFF Origin/Sec-Fetch-Site CSRF and JSON Content-Type guards on POST/PATCH mutations", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    const crossOrigin = await createProjectRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects", {
        method: "POST",
        headers: {
          Origin: "https://attacker.example",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ name: "CSRF", business_objective: "Hijack" }),
      }),
    );
    expect(crossOrigin.status).toBe(403);
    expect((await crossOrigin.json()).code).toBe("ORIGIN_NOT_ALLOWED");

    const crossSite = await patchProjectRoute(
      new NextRequest(
        "http://127.0.0.1:3000/api/bff/v1/projects/11111111-1111-1111-1111-111111111111",
        {
          method: "PATCH",
          headers: {
            "Sec-Fetch-Site": "cross-site",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ expected_row_version: 1, name: "Hijack" }),
        },
      ),
      { params: Promise.resolve({ projectId: "11111111-1111-1111-1111-111111111111" }) },
    );
    expect(crossSite.status).toBe(403);
    expect((await crossSite.json()).code).toBe("CROSS_SITE_REQUEST_BLOCKED");

    const wrongCt = await createProjectRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects", {
        method: "POST",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "text/plain",
        },
        body: '{"name":"Plain"}',
      }),
    );
    expect(wrongCt.status).toBe(415);
    expect((await wrongCt.json()).code).toBe("UNSUPPORTED_MEDIA_TYPE");

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("blocks upstream 3xx redirects, preserves 503 readiness, and sanitizes upstream timeouts", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    // 1. Redirect blocked -> 502
    fetchMock.mockResolvedValueOnce(
      new Response(null, { status: 302, headers: { Location: "https://evil.example" } }),
    );
    const redirRes = await listProjectsRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects"),
    );
    expect(redirRes.status).toBe(502);
    expect((await redirRes.json()).code).toBe("UPSTREAM_REDIRECT_BLOCKED");

    // 2. Preserves backend 503 readiness status and JSON body
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ status: "not_ready", foundation_ready: false }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const readyRes = await getHealthReady(
      new NextRequest("http://127.0.0.1:3000/api/bff/health/ready"),
    );
    expect(readyRes.status).toBe(503);
    expect((await readyRes.json()).status).toBe("not_ready");

    // 3. Upstream timeout -> 504 BACKEND_TIMEOUT
    fetchMock.mockRejectedValueOnce(new DOMException("Timed out", "TimeoutError"));
    const timeoutRes = await listProjectsRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects"),
    );
    expect(timeoutRes.status).toBe(504);
    expect((await timeoutRes.json()).code).toBe("BACKEND_TIMEOUT");
  });

  it("enforces streaming 64 KiB request limit without trusting Content-Length and caps upstream responses", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    // 1. Chunked oversized request (> 64 KiB) with misleading small Content-Length
    const hugeChunk = new Uint8Array(70 * 1024).fill(97);
    const oversizedReq = new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects", {
      method: "POST",
      headers: {
        Origin: "http://127.0.0.1:3000",
        "Content-Type": "application/json",
        "Content-Length": "16",
      },
      body: hugeChunk,
    });
    const oversizedRes = await createProjectRoute(oversizedReq);
    expect(oversizedRes.status).toBe(413);
    expect((await oversizedRes.json()).code).toBe("PAYLOAD_TOO_LARGE");
    expect(fetchMock).not.toHaveBeenCalled();

    // 2. Oversized upstream response (> 1 MiB) aborted safely
    const hugeRespBytes = new Uint8Array(1100 * 1024).fill(32);
    fetchMock.mockResolvedValueOnce(
      new Response(hugeRespBytes, {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const tooBigUp = await listProjectsRoute(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects"),
    );
    expect(tooBigUp.status).toBe(502);
    expect((await tooBigUp.json()).code).toBe("UPSTREAM_RESPONSE_TOO_LARGE");
  });
});
