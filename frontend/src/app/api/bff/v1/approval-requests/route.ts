import { type NextRequest } from "next/server";
import { forwardJsonToBackend } from "@/lib/bff/server-proxy";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  return forwardJsonToBackend({
    method: "GET",
    upstreamPath: "/api/v1/approval-requests",
    request,
    timeoutMs: 15_000,
  });
}
