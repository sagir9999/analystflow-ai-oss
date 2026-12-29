/**
 * Typed frontend API client and strict runtime response validators for Phase 5.2, 5.3, and 5.4
 * AI conversations, usage/budgets, LangGraph workflow orchestration, job cancellation, and
 * governed AI-assisted analytical planning.
 *
 * Security invariants:
 * - Same-origin BFF routes only (`/api/bff/v1/*`) with `cache: "no-store"`.
 * - Bounded timeouts; automatic retries disabled for state-changing POST requests.
 * - Strict runtime validation before trusting any response payload.
 * - Caller-supplied `Idempotency-Key` forwarded untouched for unchanged retries.
 */

import { ApiClientError } from "@/lib/api/client";
import type {
  BudgetListResponse,
  BudgetResponse,
  ConversationCreateRequest,
  ConversationListResponse,
  ConversationResponse,
  JobCancelRequest,
  JobCancelResponse,
  MessageCreateRequest,
  MessageListResponse,
  MessageSubmissionResponse,
  UsageBreakdownItem,
  UsageSummaryResponse,
  WorkflowCancelRequest,
  WorkflowControlResponse,
  WorkflowEventListResponse,
  WorkflowEventResponse,
  WorkflowJobItemResponse,
  WorkflowJobListResponse,
  WorkflowPauseRequest,
  WorkflowProgressResponse,
  WorkflowResumeRequest,
  WorkflowRetryRequest,
  WorkflowStartRequest,
  WorkflowStepListResponse,
  WorkflowStepResponse,
} from "@/types/ai";
import type {
  AnalyticalPlanClarificationResponse,
  AnalyticalPlanCreateRequest,
  AnalyticalPlanCreateResponse,
  AnalyticalPlanDetailRead,
  AnalyticalPlanRevisionRequest,
  AnalyticalPlanRevisionResponse,
  ObjectiveVersionRead,
  PlanVersionRead,
} from "@/types/analytical";
import type { ProblemDetails } from "@/types/api";

const REQUEST_TIMEOUT_MS = 15_000;
const MUTATION_TIMEOUT_MS = 30_000;

