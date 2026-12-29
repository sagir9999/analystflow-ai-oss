import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  readRawBoundedJsonBody,
  resolveSafeRequestId,
  validatePaginationParams,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ projectId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { projectId } = await context.params;
  if (!isValidUuidParam(projectId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid project identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  const pagination = validatePaginationParams(request.nextUrl.searchParams, 100);
  if (!pagination.ok) return pagination.error;
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/projects/${encodeURIComponent(projectId)}/analytical-plans${pagination.queryString}`,
    request,
    timeoutMs: 15_000,
  });
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ projectId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { projectId } = await context.params;
  if (!isValidUuidParam(projectId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid project identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  const body = await readRawBoundedJsonBody(request, requestId);
  if (!body.ok) return body.response;
  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: `/api/v1/projects/${encodeURIComponent(projectId)}/analytical-plans`,
    request,
    bodyText: body.bodyText,
    timeoutMs: 30_000,
    optionalIdempotencyKey: true,
  });
}
