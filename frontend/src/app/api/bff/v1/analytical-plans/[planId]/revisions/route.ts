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
  const body = await readRawBoundedJsonBody(request, requestId);
  if (!body.ok) return body.response;
  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: `/api/v1/analytical-plans/${encodeURIComponent(planId)}/revisions`,
    request,
    bodyText: body.bodyText,
    timeoutMs: 30_000,
    forwardIdempotencyKey: true,
  });
}