const CONVERSATION_STATUSES = new Set(["active", "closed"]);
const MESSAGE_ROLES = new Set(["user", "assistant", "system"]);
const MESSAGE_TRUST_LEVELS = new Set(["untrusted", "system_notice"]);
const BUDGET_SCOPE_TYPES = new Set(["workspace_monthly", "project"]);
const BUDGET_STATUSES = new Set(["active", "exhausted", "suspended"]);
const USAGE_SCOPE_TYPES = new Set(["workspace", "project", "workflow"]);
const WORKFLOW_STATUSES = new Set([
  "draft",
  "queued",
  "running",
  "awaiting_approval",
  "awaiting_clarification",
  "revision_required",
  "rejected",
  "validation_failed",
  "paused",
  "failed",
  "cancelling",
  "cancelled",
  "completed",
  "published",
]);
const WORKFLOW_STAGES = new Set([
  "ingestion_profiling",
  "planning_g1",
  "preparation_g2",
  "execution_g3",
  "reporting_g4",
  "publication_passport",
]);
const WORKFLOW_STEP_STATUSES = new Set([
  "pending",
  "queued",
  "running",
  "interrupted",
  "succeeded",
  "failed",
  "skipped",
  "cancelled",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isStringOrNull(value: unknown): value is string | null {
  return value === null || value === undefined || typeof value === "string";
}

function invalidResponseError(label: string): ApiClientError {
  return new ApiClientError({
    kind: "invalid_response",
    status: undefined,
    code: "INVALID_RESPONSE",
    detail: `Unexpected backend response format for ${label}.`,
    retryable: false,
  });
}

function asTyped<T>(
  value: unknown,
  check: (obj: Record<string, unknown>) => boolean,
  label: string,
): T {
  if (!isRecord(value) || !check(value)) {
    throw invalidResponseError(label);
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
  const timeoutMs =
    options?.timeoutMs ?? (method === "POST" ? MUTATION_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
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

function isConversation(o: Record<string, unknown>): boolean {
  return (
    typeof o.id === "string" &&
    typeof o.workspace_id === "string" &&
    typeof o.project_id === "string" &&
    typeof o.title === "string" &&
    typeof o.status === "string" &&
    CONVERSATION_STATUSES.has(o.status) &&
    typeof o.row_version === "number" &&
    typeof o.created_at === "string" &&
    typeof o.updated_at === "string"
  );
}

function isMessage(o: Record<string, unknown>): boolean {
  return (
    typeof o.id === "string" &&
    typeof o.conversation_id === "string" &&
    typeof o.role === "string" &&
    MESSAGE_ROLES.has(o.role) &&
    typeof o.sequence_number === "number" &&
    typeof o.content === "string" &&
    typeof o.trust_level === "string" &&
    MESSAGE_TRUST_LEVELS.has(o.trust_level) &&
    typeof o.contains_pii_flag === "boolean" &&
    typeof o.created_at === "string"
  );
}

function isUsageBreakdownItem(value: unknown): value is UsageBreakdownItem {
  return (
    isRecord(value) &&
    typeof value.key === "string" &&
    typeof value.calls === "number" &&
    typeof value.input_tokens === "number" &&
    typeof value.output_tokens === "number" &&
    typeof value.actual_usd === "string" &&
    typeof value.overrun_usd === "string"
  );
}

function isObjectiveVersion(value: unknown): value is ObjectiveVersionRead {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    typeof value.version_number === "number" &&
    typeof value.objective_text === "string" &&
    (value.status === "confirmed" || value.status === "needs_clarification") &&
    Array.isArray(value.missing_information) &&
    typeof value.canonical_hash === "string"
  );
}

const parseConversation = (v: unknown) =>
  asTyped<ConversationResponse>(v, isConversation, "conversation");

const parseConversationList = (v: unknown) =>
  asTyped<ConversationListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      o.items.every((item) => isRecord(item) && isConversation(item)) &&
      isStringOrNull(o.cursor) &&
      typeof o.limit === "number" &&
      typeof o.has_more === "boolean",
    "conversation list",
  );

const parseMessageList = (v: unknown) =>
  asTyped<MessageListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      o.items.every((item) => isRecord(item) && isMessage(item)) &&
      isStringOrNull(o.cursor) &&
      typeof o.limit === "number" &&
      typeof o.has_more === "boolean",
    "message list",
  );

const parseMessageSubmission = (v: unknown) =>
  asTyped<MessageSubmissionResponse>(
    v,
    (o) =>
      isRecord(o.conversation) &&
      isConversation(o.conversation) &&
      isRecord(o.user_message) &&
      isMessage(o.user_message) &&
      (o.assistant_message === null ||
        (isRecord(o.assistant_message) && isMessage(o.assistant_message))) &&
      isRecord(o.usage) &&
      typeof o.usage.usage_record_id === "string" &&
      typeof o.usage.actual_usd === "string" &&
      typeof o.usage.is_mock === "boolean" &&
      typeof o.usage.slot_released === "boolean",
    "message submission",
  );

const parseBudgetList = (v: unknown) =>
  asTyped<BudgetListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      o.items.every(
        (item): item is BudgetResponse =>
          isRecord(item) &&
          typeof item.id === "string" &&
          typeof item.scope_type === "string" &&
          BUDGET_SCOPE_TYPES.has(item.scope_type) &&
          typeof item.status === "string" &&
          BUDGET_STATUSES.has(item.status) &&
          typeof item.limit_usd === "string" &&
          typeof item.spent_usd === "string" &&
          typeof item.reserved_usd === "string" &&
          typeof item.remaining_usd === "string" &&
          typeof item.period_key === "string",
      ) &&
      isStringOrNull(o.cursor) &&
      typeof o.limit === "number" &&
      typeof o.has_more === "boolean",
    "budget list",
  );

const parseUsageSummary = (v: unknown) =>
  asTyped<UsageSummaryResponse>(
    v,
    (o) =>
      typeof o.scope_type === "string" &&
      USAGE_SCOPE_TYPES.has(o.scope_type) &&
      typeof o.scope_id === "string" &&
      typeof o.total_calls === "number" &&
      typeof o.allowed_calls === "number" &&
      typeof o.denied_calls === "number" &&
      typeof o.unreleased_slots === "number" &&
      typeof o.reserved_usd === "string" &&
      typeof o.spent_usd === "string" &&
      typeof o.overrun_usd === "string" &&
      typeof o.total_input_tokens === "number" &&
      typeof o.total_output_tokens === "number" &&
      Array.isArray(o.by_outcome) &&
      o.by_outcome.every(isUsageBreakdownItem) &&
      Array.isArray(o.by_purpose) &&
      o.by_purpose.every(isUsageBreakdownItem) &&
      Array.isArray(o.by_model) &&
      o.by_model.every(isUsageBreakdownItem),
    "usage summary",
  );

const parseWorkflowControl = (v: unknown) =>
  asTyped<WorkflowControlResponse>(
    v,
    (o) =>
      typeof o.id === "string" &&
      typeof o.workspace_id === "string" &&
      typeof o.project_id === "string" &&
      typeof o.status === "string" &&
      WORKFLOW_STATUSES.has(o.status) &&
      typeof o.stage === "string" &&
      WORKFLOW_STAGES.has(o.stage) &&
      typeof o.row_version === "number" &&
      typeof o.retry_count === "number" &&
      typeof o.max_retries === "number",
    "workflow control response",
  );

const parseWorkflowStepList = (v: unknown) =>
  asTyped<WorkflowStepListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      o.items.every(
        (item): item is WorkflowStepResponse =>
          isRecord(item) &&
          typeof item.id === "string" &&
          typeof item.step_key === "string" &&
          typeof item.node_name === "string" &&
          typeof item.sequence_number === "number" &&
          typeof item.status === "string" &&
          WORKFLOW_STEP_STATUSES.has(item.status),
      ) &&
      isStringOrNull(o.cursor) &&
      typeof o.limit === "number" &&
      typeof o.has_more === "boolean",
    "workflow steps",
  );

