/**
 * Reusable typed frontend API client communicating strictly through same-origin BFF routes.
 */

import {
  parseCurrentUserResponse,
  parseLivenessResponse,
  parseProblemDetails,
  parseProjectListResponse,
  parseProjectRecord,
  parseReadinessResponse,
  parseWorkspaceListResponse,
  parseWorkspaceRecord,
  type CurrentUserResponse,
  type HealthReadyStatus,
  type LivenessResponse,
  type ProjectCreatePayload,
  type ProjectListResponse,
  type ProjectRecord,
  type ProjectUpdatePayload,
  type WorkspaceListResponse,
  type WorkspaceRecord,
} from "@/types/api";

export type ApiErrorKind = "http" | "network" | "timeout" | "aborted" | "invalid_response";

export class ApiClientError extends Error {
  readonly kind: ApiErrorKind;
  readonly status?: number;
  readonly code: string;
  readonly detail: string;
  readonly requestId: string | null;
  readonly retryable: boolean;

  constructor(params: {
    kind: ApiErrorKind;
    status?: number;
    code: string;
    detail: string;
    requestId?: string | null;
    retryable?: boolean;
  }) {
    super(params.detail);
    this.name = "ApiClientError";
    this.kind = params.kind;
    this.status = params.status;
    this.code = params.code;
    this.detail = params.detail;
    this.requestId = params.requestId ?? null;
    this.retryable = params.retryable ?? false;
  }
}

export interface RequestOptions {
  readonly method?: "GET" | "POST" | "PATCH";
  readonly body?: unknown;
  readonly signal?: AbortSignal;
  readonly timeoutMs?: number;
  readonly allowedErrorStatuses?: readonly number[];
}

const DEFAULT_TIMEOUT_MS = 8000;

function sanitizeFallbackMessage(status: number): string {
  if (status === 401) return "Authentication is required or has not been provisioned.";
  if (status === 403) return "Access to this workspace resource is denied.";
  if (status === 404) return "Requested resource was not found.";
  if (status === 409) return "Resource version conflict detected; reload latest data.";
  if (status === 422) return "Submitted input failed validation.";
  if (status >= 500) return "Backend service failed to complete the request.";
  return `Request failed with HTTP status ${status}.`;
}

export async function requestJson<T>(
  path: string,
  parser: (raw: unknown) => T,
  options: RequestOptions = {},
): Promise<{ status: number; data: T; requestId: string | null }> {
  if (!path.startsWith("/api/bff/")) {
    throw new ApiClientError({
      kind: "invalid_response",
      code: "INVALID_BFF_PATH",
      detail: "Frontend API calls must target approved same-origin BFF routes.",
      retryable: false,
    });
  }

  const method = options.method ?? "GET";
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => controller.abort();
  if (options.signal) {
    if (options.signal.aborted) {
      controller.abort();
    } else {
      options.signal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  let serializedBody: string | undefined;
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    serializedBody = JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: serializedBody,
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal,
    });
  } catch (err) {
    clearTimeout(timer);
    if (options.signal) {
      options.signal.removeEventListener("abort", onExternalAbort);
    }
    if (timedOut) {
      throw new ApiClientError({
        kind: "timeout",
        code: "REQUEST_TIMEOUT",
        detail:
          method === "POST"
            ? "Request timed out after submission. Outcome is uncertain; refresh projects before retrying."
            : "Request timed out while waiting for the backend.",
        retryable: method === "GET",
      });
    }
    if (options.signal?.aborted || (err instanceof DOMException && err.name === "AbortError")) {
      throw new ApiClientError({
        kind: "aborted",
        code: "REQUEST_ABORTED",
        detail: "Request was cancelled.",
        retryable: false,
      });
    }
    throw new ApiClientError({
      kind: "network",
      code: "BACKEND_UNREACHABLE",
      detail: "Unable to reach the local backend service through the BFF.",
      retryable: method === "GET",
    });
  } finally {
    clearTimeout(timer);
    if (options.signal) {
      options.signal.removeEventListener("abort", onExternalAbort);
    }
  }

  const headerRequestId = response.headers.get("x-request-id");
  const contentType = response.headers.get("content-type") ?? "";

  if (!contentType.toLowerCase().includes("application/json")) {
    if (response.ok) {
      throw new ApiClientError({
        kind: "invalid_response",
        status: response.status,
        code: "INVALID_RESPONSE_TYPE",
        detail: "Backend returned unexpected non-JSON content.",
        requestId: headerRequestId,
        retryable: false,
      });
    }
    throw new ApiClientError({
      kind: "http",
      status: response.status,
      code: `HTTP_${response.status}`,
      detail: sanitizeFallbackMessage(response.status),
      requestId: headerRequestId,
      retryable: response.status >= 500 && method === "GET",
    });
  }

  let parsedBody: unknown;
  try {
    parsedBody = await response.json();
  } catch {
    throw new ApiClientError({
      kind: "invalid_response",
      status: response.status,
      code: "MALFORMED_JSON",
      detail: "Response body could not be parsed as valid JSON.",
      requestId: headerRequestId,
      retryable: false,
    });
  }

  const statusExplicitlyAllowed = options.allowedErrorStatuses?.includes(response.status) ?? false;
  if (!response.ok && !statusExplicitlyAllowed) {
    const problem = parseProblemDetails(parsedBody);
    throw new ApiClientError({
      kind: "http",
      status: response.status,
      code: problem?.code ?? `HTTP_${response.status}`,
      detail: problem?.detail ?? sanitizeFallbackMessage(response.status),
      requestId: problem?.request_id ?? headerRequestId,
      retryable: (problem?.retryable ?? false) && method === "GET",
    });
  }

  try {
    const validated = parser(parsedBody);
    return {
      status: response.status,
      data: validated,
      requestId: headerRequestId,
    };
  } catch (validationErr) {
    const detail =
      validationErr instanceof Error ? validationErr.message : "Response failed contract validation.";
    throw new ApiClientError({
      kind: "invalid_response",
      status: response.status,
      code: "CONTRACT_VALIDATION_FAILED",
      detail,
      requestId: headerRequestId,
      retryable: false,
    });
  }
}

