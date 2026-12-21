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
  context: { params: Promise<{ jobId: string }> },
) {
  const { jobId } = await context.params;
  if (!isValidUuidParam(jobId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid job identifier format.",
      request_id: resolveSafeRequestId(request.headers.get("x-request-id")),
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/jobs/${encodeURIComponent(jobId)}/attempts`,
    request,
  });
}