const parseWorkflowEventList = (v: unknown) =>
  asTyped<WorkflowEventListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      o.items.every(
        (item): item is WorkflowEventResponse =>
          isRecord(item) &&
          typeof item.id === "string" &&
          typeof item.event_type === "string" &&
          typeof item.summary === "string" &&
          typeof item.created_at === "string" &&
          isRecord(item.details),
      ) &&
      isStringOrNull(o.cursor) &&
      typeof o.limit === "number" &&
      typeof o.has_more === "boolean",
    "workflow events",
  );

const parseWorkflowProgress = (v: unknown) =>
  asTyped<WorkflowProgressResponse>(
    v,
    (o) =>
      typeof o.workflow_id === "string" &&
      typeof o.status === "string" &&
      WORKFLOW_STATUSES.has(o.status) &&
      typeof o.stage === "string" &&
      WORKFLOW_STAGES.has(o.stage) &&
      typeof o.total_steps === "number" &&
      typeof o.pending_steps === "number" &&
      typeof o.interrupted_steps === "number" &&
      typeof o.running_steps === "number" &&
      typeof o.succeeded_steps === "number" &&
      typeof o.failed_steps === "number" &&
      typeof o.cancelled_steps === "number" &&
      typeof o.queued_jobs === "number" &&
      typeof o.running_jobs === "number" &&
      typeof o.succeeded_jobs === "number" &&
      typeof o.failed_jobs === "number" &&
      typeof o.cancelled_jobs === "number" &&
      typeof o.retry_count === "number" &&
      typeof o.max_retries === "number",
    "workflow progress",
  );

const parseWorkflowJobList = (v: unknown) =>
  asTyped<WorkflowJobListResponse>(
    v,
    (o) =>
      Array.isArray(o.items) &&
      o.items.every(
        (item): item is WorkflowJobItemResponse =>
          isRecord(item) &&
          typeof item.id === "string" &&
          typeof item.job_type === "string" &&
          typeof item.status === "string" &&
          typeof item.fencing_token === "number" &&
          typeof item.attempt_count === "number" &&
          typeof item.max_attempts === "number" &&
          typeof item.row_version === "number",
      ) &&
      isStringOrNull(o.cursor) &&
      typeof o.limit === "number" &&
      typeof o.has_more === "boolean",
    "workflow jobs",
  );

