import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidToolIdParam,
  problemJsonResponse,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ toolId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { toolId } = await context.params;
  if (!isValidToolIdParam(toolId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid analytical tool identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/analytical-tools/${encodeURIComponent(toolId)}/schema`,
    request,
    timeoutMs: 15_000,
  });
}
