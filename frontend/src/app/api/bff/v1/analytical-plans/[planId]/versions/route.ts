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
  context: { params: Promise<{ planId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { planId } = await context.params;
  if (!isValidUuidParam(planId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid analytical plan identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/analytical-plans/${encodeURIComponent(planId)}/versions`,
    request,
    timeoutMs: 15_000,
  });
}
