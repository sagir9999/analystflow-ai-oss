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
  context: { params: Promise<{ requestId: string }> },
) {
  const reqId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { requestId } = await context.params;
  if (!isValidUuidParam(requestId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid approval request identifier format.",
      request_id: reqId,
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/approval-requests/${encodeURIComponent(requestId)}/invalidations`,
    request,
    timeoutMs: 15_000,
  });
}
