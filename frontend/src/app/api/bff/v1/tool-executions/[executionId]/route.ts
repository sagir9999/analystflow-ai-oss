import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ executionId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { executionId } = await context.params;
  if (!isValidUuidParam(executionId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid tool execution identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/tool-executions/${encodeURIComponent(executionId)}`,
    request,
    timeoutMs: 15_000,
  });
}
