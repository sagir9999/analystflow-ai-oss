/**
 * Typed frontend API contracts and runtime validators derived from FastAPI OpenAPI schemas.
 *
 * Keeps runtime checks lightweight without adding schema-generation packages.
 */

import {
  PROJECT_DOMAINS,
  type ProjectCreatePayload,
  type ProjectDomain,
  type ProjectRecord,
  type ProjectStatus,
} from "@/types/project";

export type { ProjectCreatePayload, ProjectDomain, ProjectRecord, ProjectStatus };

export interface LivenessResponse {
  readonly status: "live";
  readonly service: string;
  readonly version: string;
}

export interface ReadinessComponents {
  readonly configuration: "ready" | "not_initialized" | "error";
  readonly database: string;
  readonly migrations: "current" | "required" | "unknown";
  readonly auth: string;
  readonly workspace: string;
  readonly hosted_auth: "not_implemented";
  readonly worker: "not_implemented";
  readonly ai_provider: "mock_uninitialized";
}

export interface ReadinessResponse {
  readonly status: "foundation_ready" | "not_ready";
  readonly service: string;
  readonly version: string;
  readonly foundation_ready: boolean;
  readonly full_product_ready: boolean;
  readonly components: ReadinessComponents;
}

export interface HealthReadyStatus {
  readonly httpStatus: 200 | 503;
  readonly payload: ReadinessResponse;
}

export interface CurrentUserResponse {
  readonly user_id: string;
  readonly display_name: string;
  readonly status: "active" | "disabled";
  readonly auth_mode: "development_loopback";
  readonly hosted_auth_implemented: false;
}

export interface WorkspaceRecord {
  readonly id: string;
  readonly owner_user_id: string;
  readonly name: string;
  readonly status: "active" | "suspended";
  readonly row_version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface CursorPaginatedResponse<T> {
  readonly items: readonly T[];
  readonly cursor: string | null;
  readonly limit: number;
  readonly has_more: boolean;
}

export type WorkspaceListResponse = CursorPaginatedResponse<WorkspaceRecord>;
export type ProjectListResponse = CursorPaginatedResponse<ProjectRecord>;

export interface ProjectUpdatePayload {
  readonly expected_row_version: number;
  readonly name?: string;
  readonly business_objective?: string;
  readonly description?: string | null;
  readonly domain?: ProjectDomain;
}

export interface ProjectDeleteResponse {
  readonly project_id: string;
  readonly status: ProjectStatus;
  readonly already_deleted: boolean;
  readonly pending_cleanup_count: number;
  readonly cleanup_status: "complete" | "pending_reconciliation";
  readonly released_quota_bytes: number;
  readonly retained_audit_events_count: number;
}

export interface ProblemDetails {
  readonly code: string;
  readonly detail: string;
  readonly request_id: string | null;
  readonly retryable: boolean;
}

const DOMAIN_SET = new Set<string>(PROJECT_DOMAINS.map((d) => d.value));

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function assertString(obj: Record<string, unknown>, key: string): string {
  const val = obj[key];
  if (typeof val !== "string") {
    throw new Error(`Invalid field '${key}': expected string.`);
  }
  return val;
}

function assertBoolean(obj: Record<string, unknown>, key: string): boolean {
  const val = obj[key];
  if (typeof val !== "boolean") {
    throw new Error(`Invalid field '${key}': expected boolean.`);
  }
  return val;
}

function assertNumber(obj: Record<string, unknown>, key: string): number {
  const val = obj[key];
  if (typeof val !== "number" || !Number.isFinite(val)) {
    throw new Error(`Invalid field '${key}': expected number.`);
  }
  return val;
}

export function parseLivenessResponse(raw: unknown): LivenessResponse {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid liveness response object.");
  }
  if (raw.status !== "live") {
    throw new Error("Unexpected liveness status.");
  }
  return {
    status: "live",
    service: assertString(raw, "service"),
    version: assertString(raw, "version"),
  };
}

export function parseReadinessResponse(raw: unknown): ReadinessResponse {
  if (!isPlainObject(raw) || !isPlainObject(raw.components)) {
    throw new Error("Invalid readiness response object.");
  }
  const status = raw.status;
  if (status !== "foundation_ready" && status !== "not_ready") {
    throw new Error("Invalid readiness status value.");
  }
  const comp = raw.components;
  const configState = comp.configuration;
  const migrationsState = comp.migrations;
  if (configState !== "ready" && configState !== "not_initialized" && configState !== "error") {
    throw new Error("Invalid readiness components.configuration value.");
  }
  if (migrationsState !== "current" && migrationsState !== "required" && migrationsState !== "unknown") {
    throw new Error("Invalid readiness components.migrations value.");
  }

  return {
    status,
    service: assertString(raw, "service"),
    version: assertString(raw, "version"),
    foundation_ready: assertBoolean(raw, "foundation_ready"),
    full_product_ready: assertBoolean(raw, "full_product_ready"),
    components: {
      configuration: configState,
      database: assertString(comp, "database"),
      migrations: migrationsState,
      auth: assertString(comp, "auth"),
      workspace: assertString(comp, "workspace"),
      hosted_auth: "not_implemented",
      worker: "not_implemented",
      ai_provider: "mock_uninitialized",
    },
  };
}

