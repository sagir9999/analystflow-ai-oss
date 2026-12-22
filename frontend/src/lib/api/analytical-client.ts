/**
 * Typed frontend API client and runtime response validators for Phase 4.11 analytical
 * plans, tool discovery, Gate G1 review requests, durable executions, results, and validations.
 */

import { ApiClientError } from "@/lib/api/client";
import type {
  AnalyticalPlanCreateRequest,
  AnalyticalPlanDetailRead,
  AnalyticalPlanListResponse,
  AnalyticalPlanRevisionRequest,
  AnalyticalResultListResponse,
  AnalyticalResultMethodologyRead,
  AnalyticalResultRead,
  AnalyticalToolListResponse,
  AnalyticalToolRead,
  AnalyticalToolSchemaRead,
  PlanStepListResponse,
  PlanVersionListResponse,
  PlanVersionRead,
  ToolExecutionListResponse,
  ToolExecutionRead,
  ValidationCheckListResponse,
  ValidationReportListResponse,
  ValidationReportRead,
} from "@/types/analytical";
import type { ProblemDetails } from "@/types/api";
import type { ApprovalRequestRecord } from "@/types/preprocessing";

const REQUEST_TIMEOUT_MS = 15_000;
const MUTATION_TIMEOUT_MS = 30_000;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asTyped<T>(value: unknown, check: (v: Record<string, unknown>) => boolean, label: string): T {
  if (!isRecord(value) || !check(value)) {
    throw new ApiClientError({
      kind: "invalid_response",
      status: undefined,
      code: "INVALID_RESPONSE",
      detail: `Unexpected backend response format for ${label}.`,
      retryable: false,
    });
  }
  return value as T;
}

function parseProblem(raw: unknown, status: number): ProblemDetails {
  if (isRecord(raw) && typeof raw.code === "string" && typeof raw.detail === "string") {
    return {
      code: raw.code,
      detail: raw.detail,
      request_id: typeof raw.request_id === "string" ? raw.request_id : null,
      retryable: typeof raw.retryable === "boolean" ? raw.retryable : status >= 500,
    };
  }
  return {
    code: status >= 500 ? "SERVER_ERROR" : "REQUEST_FAILED",
    detail: `Request failed with HTTP ${status}.`,
    request_id: null,
    retryable: status >= 500,
  };
}

async function fetchJson<T>(
  url: string,
  parser: (raw: unknown) => T,
  options?: {
    readonly method?: "GET" | "POST";
    readonly body?: unknown;
    readonly idempotencyKey?: string;
    readonly signal?: AbortSignal;
    readonly timeoutMs?: number;
  },
): Promise<T> {
  const method = options?.method ?? "GET";
  const timeoutMs = options?.timeoutMs ?? (method === "POST" ? MUTATION_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  const signal = options?.signal ? AbortSignal.any([options.signal, timeoutSignal]) : timeoutSignal;

  const headers: Record<string, string> = { Accept: "application/json" };
  let body: string | undefined;
  if (method === "POST") {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options?.body ?? {});
  }
  if (options?.idempotencyKey) {
    headers["Idempotency-Key"] = options.idempotencyKey;
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body,
      cache: "no-store",
      credentials: "same-origin",
      signal,
    });
  } catch (err) {
    if (options?.signal?.aborted) {
      throw new ApiClientError({
        kind: "aborted",
        status: undefined,
        code: "REQUEST_ABORTED",
        detail: "Request was cancelled.",
        retryable: false,
      });
    }
    const isTimeout = err instanceof DOMException && err.name === "TimeoutError";
    throw new ApiClientError({
      kind: isTimeout ? "timeout" : "network",
      status: undefined,
      code: isTimeout ? "TIMEOUT" : "NETWORK_ERROR",
      detail: isTimeout
        ? method === "POST"
          ? "Request timed out after submission. Refresh state before retrying to avoid duplicates."
          : "Request timed out awaiting backend response."
        : "Unable to reach the AnalystFlow AI BFF service.",
      retryable: method === "GET",
    });
  }

  let raw: unknown;
  try {
    raw = await response.json();
  } catch {
    throw new ApiClientError({
      kind: "invalid_response",
      status: response.status,
      code: "INVALID_RESPONSE",
      detail: "Service returned an invalid non-JSON response.",
      retryable: response.status >= 500,
    });
  }

  if (!response.ok) {
    const problem = parseProblem(raw, response.status);
    throw new ApiClientError({
      kind: "http",
      status: response.status,
      code: problem.code,
      detail: problem.detail,
      requestId: problem.request_id,
      retryable: problem.retryable,
    });
  }
  return parser(raw);
}

