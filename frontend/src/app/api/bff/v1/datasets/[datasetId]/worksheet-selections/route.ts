import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  readBoundedJsonBody,
  resolveSafeRequestId,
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
  const contentType = (request.headers.get("content-type") ?? "").split(";", 1)[0]?.trim().toLowerCase() ?? "";
  if (contentType !== "application/json") {
    return problemJsonResponse(415, {
      code: "UNSUPPORTED_MEDIA_TYPE",
      detail: "State-changing BFF requests must use 'application/json'.",
      request_id: requestId,
      retryable: false,
    });
  }
  const body = await readBoundedJsonBody(request, requestId);
  if (!body.ok) return body.response;
  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: `/api/v1/datasets/${encodeURIComponent(datasetId)}/worksheet-selections`,
    request,
    bodyText: body.bodyText,
    timeoutMs: 60_000,
  });
}