export function parseCurrentUserResponse(raw: unknown): CurrentUserResponse {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid current-user response object.");
  }
  const userStatus = raw.status;
  if (userStatus !== "active" && userStatus !== "disabled") {
    throw new Error("Invalid user account status.");
  }
  if (raw.auth_mode !== "development_loopback") {
    throw new Error("Unsupported auth_mode in Phase 3.9.");
  }
  return {
    user_id: assertString(raw, "user_id"),
    display_name: assertString(raw, "display_name"),
    status: userStatus,
    auth_mode: "development_loopback",
    hosted_auth_implemented: false,
  };
}

export function parseWorkspaceRecord(raw: unknown): WorkspaceRecord {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid workspace response object.");
  }
  const wsStatus = raw.status;
  if (wsStatus !== "active" && wsStatus !== "suspended") {
    throw new Error("Invalid workspace status.");
  }
  return {
    id: assertString(raw, "id"),
    owner_user_id: assertString(raw, "owner_user_id"),
    name: assertString(raw, "name"),
    status: wsStatus,
    row_version: assertNumber(raw, "row_version"),
    created_at: assertString(raw, "created_at"),
    updated_at: assertString(raw, "updated_at"),
  };
}

export function parseWorkspaceListResponse(raw: unknown): WorkspaceListResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.items)) {
    throw new Error("Invalid workspace list envelope.");
  }
  const cursor = raw.cursor === null || typeof raw.cursor === "string" ? raw.cursor : null;
  if (raw.cursor !== null && typeof raw.cursor !== "string") {
    throw new Error("Invalid cursor value in workspace list.");
  }
  return {
    items: raw.items.map(parseWorkspaceRecord),
    cursor,
    limit: assertNumber(raw, "limit"),
    has_more: assertBoolean(raw, "has_more"),
  };
}

export function parseProjectRecord(raw: unknown): ProjectRecord {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid project response object.");
  }
  const domain = assertString(raw, "domain");
  if (!DOMAIN_SET.has(domain)) {
    throw new Error(`Unsupported project domain '${domain}'.`);
  }
  const status = raw.status;
  if (status !== "draft" && status !== "active" && status !== "deleted") {
    throw new Error("Invalid project lifecycle status.");
  }
  const descriptionRaw = raw.description;
  if (descriptionRaw !== null && typeof descriptionRaw !== "string") {
    throw new Error("Invalid project description type.");
  }

  return {
    id: assertString(raw, "id"),
    workspace_id: assertString(raw, "workspace_id"),
    name: assertString(raw, "name"),
    business_objective: assertString(raw, "business_objective"),
    description: descriptionRaw,
    domain: domain as ProjectDomain,
    status,
    row_version: assertNumber(raw, "row_version"),
    created_at: assertString(raw, "created_at"),
    updated_at: assertString(raw, "updated_at"),
  };
}

export function parseProjectListResponse(raw: unknown): ProjectListResponse {
  if (!isPlainObject(raw) || !Array.isArray(raw.items)) {
    throw new Error("Invalid project list envelope.");
  }
  const cursor = raw.cursor === null || typeof raw.cursor === "string" ? raw.cursor : null;
  if (raw.cursor !== null && typeof raw.cursor !== "string") {
    throw new Error("Invalid cursor value in project list.");
  }
  return {
    items: raw.items.map(parseProjectRecord),
    cursor,
    limit: assertNumber(raw, "limit"),
    has_more: assertBoolean(raw, "has_more"),
  };
}

export function parseProjectDeleteResponse(raw: unknown): ProjectDeleteResponse {
  if (!isPlainObject(raw)) {
    throw new Error("Invalid project delete response envelope.");
  }
  const status = raw.status;
  if (status !== "draft" && status !== "active" && status !== "deleted") {
    throw new Error("Invalid project delete status.");
  }
  const cleanupStatus = raw.cleanup_status;
  if (cleanupStatus !== "complete" && cleanupStatus !== "pending_reconciliation") {
    throw new Error("Invalid project delete cleanup_status.");
  }
  return {
    project_id: assertString(raw, "project_id"),
    status,
    already_deleted: assertBoolean(raw, "already_deleted"),
    pending_cleanup_count: assertNumber(raw, "pending_cleanup_count"),
    cleanup_status: cleanupStatus,
    released_quota_bytes: assertNumber(raw, "released_quota_bytes"),
    retained_audit_events_count: assertNumber(raw, "retained_audit_events_count"),
  };
}

export function parseProblemDetails(raw: unknown): ProblemDetails | null {
  if (!isPlainObject(raw)) return null;
  if (typeof raw.code !== "string" || typeof raw.detail !== "string") {
    return null;
  }
  return {
    code: raw.code,
    detail: raw.detail,
    request_id: typeof raw.request_id === "string" ? raw.request_id : null,
    retryable: typeof raw.retryable === "boolean" ? raw.retryable : false,
  };
}
