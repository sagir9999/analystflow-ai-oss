/**
 * Reusable typed frontend API client communicating strictly through same-origin BFF routes.
 */

import {
  parseCurrentUserResponse,
  parseLivenessResponse,
  parseProblemDetails,
  parseProjectDeleteResponse,
  parseProjectListResponse,
  parseProjectRecord,
  parseReadinessResponse,
  parseWorkspaceListResponse,
  parseWorkspaceRecord,
  type CurrentUserResponse,
  type HealthReadyStatus,
  type LivenessResponse,
  type ProjectCreatePayload,
  type ProjectDeleteResponse,
  type ProjectListResponse,
  type ProjectRecord,
  type ProjectUpdatePayload,
  type WorkspaceListResponse,
  type WorkspaceRecord,
} from "@/types/api";
import {
  parseDatasetDeleteResponse,
  parseDatasetListResponse,
  parseDatasetProfile,
  parseDatasetQualityReport,
  parseDatasetRecord,
  parseDatasetRestorationResponse,
  parseDatasetVersionListResponse,
  parseDatasetVersionPreviewResponse,
  parseDatasetVersionRecord,
  parseDatasetVersionSchemaResponse,
  parseJobAttemptsResponse,
  parseJobRecord,
  parseProfileJobAcceptedResponse,
  parseWorksheetListResponse,
  parseWorksheetSelectionResult,
  type DatasetDeleteResponse,
  type DatasetListResponse,
  type DatasetProfile,
  type DatasetQualityReport,
  type DatasetRecord,
  type DatasetRestorationRequest,
  type DatasetRestorationResponse,
  type DatasetUpdateRequest,
  type DatasetVersionListResponse,
  type DatasetVersionPreviewResponse,
  type DatasetVersionRecord,
  type DatasetVersionSchemaResponse,
  type JobAttemptsResponse,
  type JobRecord,
  type ProfileJobAcceptedResponse,
  type WorksheetListResponse,
  type WorksheetSelectionRequest,
  type WorksheetSelectionResult,
} from "@/types/dataset";
import {
  parseApprovalDecisionListResponse,
  parseApprovalDecisionRecord,
  parseApprovalInvalidationListResponse,
  parseApprovalRequestListResponse,
  parseApprovalRequestRecord,
  parseTransformationExecutionAccepted,
  parseTransformationExecutionRecord,
  parseTransformationPreview,
  parseTransformationProposal,
  parseTransformationProposalListResponse,
  parseWorkflowListResponse,
  parseWorkflowRecord,
  type ApprovalDecisionListResponse,
  type ApprovalDecisionOutcome,
  type ApprovalDecisionRecord,
  type ApprovalInvalidationListResponse,
  type ApprovalRequestListResponse,
  type ApprovalRequestRecord,
  type TransformationExecutionAccepted,
  type TransformationExecutionRecord,
  type TransformationPreview,
  type TransformationProposal,
  type TransformationProposalListResponse,
  type TransformationStep,
  type WorkflowListResponse,
  type WorkflowRecord,
  type WorkflowStage,
} from "@/types/preprocessing";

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
  readonly method?: "GET" | "POST" | "PATCH" | "DELETE";
  readonly body?: unknown;
  readonly signal?: AbortSignal;
  readonly timeoutMs?: number;
  readonly allowedErrorStatuses?: readonly number[];
  readonly idempotencyKey?: string;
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
  if (options.idempotencyKey !== undefined) {
    headers["Idempotency-Key"] = options.idempotencyKey;
  }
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
          method === "POST" || method === "PATCH" || method === "DELETE"
            ? "Request timed out after submission. Outcome is uncertain; refresh state before retrying."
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

  async deleteProject(
    projectId: string,
    options?: {
      readonly expectedRowVersion?: number;
      readonly idempotencyKey?: string;
    },
  ): Promise<ProjectDeleteResponse> {
    const qs =
      options?.expectedRowVersion !== undefined
        ? `?expected_row_version=${encodeURIComponent(String(options.expectedRowVersion))}`
        : "";
    const res = await requestJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}${qs}`,
      parseProjectDeleteResponse,
      {
        method: "DELETE",
        idempotencyKey: options?.idempotencyKey,
        timeoutMs: 15_000,
      },
    );
    return res.data;
  },

  async listProjectDatasets(
    projectId: string,
    options?: {
      readonly cursor?: string | null;
      readonly limit?: number;
      readonly signal?: AbortSignal;
    },
  ): Promise<DatasetListResponse> {
    const params = new URLSearchParams();
    if (options?.limit) params.set("limit", String(options.limit));
    if (options?.cursor) params.set("cursor", options.cursor);
    const qs = params.toString();
    const base = `/api/bff/v1/projects/${encodeURIComponent(projectId)}/datasets`;
    const res = await requestJson(qs ? `${base}?${qs}` : base, parseDatasetListResponse, {
      signal: options?.signal,
    });
    return res.data;
  },

  uploadDataset(
    projectId: string,
    file: File,
    options?: {
      readonly onProgress?: (progress: { loaded: number; total: number | null; percent: number | null }) => void;
      readonly signal?: AbortSignal;
      readonly timeoutMs?: number;
    },
  ): Promise<DatasetRecord> {
    const targetPath = `/api/bff/v1/projects/${encodeURIComponent(projectId)}/datasets`;
    return new Promise<DatasetRecord>((resolve, reject) => {
      if (options?.signal?.aborted) {
        reject(
          new ApiClientError({
            kind: "aborted",
            code: "REQUEST_ABORTED",
            detail: "Dataset upload was cancelled.",
            retryable: false,
          }),
        );
        return;
      }

      const xhr = new XMLHttpRequest();
      xhr.open("POST", targetPath, true);
      xhr.timeout = options?.timeoutMs ?? 60_000;
      xhr.setRequestHeader("Accept", "application/json");
      xhr.withCredentials = true;

      const cleanupAbort = () => {
        if (options?.signal) {
          options.signal.removeEventListener("abort", onAbort);
        }
      };
      const onAbort = () => xhr.abort();
      if (options?.signal) {
        options.signal.addEventListener("abort", onAbort, { once: true });
      }

      xhr.upload.onprogress = (evt) => {
        if (!options?.onProgress) return;
        const total = evt.lengthComputable && evt.total > 0 ? evt.total : null;
        const percent = total !== null ? Math.min(100, Math.round((evt.loaded / total) * 100)) : null;
        options.onProgress({ loaded: evt.loaded, total, percent });
      };

      xhr.onerror = () => {
        cleanupAbort();
        reject(
          new ApiClientError({
            kind: "network",
            code: "BACKEND_UNREACHABLE",
            detail: "Unable to upload dataset through the local BFF.",
            retryable: false,
          }),
        );
      };

      xhr.ontimeout = () => {
        cleanupAbort();
        reject(
          new ApiClientError({
            kind: "timeout",
            code: "REQUEST_TIMEOUT",
            detail:
              "Dataset upload timed out after submission. Outcome is uncertain; refresh project datasets before retrying.",
            retryable: false,
          }),
        );
      };

      xhr.onabort = () => {
        cleanupAbort();
        reject(
          new ApiClientError({
            kind: "aborted",
            code: "REQUEST_ABORTED",
            detail: "Dataset upload was cancelled.",
            retryable: false,
          }),
        );
      };

      xhr.onload = () => {
        cleanupAbort();
        const headerRequestId = xhr.getResponseHeader("x-request-id");
        const contentType = xhr.getResponseHeader("content-type") ?? "";
        if (!contentType.toLowerCase().includes("application/json")) {
          reject(
            new ApiClientError({
              kind: xhr.status >= 200 && xhr.status < 300 ? "invalid_response" : "http",
              status: xhr.status,
              code: xhr.status >= 200 && xhr.status < 300 ? "INVALID_RESPONSE_TYPE" : `HTTP_${xhr.status}`,
              detail: sanitizeFallbackMessage(xhr.status),
              requestId: headerRequestId,
              retryable: false,
            }),
          );
          return;
        }

        let parsedBody: unknown;
        try {
          parsedBody = JSON.parse(xhr.responseText);
        } catch {
          reject(
            new ApiClientError({
              kind: "invalid_response",
              status: xhr.status,
              code: "MALFORMED_JSON",
              detail: "Upload response body could not be parsed as valid JSON.",
              requestId: headerRequestId,
              retryable: false,
            }),
          );
          return;
        }

        if (xhr.status < 200 || xhr.status >= 300) {
          const problem = parseProblemDetails(parsedBody);
          reject(
            new ApiClientError({
              kind: "http",
              status: xhr.status,
              code: problem?.code ?? `HTTP_${xhr.status}`,
              detail: problem?.detail ?? sanitizeFallbackMessage(xhr.status),
              requestId: problem?.request_id ?? headerRequestId,
              retryable: false,
            }),
          );
          return;
        }

        try {
          resolve(parseDatasetRecord(parsedBody));
        } catch (validationErr) {
          reject(
            new ApiClientError({
              kind: "invalid_response",
              status: xhr.status,
              code: "CONTRACT_VALIDATION_FAILED",
              detail:
                validationErr instanceof Error
                  ? validationErr.message
                  : "Upload response failed contract validation.",
              requestId: headerRequestId,
              retryable: false,
            }),
          );
        }
      };

      const form = new FormData();
      form.append("file", file, file.name);
      xhr.send(form);
    });
  },

  async getDataset(datasetId: string, signal?: AbortSignal): Promise<DatasetRecord> {
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}`,
      parseDatasetRecord,
      { signal },
    );
    return res.data;
  },

  async updateDataset(
    datasetId: string,
    payload: DatasetUpdateRequest,
  ): Promise<DatasetRecord> {
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}`,
      parseDatasetRecord,
      {
        method: "PATCH",
        body: payload,
        timeoutMs: 10_000,
      },
    );
    return res.data;
  },

  async deleteDataset(
    datasetId: string,
    options?: {
      readonly expectedRowVersion?: number;
      readonly idempotencyKey?: string;
    },
  ): Promise<DatasetDeleteResponse> {
    const qs =
      options?.expectedRowVersion !== undefined
        ? `?expected_row_version=${encodeURIComponent(String(options.expectedRowVersion))}`
        : "";
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}${qs}`,
      parseDatasetDeleteResponse,
      {
        method: "DELETE",
        idempotencyKey: options?.idempotencyKey,
        timeoutMs: 15_000,
      },
    );
    return res.data;
  },

  async restoreDatasetVersion(
    datasetId: string,
    payload: DatasetRestorationRequest,
    idempotencyKey: string,
  ): Promise<DatasetRestorationResponse> {
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}/restorations`,
      parseDatasetRestorationResponse,
      {
        method: "POST",
        body: payload,
        idempotencyKey,
        timeoutMs: 30_000,
      },
    );
    return res.data;
  },

  async listDatasetWorksheets(
    datasetId: string,
    signal?: AbortSignal,
  ): Promise<WorksheetListResponse> {
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}/worksheets`,
      parseWorksheetListResponse,
      { signal, timeoutMs: 20_000 },
    );
    return res.data;
  },

  async selectDatasetWorksheet(
    datasetId: string,
    payload: WorksheetSelectionRequest,
  ): Promise<WorksheetSelectionResult> {
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}/worksheet-selections`,
      parseWorksheetSelectionResult,
      {
        method: "POST",
        body: payload,
        timeoutMs: 60_000,
      },
    );
    return res.data;
  },

  async listDatasetVersions(
    datasetId: string,
    signal?: AbortSignal,
  ): Promise<DatasetVersionListResponse> {
    const res = await requestJson(
      `/api/bff/v1/datasets/${encodeURIComponent(datasetId)}/versions`,
      parseDatasetVersionListResponse,
      { signal },
    );
    return res.data;
  },

  async getDatasetVersion(versionId: string, signal?: AbortSignal): Promise<DatasetVersionRecord> {
    const res = await requestJson(
      `/api/bff/v1/dataset-versions/${encodeURIComponent(versionId)}`,
      parseDatasetVersionRecord,
      { signal },
    );
    return res.data;
  },

  async getDatasetVersionPreview(
    versionId: string,
    options: { cursor?: string | null; limit?: number; signal?: AbortSignal } = {},
  ): Promise<DatasetVersionPreviewResponse> {
    const params = new URLSearchParams();
    if (options.limit !== undefined) {
      params.set("limit", String(options.limit));
    }
    if (options.cursor) {
      params.set("cursor", options.cursor);
    }
    const qs = params.toString();
    const res = await requestJson(
      `/api/bff/v1/dataset-versions/${encodeURIComponent(versionId)}/preview${qs ? `?${qs}` : ""}`,
      parseDatasetVersionPreviewResponse,
      { signal: options.signal, timeoutMs: 15_000 },
    );
    return res.data;
  },

  async getDatasetVersionSchema(
    versionId: string,
    signal?: AbortSignal,
  ): Promise<DatasetVersionSchemaResponse> {
    const res = await requestJson(
      `/api/bff/v1/dataset-versions/${encodeURIComponent(versionId)}/schema`,
      parseDatasetVersionSchemaResponse,
      { signal },
    );
    return res.data;
  },

  async enqueueProfileJob(versionId: string): Promise<ProfileJobAcceptedResponse> {
    const res = await requestJson(
      `/api/bff/v1/dataset-versions/${encodeURIComponent(versionId)}/profile-jobs`,
      parseProfileJobAcceptedResponse,
      {
        method: "POST",
        body: {},
        timeoutMs: 15_000,
      },
    );
    return res.data;
  },

  async getDatasetVersionProfile(
    versionId: string,
    signal?: AbortSignal,
  ): Promise<DatasetProfile> {
    const res = await requestJson(
      `/api/bff/v1/dataset-versions/${encodeURIComponent(versionId)}/profile`,
      parseDatasetProfile,
      { signal, timeoutMs: 15_000 },
    );
    return res.data;
  },

  async getDatasetVersionQuality(
    versionId: string,
    signal?: AbortSignal,
  ): Promise<DatasetQualityReport> {
    const res = await requestJson(
      `/api/bff/v1/dataset-versions/${encodeURIComponent(versionId)}/quality`,
      parseDatasetQualityReport,
      { signal },
    );
    return res.data;
  },

  async getJob(jobId: string, signal?: AbortSignal): Promise<JobRecord> {
    const res = await requestJson(
      `/api/bff/v1/jobs/${encodeURIComponent(jobId)}`,
      parseJobRecord,
      { signal },
    );
    return res.data;
  },

  async listJobAttempts(jobId: string, signal?: AbortSignal): Promise<JobAttemptsResponse> {
    const res = await requestJson(
      `/api/bff/v1/jobs/${encodeURIComponent(jobId)}/attempts`,
      parseJobAttemptsResponse,
      { signal },
    );
    return res.data;
  },

  // --- Phase 4.9 Workflows, Preprocessing, Gate G2 Approvals & Execution ---
  async listProjectWorkflows(
    projectId: string,
    options?: { readonly cursor?: string | null; readonly limit?: number; readonly signal?: AbortSignal },
  ): Promise<WorkflowListResponse> {
    const params = new URLSearchParams();
    if (options?.limit) params.set("limit", String(options.limit));
    if (options?.cursor) params.set("cursor", options.cursor);
    const qs = params.toString();
    const base = `/api/bff/v1/projects/${encodeURIComponent(projectId)}/workflows`;
    const res = await requestJson(qs ? `${base}?${qs}` : base, parseWorkflowListResponse, {
      signal: options?.signal,
    });
    return res.data;
  },

  async createWorkflow(
    projectId: string,
    payload: { readonly stage?: WorkflowStage },
    idempotencyKey: string,
  ): Promise<WorkflowRecord> {
    const res = await requestJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}/workflows`,
      parseWorkflowRecord,
      {
        method: "POST",
        body: payload,
        idempotencyKey,
        timeoutMs: 15_000,
      },
    );
    return res.data;
  },

  async getWorkflow(workflowId: string, signal?: AbortSignal): Promise<WorkflowRecord> {
    const res = await requestJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}`,
      parseWorkflowRecord,
      { signal },
    );
    return res.data;
  },

  async listWorkflowTransformations(
    workflowId: string,
    signal?: AbortSignal,
  ): Promise<TransformationProposalListResponse> {
    const res = await requestJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/transformations`,
      parseTransformationProposalListResponse,
      { signal },
    );
    return res.data;
  },

  async createTransformationProposal(
    workflowId: string,
    payload: {
      readonly dataset_version_id: string;
      readonly steps: readonly TransformationStep[];
      readonly supersedes_proposal_id?: string | null;
      readonly rationale?: string | null;
    },
  ): Promise<TransformationProposal> {
    const res = await requestJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/transformations`,
      parseTransformationProposal,
      {
        method: "POST",
        body: payload,
        timeoutMs: 60_000,
      },
    );
    return res.data;
  },

  async getTransformationProposal(
    proposalId: string,
    signal?: AbortSignal,
  ): Promise<TransformationProposal> {
    const res = await requestJson(
      `/api/bff/v1/transformations/${encodeURIComponent(proposalId)}`,
      parseTransformationProposal,
      { signal },
    );
    return res.data;
  },

  async getTransformationPreview(
    proposalId: string,
    signal?: AbortSignal,
  ): Promise<TransformationPreview> {
    const res = await requestJson(
      `/api/bff/v1/transformations/${encodeURIComponent(proposalId)}/preview`,
      parseTransformationPreview,
      { signal, timeoutMs: 15_000 },
    );
    return res.data;
  },

  async createG2ReviewRequest(
    proposalId: string,
    payload: { readonly rationale?: string | null },
    idempotencyKey: string,
  ): Promise<ApprovalRequestRecord> {
    const res = await requestJson(
      `/api/bff/v1/transformations/${encodeURIComponent(proposalId)}/review-requests`,
      parseApprovalRequestRecord,
      {
        method: "POST",
        body: payload,
        idempotencyKey,
        timeoutMs: 15_000,
      },
    );
    return res.data;
  },

  async enqueueTransformationExecution(
    proposalId: string,
    payload: {
      readonly expected_canonical_hash: string;
      readonly expected_proposal_version: number;
    },
    idempotencyKey: string,
  ): Promise<TransformationExecutionAccepted> {
    const res = await requestJson(
      `/api/bff/v1/transformations/${encodeURIComponent(proposalId)}/executions`,
      parseTransformationExecutionAccepted,
      {
        method: "POST",
        body: payload,
        idempotencyKey,
        timeoutMs: 60_000,
      },
    );
    return res.data;
  },

  async getTransformationResult(
    proposalId: string,
    signal?: AbortSignal,
  ): Promise<TransformationExecutionRecord> {
    const res = await requestJson(
      `/api/bff/v1/transformations/${encodeURIComponent(proposalId)}/result`,
      parseTransformationExecutionRecord,
      { signal },
    );
    return res.data;
  },

  async listApprovalRequests(signal?: AbortSignal): Promise<ApprovalRequestListResponse> {
    const res = await requestJson(
      "/api/bff/v1/approval-requests",
      parseApprovalRequestListResponse,
      { signal },
    );
    return res.data;
  },

  async getApprovalRequest(
    requestId: string,
    signal?: AbortSignal,
  ): Promise<ApprovalRequestRecord> {
    const res = await requestJson(
      `/api/bff/v1/approval-requests/${encodeURIComponent(requestId)}`,
      parseApprovalRequestRecord,
      { signal },
    );
    return res.data;
  },

  async listApprovalDecisions(
    requestId: string,
    signal?: AbortSignal,
  ): Promise<ApprovalDecisionListResponse> {
    const res = await requestJson(
      `/api/bff/v1/approval-requests/${encodeURIComponent(requestId)}/decisions`,
      parseApprovalDecisionListResponse,
      { signal },
    );
    return res.data;
  },

  async submitApprovalDecision(
    requestId: string,
    payload: {
      readonly decision: ApprovalDecisionOutcome;
      readonly proposal_version: number;
      readonly canonical_hash: string;
      readonly expected_row_version: number;
      readonly comments?: string | null;
    },
    idempotencyKey: string,
  ): Promise<ApprovalDecisionRecord> {
    const res = await requestJson(
      `/api/bff/v1/approval-requests/${encodeURIComponent(requestId)}/decisions`,
      parseApprovalDecisionRecord,
      {
        method: "POST",
        body: payload,
        idempotencyKey,
        timeoutMs: 15_000,
      },
    );
    return res.data;
  },

  async listApprovalInvalidations(
    requestId: string,
    signal?: AbortSignal,
  ): Promise<ApprovalInvalidationListResponse> {
    const res = await requestJson(
      `/api/bff/v1/approval-requests/${encodeURIComponent(requestId)}/invalidations`,
      parseApprovalInvalidationListResponse,
      { signal },
    );
    return res.data;
  },
} as const;
