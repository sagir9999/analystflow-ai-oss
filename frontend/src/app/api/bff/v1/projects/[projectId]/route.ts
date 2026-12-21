import type { NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  readBoundedJsonBody,
  resolveSafeRequestId,
  validateBffMutationRequest,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

interface RouteContext {
  readonly params: Promise<{ projectId: string }>;
}

export async function GET(request: NextRequest, context: RouteContext) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { projectId } = await context.params;
  if (!isValidUuidParam(projectId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid project_id UUID identifier.",
      request_id: requestId,
      retryable: false,
    });
  }

  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/projects/${projectId}`,
    request,
  });
}

export async function PATCH(request: NextRequest, context: RouteContext) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { projectId } = await context.params;
  if (!isValidUuidParam(projectId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid project_id UUID identifier.",
      request_id: requestId,
      retryable: false,
    });
  }

  const guard = validateBffMutationRequest(request, requestId);
  if (!guard.ok) {
    return guard.response;
  }

  const body = await readBoundedJsonBody(request, requestId);
  if (!body.ok) {
    return body.response;
  }

  return forwardJsonToBackend({
    method: "PATCH",
    upstreamPath: `/api/v1/projects/${projectId}`,
    request,
    bodyText: body.bodyText,
  });
}
