import { proxyBackend, readJsonBody } from "@/lib/server/backend";

/** Forward registration to the existing transaction-safe identity service. */
export async function POST(request: Request): Promise<Response> {
  const body = await readJsonBody(request);
  if (body === null) return Response.json({ code: "REQUEST_TOO_LARGE", message: "The request is too large." }, { status: 413 });
  return proxyBackend("/api/auth/signup", request, { body });
}
