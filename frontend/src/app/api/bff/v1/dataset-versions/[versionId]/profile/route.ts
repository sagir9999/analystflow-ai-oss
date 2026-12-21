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
  context: { params: Promise<{ versionId: string }> },
) {
  const { versionId } = await context.params;
  if (!isValidUuidParam(versionId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid dataset version identifier format.",
      request_id: resolveSafeRequestId(request.headers.get("x-request-id")),
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/dataset-versions/${encodeURIComponent(versionId)}/profile`,
    request,
    timeoutMs: 15_000,
    maxResponseBytes: 4 * 1024 * 1024,
  });
}
