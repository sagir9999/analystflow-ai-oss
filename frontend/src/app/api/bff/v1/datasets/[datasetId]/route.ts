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

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ datasetId: string }> },
) {
  const { datasetId } = await context.params;
  if (!isValidUuidParam(datasetId)) {
    return problemJsonResponse(422, {
      code: "VALIDATION_ERROR",
      detail: "Invalid dataset identifier format.",
      request_id: resolveSafeRequestId(request.headers.get("x-request-id")),
      retryable: false,
    });
  }
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/datasets/${encodeURIComponent(datasetId)}`,
    request,
  });
}

export async function PATCH(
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
    method: "PATCH",
    upstreamPath: `/api/v1/datasets/${encodeURIComponent(datasetId)}`,
    request,
    bodyText: rawBody.bodyText,
  });
}

export async function DELETE(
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

  let qs = "";
  const rawRv = request.nextUrl.searchParams.get("expected_row_version");
  if (rawRv !== null) {
    if (!/^[1-9]\d*$/.test(rawRv)) {
      return problemJsonResponse(422, {
        code: "VALIDATION_ERROR",
        detail: "Query parameter 'expected_row_version' must be a positive integer.",
        request_id: requestId,
        retryable: false,
      });
    }
    qs = `?expected_row_version=${encodeURIComponent(rawRv)}`;
  }

  return forwardJsonToBackend({
    method: "DELETE",
    upstreamPath: `/api/v1/datasets/${encodeURIComponent(datasetId)}${qs}`,
    request,
    optionalIdempotencyKey: true,
  });
}
