import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

const MAX_PREVIEW_RESPONSE_BYTES = 4 * 1024 * 1024;

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ proposalId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { proposalId } = await context.params;
  if (!isValidUuidParam(proposalId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid transformation proposal identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/transformations/${encodeURIComponent(proposalId)}/preview`,
    request,
    timeoutMs: 15_000,
    maxResponseBytes: MAX_PREVIEW_RESPONSE_BYTES,
  });
}
