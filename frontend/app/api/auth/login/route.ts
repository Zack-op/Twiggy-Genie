import { proxyBackend, readJsonBody } from "@/lib/server/backend";

/** Forward login credentials to the existing API without exposing them to browser logs. */
export async function POST(request: Request): Promise<Response> {
  const body = await readJsonBody(request);
  if (body === null) return Response.json({ code: "REQUEST_TOO_LARGE", message: "The request is too large." }, { status: 413 });
  return proxyBackend("/api/auth/login", request, { body });
}
