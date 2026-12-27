import { proxyBackend, readJsonBody } from "@/lib/server/backend";

/** Read the authenticated user's profile through the existing REST profile contract. */
export async function GET(request: Request): Promise<Response> {
  return proxyBackend("/api/me/profile", request, { authenticated: true });
}

/** Update only the existing profile fields through the authoritative REST endpoint. */
export async function PUT(request: Request): Promise<Response> {
  const body = await readJsonBody(request);
  if (body === null) return Response.json({ code: "REQUEST_TOO_LARGE", message: "The request is too large." }, { status: 413 });
  return proxyBackend("/api/me/profile", request, { authenticated: true, body });
}
