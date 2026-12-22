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

export async function DELETE(request: NextRequest, context: RouteContext) {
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

  let qs = "";
  const rawRv = request.nextUrl.searchParams.get("expected_row_version");
  if (rawRv !== null) {
    if (!/^[1-9]\d*$/.test(rawRv)) {
      return problemJsonResponse(422, {
        code: "VALIDATION_ERROR",
        detail: "Query parameter 'expected_row_version' must be a positive integer.",
        request_id: requestId,
        retryable: false,
      });
    }
    qs = `?expected_row_version=${encodeURIComponent(rawRv)}`;
  }

  return forwardJsonToBackend({
    method: "DELETE",
    upstreamPath: `/api/v1/projects/${encodeURIComponent(projectId)}${qs}`,
    request,
    optionalIdempotencyKey: true,
  });
}
