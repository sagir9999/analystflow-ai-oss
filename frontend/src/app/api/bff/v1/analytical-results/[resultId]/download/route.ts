import { type NextRequest } from "next/server";
import {
  forwardJsonDownloadToBackend,
  isValidUuidParam,
  problemJsonResponse,
  resolveSafeRequestId,
} from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ resultId: string }> },
) {
  const requestId = resolveSafeRequestId(request.headers.get("x-request-id"));
  const { resultId } = await context.params;
  if (!isValidUuidParam(resultId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid analytical result identifier format.",
      request_id: requestId,
      retryable: false,
    });
  }
  return forwardJsonDownloadToBackend({
    upstreamPath: `/api/v1/analytical-results/${encodeURIComponent(resultId)}/download`,
    request,
    filename: `analytical-result-${resultId}.json`,
  });
}
