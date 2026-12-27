import { proxyBackend } from "@/lib/server/backend";

/** Revoke the server session before the browser clears its sessionStorage token. */
export async function POST(request: Request): Promise<Response> {
  return proxyBackend("/api/auth/logout", request, { authenticated: true, body: "" });
}