const parseJobCancel = (v: unknown) =>
  asTyped<JobCancelResponse>(
    v,
    (o) =>
      typeof o.job_id === "string" &&
      typeof o.status === "string" &&
      typeof o.fencing_token === "number" &&
      typeof o.row_version === "number" &&
      typeof o.termination_confirmed === "boolean" &&
      typeof o.detail === "string",
    "job cancellation",
  );

function isClarificationResponse(
  value: Record<string, unknown>,
): value is Record<string, unknown> & AnalyticalPlanClarificationResponse {
  return (
    value.outcome === "clarification_required" &&
    typeof value.workflow_id === "string" &&
    typeof value.workflow_status === "string" &&
    typeof value.dataset_version_id === "string" &&
    isObjectiveVersion(value.objective_version) &&
    Array.isArray(value.missing_information) &&
    typeof value.summary === "string" &&
    typeof value.ai_usage_record_id === "string"
  );
}

const parseAiPlanCreateResponse = (v: unknown): AnalyticalPlanCreateResponse => {
  if (!isRecord(v)) throw invalidResponseError("AI analytical plan response");
  if (isClarificationResponse(v)) return v;
  if (isRecord(v.plan) && typeof v.plan.id === "string" && Array.isArray(v.steps)) {
    return v as unknown as AnalyticalPlanDetailRead;
  }
  throw invalidResponseError("AI analytical plan response");
};

const parseAiPlanRevisionResponse = (v: unknown): AnalyticalPlanRevisionResponse => {
  if (!isRecord(v)) throw invalidResponseError("AI analytical plan revision response");
  if (isClarificationResponse(v)) return v;
  if (typeof v.id === "string" && typeof v.canonical_hash === "string") {
    return v as unknown as PlanVersionRead;
  }
  throw invalidResponseError("AI analytical plan revision response");
};

export function isClarificationOutcome(
  value: AnalyticalPlanCreateResponse | AnalyticalPlanRevisionResponse,
): value is AnalyticalPlanClarificationResponse {
  return "outcome" in value && value.outcome === "clarification_required";
}

/**
 * Generates or reuses a stable caller-owned Idempotency-Key for a request fingerprint.
 * Identical retries reuse the exact same key; changed request payloads rotate to a new UUID.
 */
export function resolveIdempotencyKeyForPayload(
  tracker: { fingerprint: string; key: string } | null,
  fingerprint: string,
): { fingerprint: string; key: string } {
  if (tracker && tracker.fingerprint === fingerprint) {
    return tracker;
  }
  return { fingerprint, key: crypto.randomUUID() };
}

