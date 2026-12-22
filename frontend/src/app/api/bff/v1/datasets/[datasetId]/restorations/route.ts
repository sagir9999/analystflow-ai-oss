import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  readRawBoundedJsonBody,
  resolveSafeRequestId,
  validateBffMutationRequest,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ datasetId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { datasetId } = await context.params;
  if (!isValidUuidParam(datasetId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid dataset identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  const guard = validateBffMutationRequest(request, requestId);
  if (!guard.ok) return guard.response;

  const rawBody = await readRawBoundedJsonBody(request, requestId);
  if (!rawBody.ok) return rawBody.response;

  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: `/api/v1/datasets/${encodeURIComponent(datasetId)}/restorations`,
    request,
    bodyText: rawBody.bodyText,
    forwardIdempotencyKey: true,
    timeoutMs: 30_000,
  });
}
