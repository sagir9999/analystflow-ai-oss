import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  GET as getProjectDatasets,
  POST as postProjectDataset,
} from "@/app/api/bff/v1/projects/[projectId]/datasets/route";
import { GET as getWorksheets } from "@/app/api/bff/v1/datasets/[datasetId]/worksheets/route";
import { POST as postWorksheetSelection } from "@/app/api/bff/v1/datasets/[datasetId]/worksheet-selections/route";
import { POST as postProfileJob } from "@/app/api/bff/v1/dataset-versions/[versionId]/profile-jobs/route";
import { GET as getQuality } from "@/app/api/bff/v1/dataset-versions/[versionId]/quality/route";
import { GET as getJob } from "@/app/api/bff/v1/jobs/[jobId]/route";
import { GET as getJobAttempts } from "@/app/api/bff/v1/jobs/[jobId]/attempts/route";
import { GET as getProfile } from "@/app/api/bff/v1/dataset-versions/[versionId]/profile/route";

const VALID_ID = "11111111-1111-4111-8111-111111111111";

describe("Dataset, Profiling & Job BFF Routes (Security & Parity)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("rejects invalid UUIDs, Authorization headers, cross-site CSRF, non-multipart, and oversized uploads", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    // Bad UUID -> 422
    const badId = await getProjectDatasets(
      new NextRequest("http://127.0.0.1:3000/api/bff/v1/projects/not-a-uuid/datasets"),
      { params: Promise.resolve({ projectId: "not-a-uuid" }) },
    );
    expect(badId.status).toBe(422);

    // Unexpected Authorization header -> 401
    const authRes = await postProjectDataset(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`, {
        method: "POST",
        headers: {
          Authorization: "Bearer spoofed",
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "multipart/form-data; boundary=abc",
        },
        body: "--abc--",
      }),
      { params: Promise.resolve({ projectId: VALID_ID }) },
    );
    expect(authRes.status).toBe(401);

    // Cross-site CSRF -> 403
    const csrfRes = await postProjectDataset(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`, {
        method: "POST",
        headers: {
          "Sec-Fetch-Site": "cross-site",
          "Content-Type": "multipart/form-data; boundary=abc",
        },
        body: "--abc--",
      }),
      { params: Promise.resolve({ projectId: VALID_ID }) },
    );
    expect(csrfRes.status).toBe(403);

    // Bad Origin -> 403
    const badOrigin = await postProjectDataset(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`, {
        method: "POST",
        headers: {
          Origin: "https://evil.example.com",
          "Content-Type": "multipart/form-data; boundary=abc",
        },
        body: "--abc--",
      }),
      { params: Promise.resolve({ projectId: VALID_ID }) },
    );
    expect(badOrigin.status).toBe(403);

    // Non-multipart upload -> 415
    const wrongType = await postProjectDataset(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`, {
        method: "POST",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "application/json",
        },
        body: "{}",
      }),
      { params: Promise.resolve({ projectId: VALID_ID }) },
    );
    expect(wrongType.status).toBe(415);

    // Oversized Content-Length -> 413
    const tooLarge = await postProjectDataset(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`, {
        method: "POST",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "multipart/form-data; boundary=abc",
          "Content-Length": String(30 * 1024 * 1024),
        },
        body: "--abc--",
      }),
      { params: Promise.resolve({ projectId: VALID_ID }) },
    );
    expect(tooLarge.status).toBe(413);

    // Worksheet selection rejects non-JSON -> 415
    const nonJsonSel = await postWorksheetSelection(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}/worksheet-selections`, {
        method: "POST",
        headers: { Origin: "http://127.0.0.1:3000", "Content-Type": "text/plain" },
        body: "hello",
      }),
      { params: Promise.resolve({ datasetId: VALID_ID }) },
    );
    expect(nonJsonSel.status).toBe(415);

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards valid multipart uploads preserving boundary while stripping untrusted headers", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          id: VALID_ID,
          workspace_id: VALID_ID,
          project_id: VALID_ID,
          original_artifact_id: VALID_ID,
          source_format: "csv",
          original_filename: "sample.csv",
          status: "active",
          active_version_id: VALID_ID,
          row_version: 1,
          created_at: "2026-12-21T00:00:00Z",
          updated_at: "2026-12-21T00:00:00Z",
        }),
        { status: 201, headers: { "Content-Type": "application/json", "X-Request-ID": "up-1" } },
      ),
    );

    const form = new FormData();
    form.append("file", new File(["a,b\n1,2\n"], "sample.csv", { type: "text/csv" }));
    const req = new NextRequest(`http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`, {
      method: "POST",
      headers: {
        Origin: "http://127.0.0.1:3000",
        Cookie: "session=secret",
        "X-User-ID": "99999999-9999-4999-8999-999999999999",
        "X-Role": "admin",
        "X-Forwarded-For": "10.0.0.1",
      },
      body: form,
    });

    const res = await postProjectDataset(req, { params: Promise.resolve({ projectId: VALID_ID }) });
    expect(res.status).toBe(201);
    expect(res.headers.get("cache-control")).toBe("no-store, max-age=0");
    expect(fetchMock).toHaveBeenCalledTimes(1);

    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8000/api/v1/projects/${VALID_ID}/datasets`);
    const headers = init?.headers as Record<string, string>;
    expect(headers["Content-Type"]).toContain("multipart/form-data; boundary=");
    expect(headers.Origin).toBe("http://127.0.0.1:3000");
    expect(headers.Cookie).toBeUndefined();
    expect(headers["X-User-ID"]).toBeUndefined();
    expect(headers["X-Role"]).toBeUndefined();
    expect(headers["X-Forwarded-For"]).toBeUndefined();
  });

  it("forwards worksheet, profile-job, quality, job, and attempts routes cleanly", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    await getWorksheets(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}/worksheets`),
      { params: Promise.resolve({ datasetId: VALID_ID }) },
    );
    await postProfileJob(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VALID_ID}/profile-jobs`, {
        method: "POST",
        headers: { Origin: "http://127.0.0.1:3000", "Content-Type": "application/json" },
        body: "{}",
      }),
      { params: Promise.resolve({ versionId: VALID_ID }) },
    );
    await getQuality(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VALID_ID}/quality`),
      { params: Promise.resolve({ versionId: VALID_ID }) },
    );
    await getJob(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/jobs/${VALID_ID}`),
      { params: Promise.resolve({ jobId: VALID_ID }) },
    );
    await getJobAttempts(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/jobs/${VALID_ID}/attempts`),
      { params: Promise.resolve({ jobId: VALID_ID }) },
    );

    const calledUrls = fetchMock.mock.calls.map(([u]) => String(u));
    expect(calledUrls).toEqual([
      `http://127.0.0.1:8000/api/v1/datasets/${VALID_ID}/worksheets`,
      `http://127.0.0.1:8000/api/v1/dataset-versions/${VALID_ID}/profile-jobs`,
      `http://127.0.0.1:8000/api/v1/dataset-versions/${VALID_ID}/quality`,
      `http://127.0.0.1:8000/api/v1/jobs/${VALID_ID}`,
      `http://127.0.0.1:8000/api/v1/jobs/${VALID_ID}/attempts`,
    ]);
  });

  it("enforces streaming multipart 26 MiB cap without Content-Length and 1 MiB vs 4 MiB response caps", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    // 1. Streaming multipart > 26 MiB without Content-Length header -> 413 DATASET_TOO_LARGE
    const chunk = new Uint8Array(1024 * 1024); // 1 MiB chunk
    let sent = 0;
    const oversizedStream = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (sent >= 27) {
          controller.close();
          return;
        }
        sent += 1;
        controller.enqueue(chunk);
      },
    });
    const streamReq = new NextRequest(
      `http://127.0.0.1:3000/api/bff/v1/projects/${VALID_ID}/datasets`,
      {
        method: "POST",
        headers: {
          Origin: "http://127.0.0.1:3000",
          "Content-Type": "multipart/form-data; boundary=stream-bound",
        },
        body: oversizedStream,
        duplex: "half",
      } as unknown as NonNullable<ConstructorParameters<typeof NextRequest>[1]>,
    );
    const streamRes = await postProjectDataset(streamReq, {
      params: Promise.resolve({ projectId: VALID_ID }),
    });
    expect(streamRes.status).toBe(413);
    expect((await streamRes.json()).code).toBe("DATASET_TOO_LARGE");
    expect(fetchMock).not.toHaveBeenCalled();

    // 2. Non-profile route (/worksheets) enforces default 1 MiB upstream response cap -> 502
    const over1Mib = JSON.stringify({ data: "x".repeat(1024 * 1024 + 128) });
    fetchMock.mockResolvedValueOnce(
      new Response(over1Mib, {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const wsTooLarge = await getWorksheets(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/datasets/${VALID_ID}/worksheets`),
      { params: Promise.resolve({ datasetId: VALID_ID }) },
    );
    expect(wsTooLarge.status).toBe(502);
    expect((await wsTooLarge.json()).code).toBe("UPSTREAM_RESPONSE_TOO_LARGE");

    // 3. Scoped /profile route permits ~2 MiB payload (< 4 MiB cap) -> 200
    const twoMib = JSON.stringify({ pad: "p".repeat(2 * 1024 * 1024) });
    fetchMock.mockResolvedValueOnce(
      new Response(twoMib, {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const profOk = await getProfile(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VALID_ID}/profile`),
      { params: Promise.resolve({ versionId: VALID_ID }) },
    );
    expect(profOk.status).toBe(200);

    // 4. Scoped /profile route rejects > 4 MiB payload -> 502 UPSTREAM_RESPONSE_TOO_LARGE
    const over4Mib = JSON.stringify({ pad: "p".repeat(4 * 1024 * 1024 + 128) });
    fetchMock.mockResolvedValueOnce(
      new Response(over4Mib, {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    const profTooLarge = await getProfile(
      new NextRequest(`http://127.0.0.1:3000/api/bff/v1/dataset-versions/${VALID_ID}/profile`),
      { params: Promise.resolve({ versionId: VALID_ID }) },
    );
    expect(profTooLarge.status).toBe(502);
    expect((await profTooLarge.json()).code).toBe("UPSTREAM_RESPONSE_TOO_LARGE");
  });
});
