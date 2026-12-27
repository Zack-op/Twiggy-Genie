import { getGroqProviderStatus } from "@/lib/genie/groq-config";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** Report safe provider readiness metadata without returning any secret values. */
export async function GET(): Promise<Response> {
  return Response.json(getGroqProviderStatus(process.env), { headers: { "Cache-Control": "no-store" } });
}
