import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  readRawBoundedJsonBody,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ planVersionId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { planVersionId } = await context.params;
  if (!isValidUuidParam(planVersionId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid plan version identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  const body = await readRawBoundedJsonBody(request, requestId);
  if (!body.ok) return body.response;
  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: `/api/v1/plan-versions/${encodeURIComponent(planVersionId)}/review-requests`,
    request,
    bodyText: body.bodyText,
    timeoutMs: 15_000,
    forwardIdempotencyKey: true,
  });
}
