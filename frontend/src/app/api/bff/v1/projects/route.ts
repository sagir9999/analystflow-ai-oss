import type { NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  readBoundedJsonBody,
  resolveSafeRequestId,
  validateBffMutationRequest,
  validatePaginationParams,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const pagination = validatePaginationParams(request.nextUrl.searchParams);
  if (!pagination.ok) {
    return pagination.error;
  }

  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/projects${pagination.queryString}`,
    request,
  });
}

export async function POST(request: NextRequest) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const guard = validateBffMutationRequest(request, requestId);
  if (!guard.ok) {
    return guard.response;
  }

  const body = await readBoundedJsonBody(request, requestId);
  if (!body.ok) {
    return body.response;
  }

  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: "/api/v1/projects",
    request,
    bodyText: body.bodyText,
  });
}