const parseToolList = (v: unknown) =>
  asTyped<AnalyticalToolListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      typeof o.core_mvp_manual_count === "number" &&
      typeof o.conditional_v1_disabled_count === "number" &&
      typeof o.ai_enabled_count === "number",
    "analytical tool list",
  );

const parseTool = (v: unknown) =>
  asTyped<AnalyticalToolRead>(
    v,
    (o) => typeof o.tool_id === "string" && typeof o.available_for_manual_plans === "boolean",
    "analytical tool",
  );

const parseToolSchema = (v: unknown) =>
  asTyped<AnalyticalToolSchemaRead>(
    v,
    (o) => typeof o.tool_id === "string" && typeof o.available_for_manual_plans === "boolean",
    "analytical tool schema",
  );

const parsePlanList = (v: unknown) =>
  asTyped<AnalyticalPlanListResponse>(
    v,
    (o) => Array.isArray(o.items) && typeof o.limit === "number",
    "analytical plan list",
  );

const parsePlanDetail = (v: unknown) =>
  asTyped<AnalyticalPlanDetailRead>(
    v,
    (o) => isRecord(o.plan) && typeof o.plan.id === "string" && Array.isArray(o.steps),
    "analytical plan detail",
  );

const parsePlanVersion = (v: unknown) =>
  asTyped<PlanVersionRead>(
    v,
    (o) => typeof o.id === "string" && typeof o.canonical_hash === "string",
    "plan version",
  );

const parsePlanVersionList = (v: unknown) =>
  asTyped<PlanVersionListResponse>(v, (o) => Array.isArray(o.items), "plan versions");

const parsePlanStepList = (v: unknown) =>
  asTyped<PlanStepListResponse>(v, (o) => Array.isArray(o.items), "plan steps");

const parseApprovalRequest = (v: unknown) =>
  asTyped<ApprovalRequestRecord>(
    v,
    (o) => typeof o.id === "string" && typeof o.gate === "string" && typeof o.canonical_hash === "string",
    "approval request",
  );

const parseExecutionList = (v: unknown) =>
  asTyped<ToolExecutionListResponse>(v, (o) => Array.isArray(o.items), "tool executions");

const parseExecution = (v: unknown) =>
  asTyped<ToolExecutionRead>(
    v,
    (o) => typeof o.id === "string" && typeof o.status === "string",
    "tool execution",
  );

const parseResultList = (v: unknown) =>
  asTyped<AnalyticalResultListResponse>(v, (o) => Array.isArray(o.items), "analytical results");

const parseResult = (v: unknown) =>
  asTyped<AnalyticalResultRead>(
    v,
    (o) =>
      typeof o.id === "string" &&
      (o.governance_status === "pending_gate" || o.governance_status === "blocked") &&
      typeof o.result_sha256 === "string",
    "analytical result",
  );

const parseMethodology = (v: unknown) =>
  asTyped<AnalyticalResultMethodologyRead>(
    v,
    (o) =>
      typeof o.result_id === "string" &&
      (o.governance_status === "pending_gate" || o.governance_status === "blocked"),
    "analytical result methodology",
  );

const parseValidationReportList = (v: unknown) =>
  asTyped<ValidationReportListResponse>(v, (o) => Array.isArray(o.items), "validation reports");

const parseValidationReport = (v: unknown) =>
  asTyped<ValidationReportRead>(
    v,
    (o) => typeof o.id === "string" && typeof o.has_critical_failure === "boolean",
    "validation report",
  );

