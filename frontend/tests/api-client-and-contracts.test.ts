import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { analystFlowApi, ApiClientError, requestJson } from "@/lib/api/client";
import { parseProjectRecord } from "@/types/api";
import {
  PROJECT_DOMAINS,
  PROJECT_NAME_MAX_LENGTH,
  PROJECT_OBJECTIVE_MAX_LENGTH,
} from "@/types/project";

describe("Typed API Client & Contract Parity (NFR-MNT-004 / NFR-MNT-006)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("handles valid JSON success, X-Request-ID propagation, and /health/ready 200 & 503 states", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    fetchMock.mockResolvedValueOnce(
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
          headers: { "Content-Type": "application/json", "X-Request-ID": "req-me-1" },
        },
      ),
    );
    const me = await analystFlowApi.getMe();
    expect(me.display_name).toBe("Local Development Analyst");

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "not_ready",
          service: "analystflow-ai-api",
          version: "0.1.0",
          foundation_ready: false,
          full_product_ready: false,
          components: {
            configuration: "ready",
            database: "ready",
            migrations: "current",
            auth: "development_loopback_ready",
            workspace: "workspace_missing",
            hosted_auth: "not_implemented",
            worker: "not_implemented",
            ai_provider: "mock_uninitialized",
          },
        }),
        { status: 503, headers: { "Content-Type": "application/json" } },
      ),
    );
    const ready = await analystFlowApi.getHealthReady();
    expect(ready.httpStatus).toBe(503);
    expect(ready.payload.foundation_ready).toBe(false);
    expect(ready.payload.components.workspace).toBe("workspace_missing");
  });

  it("surfaces structured ProblemDetails errors, invalid contracts, non-JSON, network, timeout, and abort", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");

    // 1. Structured HTTP 409 conflict with request_id
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          code: "STALE_VERSION_CONFLICT",
          detail: "Resource version conflict; reload and retry with latest row_version.",
          request_id: "req-409",
          retryable: false,
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(
      analystFlowApi.updateProject("11111111-1111-1111-1111-111111111111", {
        expected_row_version: 1,
        name: "Updated",
      }),
    ).rejects.toMatchObject({
      kind: "http",
      status: 409,
      code: "STALE_VERSION_CONFLICT",
      requestId: "req-409",
      retryable: false,
    });

    // 2. Runtime contract validation rejects malformed payloads
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ id: "p1", domain: "unknown_domain" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await expect(requestJson("/api/bff/v1/projects/p1", parseProjectRecord)).rejects.toMatchObject({
      kind: "invalid_response",
      code: "CONTRACT_VALIDATION_FAILED",
      retryable: false,
    });

    // 3. Non-JSON response fails safely without exposing raw body
    fetchMock.mockResolvedValueOnce(
      new Response("<html>502 Bad Gateway Traceback</html>", {
        status: 502,
        headers: { "Content-Type": "text/html", "X-Request-ID": "req-502" },
      }),
    );
    await expect(analystFlowApi.listProjects()).rejects.toMatchObject({
      kind: "http",
      status: 502,
      code: "HTTP_502",
      requestId: "req-502",
    });

    // 4. Network failure
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(analystFlowApi.getMe()).rejects.toMatchObject({
      kind: "network",
      code: "BACKEND_UNREACHABLE",
    });

    // 5. External cancellation signal
    const controller = new AbortController();
    fetchMock.mockRejectedValueOnce(new DOMException("Aborted", "AbortError"));
    controller.abort();
    await expect(analystFlowApi.getMe(controller.signal)).rejects.toMatchObject({
      kind: "aborted",
      code: "REQUEST_ABORTED",
    });

    // 6. Disallowed non-BFF route rejected client-side
    await expect(
      requestJson("https://evil.example.com/steal", parseProjectRecord),
    ).rejects.toBeInstanceOf(ApiClientError);
  });

  it("enforces request timeout distinctly for POST mutations (uncertain outcome notice)", async () => {
    vi.useFakeTimers();
    vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => {
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("Aborted", "AbortError"));
        });
      });
    });

    const promise = requestJson("/api/bff/v1/projects", parseProjectRecord, {
      method: "POST",
      body: { name: "Timeout", business_objective: "Test", description: null, domain: "general" },
      timeoutMs: 50,
    });
    const assertion = expect(promise).rejects.toMatchObject({
      kind: "timeout",
      code: "REQUEST_TIMEOUT",
      retryable: false,
    });

    await vi.advanceTimersByTimeAsync(60);
    await assertion;
    vi.useRealTimers();
  });

  it("matches authoritative exported OpenAPI snapshot schemas, enums, and limits", () => {
    const openapiPath = path.resolve(__dirname, "../../contracts/openapi.foundation.json");
    const openapi = JSON.parse(fs.readFileSync(openapiPath, "utf8")) as {
      paths: Record<string, Record<string, unknown>>;
      components: {
        schemas: {
          ProjectDomain: { enum: string[] };
          ProjectCreateRequest: {
            required: string[];
            properties: Record<string, { maxLength?: number }>;
          };
          ProjectUpdateRequest: {
            required: string[];
            properties: Record<string, { minimum?: number; maxLength?: number }>;
          };
          ProjectRead: { required: string[]; properties: Record<string, unknown> };
          ProjectListResponse: { required: string[] };
          WorkspaceRead: { required: string[] };
          WorkspaceListResponse: { required: string[] };
          CurrentUserResponse: { required: string[] };
          ReadinessResponse: { required: string[] };
          LivenessResponse: { required: string[] };
          HTTPValidationError: { properties: Record<string, unknown> };
        };
      };
    };

    expect(Object.keys(openapi.paths).sort()).toEqual([
      "/api/v1/analytical-plans/{plan_id}",
      "/api/v1/analytical-plans/{plan_id}/revisions",
      "/api/v1/analytical-plans/{plan_id}/versions",
      "/api/v1/analytical-results/{result_id}",
      "/api/v1/analytical-results/{result_id}/download",
      "/api/v1/analytical-results/{result_id}/methodology",
      "/api/v1/analytical-tools",
      "/api/v1/analytical-tools/{tool_id}",
      "/api/v1/analytical-tools/{tool_id}/schema",
      "/api/v1/approval-requests",
      "/api/v1/approval-requests/{request_id}",
      "/api/v1/approval-requests/{request_id}/decisions",
      "/api/v1/approval-requests/{request_id}/invalidations",
      "/api/v1/conversations/{conversation_id}",
      "/api/v1/conversations/{conversation_id}/messages",
      "/api/v1/dataset-versions/{version_id}",
      "/api/v1/dataset-versions/{version_id}/preview",
      "/api/v1/dataset-versions/{version_id}/profile",
      "/api/v1/dataset-versions/{version_id}/profile-jobs",
      "/api/v1/dataset-versions/{version_id}/quality",
      "/api/v1/dataset-versions/{version_id}/schema",
      "/api/v1/datasets/{dataset_id}",
      "/api/v1/datasets/{dataset_id}/restorations",
      "/api/v1/datasets/{dataset_id}/versions",
      "/api/v1/datasets/{dataset_id}/worksheet-selections",
      "/api/v1/datasets/{dataset_id}/worksheets",
      "/api/v1/jobs/{job_id}",
      "/api/v1/jobs/{job_id}/attempts",
      "/api/v1/jobs/{job_id}/cancel",
      "/api/v1/me",
      "/api/v1/plan-versions/{plan_version_id}",
      "/api/v1/plan-versions/{plan_version_id}/review-requests",
      "/api/v1/plan-versions/{plan_version_id}/steps",
      "/api/v1/projects",
      "/api/v1/projects/{project_id}",
      "/api/v1/projects/{project_id}/analytical-plans",
      "/api/v1/projects/{project_id}/conversations",
      "/api/v1/projects/{project_id}/datasets",
      "/api/v1/projects/{project_id}/usage",
      "/api/v1/projects/{project_id}/workflows",
      "/api/v1/tool-executions/{execution_id}",
      "/api/v1/transformations/{proposal_id}",
      "/api/v1/transformations/{proposal_id}/executions",
      "/api/v1/transformations/{proposal_id}/preview",
      "/api/v1/transformations/{proposal_id}/result",
      "/api/v1/transformations/{proposal_id}/review-requests",
      "/api/v1/validation-reports/{report_id}",
      "/api/v1/validation-reports/{report_id}/checks",
      "/api/v1/workflows/{workflow_id}",
      "/api/v1/workflows/{workflow_id}/cancel",
      "/api/v1/workflows/{workflow_id}/events",
      "/api/v1/workflows/{workflow_id}/executions",
      "/api/v1/workflows/{workflow_id}/jobs",
      "/api/v1/workflows/{workflow_id}/pause",
      "/api/v1/workflows/{workflow_id}/progress",
      "/api/v1/workflows/{workflow_id}/results",
      "/api/v1/workflows/{workflow_id}/resume",
      "/api/v1/workflows/{workflow_id}/retry",
      "/api/v1/workflows/{workflow_id}/start",
      "/api/v1/workflows/{workflow_id}/steps",
      "/api/v1/workflows/{workflow_id}/transformations",
      "/api/v1/workflows/{workflow_id}/usage",
      "/api/v1/workflows/{workflow_id}/validation-reports",
      "/api/v1/workspaces",
      "/api/v1/workspaces/{workspace_id}",
      "/api/v1/workspaces/{workspace_id}/budgets",
      "/api/v1/workspaces/{workspace_id}/usage",
      "/health/live",
      "/health/ready",
    ]);
    expect(Object.keys(openapi.paths["/api/v1/projects"]!).sort()).toEqual(["get", "post"]);
    expect(Object.keys(openapi.paths["/api/v1/projects/{project_id}"]!).sort()).toEqual([
      "delete",
      "get",
      "patch",
    ]);

    const schemas = openapi.components.schemas;
    expect(schemas.ProjectDomain.enum).toEqual(PROJECT_DOMAINS.map((d) => d.value));
    expect(schemas.ProjectCreateRequest.required.sort()).toEqual(["business_objective", "name"]);
    expect(schemas.ProjectCreateRequest.properties.name?.maxLength).toBe(PROJECT_NAME_MAX_LENGTH);
    expect(schemas.ProjectCreateRequest.properties.business_objective?.maxLength).toBe(
      PROJECT_OBJECTIVE_MAX_LENGTH,
    );
    expect(schemas.ProjectUpdateRequest.required).toEqual(["expected_row_version"]);
    expect(schemas.ProjectUpdateRequest.properties.expected_row_version?.minimum).toBe(1);
    expect(schemas.ProjectListResponse.required.sort()).toEqual([
      "has_more",
      "items",
      "limit",
    ]);
    expect(schemas.WorkspaceListResponse.required.sort()).toEqual([
      "has_more",
      "items",
      "limit",
    ]);
    expect(schemas.WorkspaceRead.required.sort()).toEqual([
      "created_at",
      "id",
      "name",
      "owner_user_id",
      "row_version",
      "status",
      "updated_at",
    ]);
    expect(schemas.LivenessResponse.required.sort()).toEqual([
      "service",
      "status",
      "version",
    ]);
    expect(schemas.HTTPValidationError.properties).toHaveProperty("detail");
    expect(schemas.ProjectRead.required.sort()).toEqual([
      "business_objective",
      "created_at",
      "description",
      "domain",
      "id",
      "name",
      "row_version",
      "status",
      "updated_at",
      "workspace_id",
    ]);
    expect(schemas.CurrentUserResponse.required.sort()).toEqual([
      "auth_mode",
      "display_name",
      "hosted_auth_implemented",
      "status",
      "user_id",
    ]);
    expect(schemas.ReadinessResponse.required).toContain("full_product_ready");

    // Phase 4.6 dataset, worksheet, version, profiling, quality, and job schema parity
    const allSchemas = openapi.components.schemas as Record<string, { required?: string[] }>;
    expect(allSchemas.DatasetApiRead?.required?.sort()).toEqual([
      "created_at",
      "id",
      "original_artifact_id",
      "original_filename",
      "project_id",
      "row_version",
      "source_format",
      "status",
      "updated_at",
      "workspace_id",
    ]);
    expect(allSchemas.WorksheetInfo?.required?.sort()).toEqual(["sheet_index", "sheet_name"]);
    expect(allSchemas.DatasetVersionApiRead?.required?.sort()).toEqual([
      "artifact_id",
      "column_count",
      "columns",
      "created_at",
      "dataset_id",
      "id",
      "is_restoration",
      "project_id",
      "row_count",
      "version_number",
      "workspace_id",
    ]);
    expect(allSchemas.DatasetProfileRead?.required).toContain("sensitivity_disclaimer");
    expect(allSchemas.DatasetQualityReportRead?.required).toContain("quality_status");
    expect(allSchemas.JobRead?.required).toContain("fencing_token");
    expect(allSchemas.JobAttemptRead?.required).toContain("attempt_number");
  });
});