export const analystFlowApi = {
  async getHealthLive(signal?: AbortSignal): Promise<LivenessResponse> {
    const res = await requestJson("/api/bff/health/live", parseLivenessResponse, {
      signal,
      timeoutMs: 4000,
    });
    return res.data;
  },

  async getHealthReady(signal?: AbortSignal): Promise<HealthReadyStatus> {
    const res = await requestJson("/api/bff/health/ready", parseReadinessResponse, {
      signal,
      timeoutMs: 5000,
      allowedErrorStatuses: [503],
    });
    return {
      httpStatus: res.status === 200 ? 200 : 503,
      payload: res.data,
    };
  },

  async getMe(signal?: AbortSignal): Promise<CurrentUserResponse> {
    const res = await requestJson("/api/bff/v1/me", parseCurrentUserResponse, { signal });
    return res.data;
  },

  async listWorkspaces(options?: {
    readonly limit?: number;
    readonly signal?: AbortSignal;
  }): Promise<WorkspaceListResponse> {
    const qs = options?.limit ? `?limit=${options.limit}` : "";
    const res = await requestJson(`/api/bff/v1/workspaces${qs}`, parseWorkspaceListResponse, {
      signal: options?.signal,
    });
    return res.data;
  },

  async getWorkspace(workspaceId: string, signal?: AbortSignal): Promise<WorkspaceRecord> {
    const res = await requestJson(
      `/api/bff/v1/workspaces/${encodeURIComponent(workspaceId)}`,
      parseWorkspaceRecord,
      { signal },
    );
    return res.data;
  },

  async listProjects(options?: {
    readonly cursor?: string | null;
    readonly limit?: number;
    readonly signal?: AbortSignal;
  }): Promise<ProjectListResponse> {
    const params = new URLSearchParams();
    if (options?.limit) params.set("limit", String(options.limit));
    if (options?.cursor) params.set("cursor", options.cursor);
    const qs = params.toString();
    const path = qs ? `/api/bff/v1/projects?${qs}` : "/api/bff/v1/projects";
    const res = await requestJson(path, parseProjectListResponse, { signal: options?.signal });
    return res.data;
  },

  async createProject(payload: ProjectCreatePayload): Promise<ProjectRecord> {
    const res = await requestJson("/api/bff/v1/projects", parseProjectRecord, {
      method: "POST",
      body: payload,
      timeoutMs: 10000,
    });
    return res.data;
  },

  async getProject(projectId: string, signal?: AbortSignal): Promise<ProjectRecord> {
    const res = await requestJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}`,
      parseProjectRecord,
      { signal },
    );
    return res.data;
  },

  async updateProject(projectId: string, payload: ProjectUpdatePayload): Promise<ProjectRecord> {
    const res = await requestJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}`,
      parseProjectRecord,
      {
        method: "PATCH",
        body: payload,
        timeoutMs: 10000,
      },
    );
    return res.data;
  },
} as const;
