import { type NextRequest } from "next/server";
import {
  forwardJsonToBackend,
  isValidUuidParam,
  problemJsonResponse,
  readRawBoundedJsonBody,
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
    upstreamPath: `/api/v1/approval-requests/${encodeURIComponent(requestId)}/decisions`,
    request,
    timeoutMs: 15_000,
  });
}

export async function POST(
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
  const body = await readRawBoundedJsonBody(request, reqId);
  if (!body.ok) return body.response;
  return forwardJsonToBackend({
    method: "POST",
    upstreamPath: `/api/v1/approval-requests/${encodeURIComponent(requestId)}/decisions`,
    request,
    bodyText: body.bodyText,
    timeoutMs: 15_000,
    forwardIdempotencyKey: true,
  });
}
