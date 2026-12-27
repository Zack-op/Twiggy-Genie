import { createMcpClient } from "@/lib/server/mcp-client";
import { isCommerceToolName, removeUntrustedDescriptions, validateToolArguments } from "@/lib/genie/tool-validation";

/** Read the live cart through the authenticated MCP tool, never the REST cart route. */
export async function GET(request: Request): Promise<Response> {
  const authorization = request.headers.get("authorization");
  const token = authorization?.startsWith("Bearer ") ? authorization.slice(7).trim() : "";
  if (!token) return Response.json({ code: "AUTHENTICATION_REQUIRED", message: "Sign in to view your cart." }, { status: 401 });

  const mcp = createMcpClient(token);
  try {
    const tools = await mcp.discover(request.signal);
    const viewCart = tools.find((tool) => tool.name === "view_cart");
    if (!viewCart || !isCommerceToolName(viewCart.name)) {
      return Response.json({ code: "MCP_TOOL_CONTRACT", message: "The MCP cart tool is unavailable." }, { status: 503 });
    }
    const validation = await validateToolArguments(viewCart, {});
    if (!validation.valid) return Response.json({ code: "MCP_TOOL_SCHEMA", message: "The cart tool schema could not be validated." }, { status: 502 });
    const result = await mcp.callTool(viewCart, validation.value, 12_000, request.signal);
    if (result.isError) return Response.json({ code: "CART_UNAVAILABLE", message: "Twiggy could not load the current cart." }, { status: 409 });
    return Response.json(removeUntrustedDescriptions(result.structuredContent ?? result.content), { headers: { "Cache-Control": "no-store" } });
  } catch {
    return Response.json({ code: "MCP_UNAVAILABLE", message: "Twiggy could not reach the authenticated MCP service." }, { status: 503 });
  } finally {
    await mcp.close();
  }
}