const parseValidationCheckList = (v: unknown) =>
  asTyped<ValidationCheckListResponse>(v, (o) => Array.isArray(o.items), "validation checks");

export const analyticalApi = {
  listTools: (signal?: AbortSignal) =>
    fetchJson("/api/bff/v1/analytical-tools", parseToolList, { signal }),

  getTool: (toolId: string, signal?: AbortSignal) =>
    fetchJson(`/api/bff/v1/analytical-tools/${encodeURIComponent(toolId)}`, parseTool, { signal }),

  getToolSchema: (toolId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/analytical-tools/${encodeURIComponent(toolId)}/schema`,
      parseToolSchema,
      { signal },
    ),

  listProjectPlans: (projectId: string, limit = 50, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}/analytical-plans?limit=${limit}`,
      parsePlanList,
      { signal },
    ),

  createPlan: (projectId: string, payload: AnalyticalPlanCreateRequest) =>
    fetchJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}/analytical-plans`,
      parsePlanDetail,
      { method: "POST", body: payload },
    ),

  getPlan: (planId: string, signal?: AbortSignal) =>
    fetchJson(`/api/bff/v1/analytical-plans/${encodeURIComponent(planId)}`, parsePlanDetail, {
      signal,
    }),

  listPlanVersions: (planId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/analytical-plans/${encodeURIComponent(planId)}/versions`,
      parsePlanVersionList,
      { signal },
    ),

  createPlanRevision: (
    planId: string,
    payload: AnalyticalPlanRevisionRequest,
    idempotencyKey: string,
  ) =>
    fetchJson(
      `/api/bff/v1/analytical-plans/${encodeURIComponent(planId)}/revisions`,
      parsePlanVersion,
      { method: "POST", body: payload, idempotencyKey },
    ),

  getPlanVersion: (planVersionId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/plan-versions/${encodeURIComponent(planVersionId)}`,
      parsePlanVersion,
      { signal },
    ),

  listPlanVersionSteps: (planVersionId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/plan-versions/${encodeURIComponent(planVersionId)}/steps`,
      parsePlanStepList,
      { signal },
    ),

  createG1ReviewRequest: (
    planVersionId: string,
    rationale: string | null,
    idempotencyKey: string,
  ) =>
    fetchJson(
      `/api/bff/v1/plan-versions/${encodeURIComponent(planVersionId)}/review-requests`,
      parseApprovalRequest,
      { method: "POST", body: { rationale }, idempotencyKey },
    ),

  listWorkflowExecutions: (workflowId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/executions`,
      parseExecutionList,
      { signal },
    ),

  getToolExecution: (executionId: string, signal?: AbortSignal) =>
    fetchJson(`/api/bff/v1/tool-executions/${encodeURIComponent(executionId)}`, parseExecution, {
      signal,
    }),

  listWorkflowResults: (workflowId: string, signal?: AbortSignal) =>
    fetchJson(`/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/results`, parseResultList, {
      signal,
    }),

  getResult: (resultId: string, signal?: AbortSignal) =>
    fetchJson(`/api/bff/v1/analytical-results/${encodeURIComponent(resultId)}`, parseResult, {
      signal,
    }),

  getResultMethodology: (resultId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/analytical-results/${encodeURIComponent(resultId)}/methodology`,
      parseMethodology,
      { signal },
    ),

  listWorkflowValidationReports: (workflowId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/validation-reports`,
      parseValidationReportList,
      { signal },
    ),

  getValidationReport: (reportId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/validation-reports/${encodeURIComponent(reportId)}`,
      parseValidationReport,
      { signal },
    ),

  listValidationChecks: (reportId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/validation-reports/${encodeURIComponent(reportId)}/checks`,
      parseValidationCheckList,
      { signal },
    ),

  resultDownloadUrl: (resultId: string) =>
    `/api/bff/v1/analytical-results/${encodeURIComponent(resultId)}/download`,
} as const;
