import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
  validatePaginationParams,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

const MAX_PREVIEW_LIMIT = 200;
const MAX_PREVIEW_RESPONSE_BYTES = 4 * 1024 * 1024;

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ versionId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { versionId } = await context.params;
  if (!isValidUuidParam(versionId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid dataset version identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }

  const pagination = validatePaginationParams(request.nextUrl.searchParams, MAX_PREVIEW_LIMIT);
  if (!pagination.ok) {
    return pagination.error;
  }

  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/dataset-versions/${encodeURIComponent(versionId)}/preview${pagination.queryString}`,
    request,
    timeoutMs: 15_000,
    maxResponseBytes: MAX_PREVIEW_RESPONSE_BYTES,
  });
}