export const aiApi = {
  listConversations: (
    projectId: string,
    options?: { readonly cursor?: string | null; readonly limit?: number; readonly signal?: AbortSignal },
  ) => {
    const params = new URLSearchParams();
    params.set("limit", String(options?.limit ?? 20));
    if (options?.cursor) params.set("cursor", options.cursor);
    return fetchJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}/conversations?${params.toString()}`,
      parseConversationList,
      { signal: options?.signal },
    );
  },

  createConversation: (
    projectId: string,
    payload: ConversationCreateRequest,
    idempotencyKey: string,
  ) =>
    fetchJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}/conversations`,
      parseConversation,
      { method: "POST", body: payload, idempotencyKey },
    ),

  getConversation: (conversationId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/conversations/${encodeURIComponent(conversationId)}`,
      parseConversation,
      { signal },
    ),

  listMessages: (
    conversationId: string,
    options?: { readonly cursor?: string | null; readonly limit?: number; readonly signal?: AbortSignal },
  ) => {
    const params = new URLSearchParams();
    params.set("limit", String(options?.limit ?? 50));
    if (options?.cursor) params.set("cursor", options.cursor);
    return fetchJson(
      `/api/bff/v1/conversations/${encodeURIComponent(conversationId)}/messages?${params.toString()}`,
      parseMessageList,
      { signal: options?.signal },
    );
  },

  submitMessage: (
    conversationId: string,
    payload: MessageCreateRequest,
    idempotencyKey: string,
  ) =>
    fetchJson(
      `/api/bff/v1/conversations/${encodeURIComponent(conversationId)}/messages`,
      parseMessageSubmission,
      { method: "POST", body: payload, idempotencyKey },
    ),

  listWorkspaceBudgets: (workspaceId: string, limit = 50, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workspaces/${encodeURIComponent(workspaceId)}/budgets?limit=${limit}`,
      parseBudgetList,
      { signal },
    ),

  getWorkspaceUsage: (workspaceId: string, periodKey?: string | null, signal?: AbortSignal) => {
    const query = periodKey ? `?period_key=${encodeURIComponent(periodKey)}` : "";
    return fetchJson(
      `/api/bff/v1/workspaces/${encodeURIComponent(workspaceId)}/usage${query}`,
      parseUsageSummary,
      { signal },
    );
  },

  getProjectUsage: (projectId: string, signal?: AbortSignal) =>
    fetchJson(`/api/bff/v1/projects/${encodeURIComponent(projectId)}/usage`, parseUsageSummary, {
      signal,
    }),

  getWorkflowUsage: (workflowId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/usage`,
      parseUsageSummary,
      { signal },
    ),

  createAiAssistedPlan: (
    projectId: string,
    payload: AnalyticalPlanCreateRequest,
    idempotencyKey: string,
  ) =>
    fetchJson(
      `/api/bff/v1/projects/${encodeURIComponent(projectId)}/analytical-plans`,
      parseAiPlanCreateResponse,
      {
        method: "POST",
        body: { ...payload, mode: "ai_assisted" },
        idempotencyKey,
      },
    ),

  createAiAssistedPlanRevision: (
    planId: string,
    payload: AnalyticalPlanRevisionRequest,
    idempotencyKey: string,
  ) =>
    fetchJson(
      `/api/bff/v1/analytical-plans/${encodeURIComponent(planId)}/revisions`,
      parseAiPlanRevisionResponse,
      {
        method: "POST",
        body: { ...payload, mode: "ai_assisted" },
        idempotencyKey,
      },
    ),

  startWorkflow: (workflowId: string, payload: WorkflowStartRequest, idempotencyKey: string) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/start`,
      parseWorkflowControl,
      { method: "POST", body: payload, idempotencyKey },
    ),

  pauseWorkflow: (workflowId: string, payload: WorkflowPauseRequest, idempotencyKey: string) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/pause`,
      parseWorkflowControl,
      { method: "POST", body: payload, idempotencyKey },
    ),

  resumeWorkflow: (workflowId: string, payload: WorkflowResumeRequest, idempotencyKey: string) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/resume`,
      parseWorkflowControl,
      { method: "POST", body: payload, idempotencyKey },
    ),

  cancelWorkflow: (workflowId: string, payload: WorkflowCancelRequest, idempotencyKey: string) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/cancel`,
      parseWorkflowControl,
      { method: "POST", body: payload, idempotencyKey },
    ),

  retryWorkflow: (workflowId: string, payload: WorkflowRetryRequest, idempotencyKey: string) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/retry`,
      parseWorkflowControl,
      { method: "POST", body: payload, idempotencyKey },
    ),

  listWorkflowSteps: (workflowId: string, limit = 50, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/steps?limit=${limit}`,
      parseWorkflowStepList,
      { signal },
    ),

  listWorkflowEvents: (workflowId: string, limit = 50, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/events?limit=${limit}`,
      parseWorkflowEventList,
      { signal },
    ),

  getWorkflowProgress: (workflowId: string, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/progress`,
      parseWorkflowProgress,
      { signal },
    ),

  listWorkflowJobs: (workflowId: string, limit = 50, signal?: AbortSignal) =>
    fetchJson(
      `/api/bff/v1/workflows/${encodeURIComponent(workflowId)}/jobs?limit=${limit}`,
      parseWorkflowJobList,
      { signal },
    ),

  cancelJob: (jobId: string, payload: JobCancelRequest, idempotencyKey: string) =>
    fetchJson(`/api/bff/v1/jobs/${encodeURIComponent(jobId)}/cancel`, parseJobCancel, {
      method: "POST",
      body: payload,
      idempotencyKey,
    }),
} as const;
