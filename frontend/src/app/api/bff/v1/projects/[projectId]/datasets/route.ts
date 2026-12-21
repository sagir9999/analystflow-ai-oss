import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  forwardMultipartUploadToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
  validatePaginationParams,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ projectId: string }> },
) {
  const { projectId } = await context.params;
  if (!isValidUuidParam(projectId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid project identifier format.",
      request_id: resolveSafeRequestId(request.headers.get("x-request-id")),
      retryable: false,
    });
  }
  const pagination = validatePaginationParams(request.nextUrl.searchParams);
  if (!pagination.ok) return pagination.error;
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/projects/${encodeURIComponent(projectId)}/datasets${pagination.queryString}`,
    request,
  });
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ projectId: string }> },
) {
  const { projectId } = await context.params;
  if (!isValidUuidParam(projectId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid project identifier format.",
      request_id: resolveSafeRequestId(request.headers.get("x-request-id")),
      retryable: false,
    });
  }
  return forwardMultipartUploadToBackend({
    upstreamPath: `/api/v1/projects/${encodeURIComponent(projectId)}/datasets`,
    request,
  });
}
