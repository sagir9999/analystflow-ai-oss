import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
  validatePaginationParams,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ workspaceId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { workspaceId } = await context.params;
  if (!isValidUuidParam(workspaceId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid workspace identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  const pagination = validatePaginationParams(request.nextUrl.searchParams, 100);
  if (!pagination.ok) return pagination.error;
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/budgets${pagination.queryString}`,
    request,
    timeoutMs: 15_000,
  });
}
