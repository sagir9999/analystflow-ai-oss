import type { NextRequest } from "next/server";
import { forwardJsonToBackend, validatePaginationParams } from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const pagination = validatePaginationParams(request.nextUrl.searchParams);
  if (!pagination.ok) {
    return pagination.error;
  }

  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: `/api/v1/workspaces${pagination.queryString}`,
    request,
  });
}
