import { runGenieTurn } from "@/lib/genie/orchestrator";
import type { ChatTurnRequest, GenieEvent } from "@/lib/genie/contracts";
import { getConversationStore } from "@/lib/genie/conversation-store";
import { createMcpClient } from "@/lib/server/mcp-client";
import { fetchProfile } from "@/lib/server/backend";
import { createGroqProvider } from "@/lib/server/groq-provider";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const idPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/iu;

function readRequest(value: unknown): ChatTurnRequest | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  const candidate = value as Record<string, unknown>;
  if (typeof candidate.turnId !== "string" || !idPattern.test(candidate.turnId)) return null;
  if (typeof candidate.message !== "string" || candidate.message.trim().length === 0 || candidate.message.length > 2000) return null;
  if (candidate.conversationId !== undefined && (typeof candidate.conversationId !== "string" || !idPattern.test(candidate.conversationId))) return null;
  return {
    turnId: candidate.turnId,
    message: candidate.message.trim(),
    ...(typeof candidate.conversationId === "string" ? { conversationId: candidate.conversationId } : {}),
  };
}

function eventFrame(event: GenieEvent): Uint8Array {
  return new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`);
}

/** Stream one authenticated chat turn while keeping all commerce calls on the MCP adapter. */
export async function POST(request: Request): Promise<Response> {
  const authorization = request.headers.get("authorization");
  const token = authorization?.startsWith("Bearer ") ? authorization.slice(7).trim() : "";
  if (!token) return Response.json({ code: "AUTHENTICATION_REQUIRED", message: "Sign in to talk with Genie." }, { status: 401 });

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return Response.json({ code: "INVALID_REQUEST", message: "Send a valid JSON chat request." }, { status: 400 });
  }
  const turn = readRequest(body);
  if (!turn) return Response.json({ code: "INVALID_REQUEST", message: "A message and valid turn ID are required." }, { status: 422 });

  const abort = new AbortController();
  if (request.signal.aborted) abort.abort();
  else request.signal.addEventListener("abort", () => abort.abort(), { once: true });
  let cancelled = false;
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const emit = (event: GenieEvent): void => {
        if (!cancelled) controller.enqueue(eventFrame(event));
      };
      void runGenieTurn(
        { ...turn, token, signal: abort.signal, emit },
        {
          provider: createGroqProvider(),
          createMcp: createMcpClient,
          loadProfile: fetchProfile,
          store: getConversationStore(),
        },
      ).catch(() => {
        emit({ type: "error", code: "GENIE_REQUEST_FAILED", message: "Genie could not complete this turn." });
        emit({ type: "done" });
      }).finally(() => {
        if (!cancelled) controller.close();
      });
    },
    cancel() {
      cancelled = true;
      abort.abort();
    },
  });

  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      "Cache-Control": "no-cache, no-transform",
      Connection: "keep-alive",
      "X-Accel-Buffering": "no",
    },
  });
}
