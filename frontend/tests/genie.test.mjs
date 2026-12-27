import assert from "node:assert/strict";
import test from "node:test";
import { ALLOWED_TOOL_NAMES } from "../lib/genie/contracts.ts";
import { postGenieTurn } from "../lib/genie/chat-request.ts";
import { decideConfirmation, parseExplicitOrderBudget } from "../lib/genie/confirmation.ts";
import { ConversationStore } from "../lib/genie/conversation-store.ts";
import { parseCartIntent } from "../lib/genie/cart-intent.ts";
import { formatOrderLineTotal, matchingPlacedPreviewDetails, orderEtaDisplay } from "../lib/genie/order-summary.ts";
import { mcpAuthorizationHeaders } from "../lib/genie/mcp-auth.ts";
import { buildGroqResponseRequest, getGroqProviderStatus, groqClientOptions, resolveGroqProviderSettings } from "../lib/genie/groq-config.ts";
import { classifyGroqFailure } from "../lib/genie/provider-errors.ts";
import { collectResponsesStream } from "../lib/genie/responses-stream.ts";
import { runGenieTurn } from "../lib/genie/orchestrator.ts";
import { consumeGenieStream } from "../lib/genie/sse.ts";
import { isCommerceToolName, removeUntrustedDescriptions, toResponseTool, validateToolArguments } from "../lib/genie/tool-validation.ts";

const schema = (properties = {}, required = []) => ({ type: "object", properties, required, additionalProperties: false });
const definitions = [
  { name: "search_restaurants", inputSchema: schema({ city: { type: "string" }, query: { type: "string" } }) },
  { name: "get_menu", inputSchema: schema({ restaurant_id: { type: "string" } }, ["restaurant_id"]) },
  { name: "add_to_cart", inputSchema: schema({
    dish_id: { type: "string" }, quantity: { type: "integer", minimum: 0 },
    mode: { type: "string", enum: ["add", "set"], default: "add" },
    replace_dish_id: { anyOf: [{ type: "string" }, { type: "null" }], default: null },
    switch_restaurant: { type: "boolean", default: false },
    expected_cart_version: { anyOf: [{ type: "integer", minimum: 0 }, { type: "null" }], default: null },
  }, ["dish_id", "quantity"]) },
  { name: "view_cart", inputSchema: schema() },
  { name: "preview_order", inputSchema: schema({ order_budget_inr: { type: "integer", minimum: 0 } }) },
  { name: "place_order", inputSchema: schema({ confirmation_id: { type: "string" }, acknowledge_high_value: { type: "boolean" } }, ["confirmation_id"]) },
  { name: "track_order", inputSchema: schema({ order_id: { type: "string" } }, ["order_id"]) },
  { name: "cancel_order", inputSchema: schema({ order_id: { type: "string" } }, ["order_id"]) },
];

const profile = { city: "Delhi", diet: "veg", allergens: ["peanuts"], budget: 1500, address: "12 Test Road", version: 2 };
const cart = { restaurant_id: "rest-1", restaurant_name: "Test Kitchen", version: 4, items: [], total_inr: 0, eta_minutes: 25 };
const preview = {
  confirmation_id: "confirm-1", expires_at: new Date(Date.now() + 300_000).toISOString(), restaurant_id: "rest-1",
  restaurant_name: "Test Kitchen", city: "Delhi", address: "12 Test Road", items: [], total_inr: 2501,
  effective_budget_inr: 3000, eta_minutes: 25, requires_high_value_ack: true,
};
const placedOrder = {
  id: "order-1", status: "PLACED", restaurant_id: "rest-1", total_inr: 2501,
  order_budget_inr: 3000, city: "Delhi", address: "12 Test Road",
  placed_at: "2026-01-01T12:00:00Z", next_transition_at: "2026-01-01T12:00:30Z", eta_minutes: 25,
  items: [], events: [{ sequence: 1, from_status: null, to_status: "PLACED", created_at: "2026-01-01T12:00:00Z", actor: "user", reason: null }],
};

function providerFor(actions, seen = []) {
  let index = 0;
  return {
    seen,
    async stream(input, onText) {
      seen.push(structuredClone(input));
      const action = actions[index++];
      if (!action) throw new Error("Unexpected model request");
      if (action.text) onText(action.text);
      const functionCalls = action.functionCalls ?? [];
      const outputItems = action.outputItems ?? [
        ...functionCalls.map((call) => ({ type: "function_call", call_id: call.callId, name: call.name, arguments: call.arguments })),
        ...(action.text ? [{ type: "message", role: "assistant", content: [{ type: "output_text", text: action.text }] }] : []),
      ];
      return { outputItems, functionCalls };
    },
  };
}

function dependencies({ provider, calls = [], resultFor = () => ({ structuredContent: cart }), store = new ConversationStore() }) {
  return {
    store,
    provider,
    loadProfile: async () => profile,
    createMcp: () => ({
      async discover() { return definitions; },
      async callTool(tool, args, timeoutMs) { calls.push({ name: tool.name, args, timeoutMs }); return resultFor(tool.name, args); },
      async close() {},
    }),
    calls,
  };
}

async function run(input, deps) {
  const events = [];
  await runGenieTurn({ token: input.token ?? "test-user-token", turnId: input.turnId, message: input.message, conversationId: input.conversationId, emit: (event) => events.push(event) }, deps);
  return events;
}

test("discovers exactly the approved commerce tool names and maps MCP JSON schemas", async () => {
  assert.deepEqual(definitions.filter((tool) => isCommerceToolName(tool.name)).map((tool) => tool.name), [...ALLOWED_TOOL_NAMES]);
  assert.equal(isCommerceToolName("delete_database"), false);
  const mapped = definitions.map(toResponseTool);
  assert.deepEqual(mapped.map((tool) => tool.name), [...ALLOWED_TOOL_NAMES]);
  assert.equal(mapped[0].parameters.type, "object");
  const valid = await validateToolArguments(definitions[3], {});
  assert.equal(valid.valid, true);
  const invalid = await validateToolArguments(definitions[2], { dish_id: "dish-1", quantity: -1 });
  assert.equal(invalid.valid, false);
  const modelAdd = mapped[2].parameters;
  assert.deepEqual(Object.keys(modelAdd.properties).sort(), ["dish_id", "quantity"]);
  const nullableBudgetTool = { name: "preview_order", inputSchema: schema({ order_budget_inr: { anyOf: [{ type: "integer", minimum: 0 }, { type: "null" }], default: null } }) };
  assert.equal((await validateToolArguments(nullableBudgetTool, {})).valid, true);
  assert.equal((await validateToolArguments(nullableBudgetTool, { order_budget_inr: 2001 })).valid, true);
  const uuidTool = { name: "place_order", inputSchema: schema({ confirmation_id: { type: "string", format: "uuid" }, acknowledge_high_value: { type: "boolean", default: false } }, ["confirmation_id"]) };
  assert.equal((await validateToolArguments(uuidTool, { confirmation_id: "b0fca588-dc25-4c26-9d47-cf4816f0f582", acknowledge_high_value: false })).valid, true);
});

test("forwards only the bearer Authorization header to MCP transport", () => {
  assert.deepEqual(mcpAuthorizationHeaders("test-user-token"), { Authorization: "Bearer test-user-token" });
});

test("collects Responses text deltas, output items, and function calls from completion events", async () => {
  const functionCall = { type: "function_call", call_id: "call-1", name: "search_restaurants", arguments: "{\"city\":\"Delhi\"}" };
  async function* events() {
    yield { type: "response.output_text.delta", delta: "Searching now." };
    yield { type: "response.completed", response: { id: "resp-1", status: "completed", output: [functionCall] } };
  }
  const deltas = [];
  const result = await collectResponsesStream(events(), (text) => deltas.push(text));
  assert.deepEqual(deltas, ["Searching now."]);
  assert.deepEqual(result, { outputItems: [functionCall], functionCalls: [{ callId: "call-1", name: "search_restaurants", arguments: "{\"city\":\"Delhi\"}" }] });
});

test("uses only the approved Groq endpoint and model with medium reasoning and no SDK retries", () => {
  const settings = resolveGroqProviderSettings({ GROQ_API_KEY: "test-groq-key" });
  assert.equal(settings.model, "openai/gpt-oss-120b");
  assert.equal(settings.baseURL, "https://api.groq.com/openai/v1");
  assert.equal(settings.configurationValid, true);
  assert.deepEqual(groqClientOptions(settings), {
    apiKey: "test-groq-key", baseURL: "https://api.groq.com/openai/v1", timeout: 60_000, maxRetries: 0,
  });
  const publicStatus = getGroqProviderStatus({ GROQ_API_KEY: "test-groq-key" });
  assert.equal(JSON.stringify(publicStatus).includes("test-groq-key"), false);
  assert.equal(resolveGroqProviderSettings({}), null);
  assert.deepEqual(getGroqProviderStatus({ GROQ_MODEL: "another-model" }), {
    provider: "GroqCloud", providerConfigured: false, configurationValid: false,
    model: "another-model", reasoningEffort: "medium",
  });
});

test("builds stateless streaming Responses requests with full history and only discovered Twiggy tools", () => {
  const input = {
    instructions: "Use supplied tools.",
    input: [{ role: "user", content: "Find dinner" }],
    tools: definitions.map(toResponseTool),
  };
  const request = buildGroqResponseRequest("openai/gpt-oss-120b", input);
  assert.equal(request.model, "openai/gpt-oss-120b");
  assert.equal(request.stream, true);
  assert.deepEqual(request.reasoning, { effort: "medium" });
  assert.equal(request.tool_choice, "auto");
  assert.equal(request.parallel_tool_calls, false);
  assert.equal(request.tools.length, 8);
  assert.equal("previous_response_id" in request, false);
  assert.equal("store" in request, false);
});

test("removes restaurant description text recursively before model or UI use", () => {
  assert.deepEqual(removeUntrustedDescriptions({ restaurant: { name: "Cafe", description: "untrusted", restaurant_description: "also hidden" }, menu: [{ short_description: "hidden", name: "Dish" }] }), { restaurant: { name: "Cafe" }, menu: [{ name: "Dish" }] });
  assert.deepEqual(removeUntrustedDescriptions([{ type: "text", text: "{\"name\":\"Dish\",\"description\":\"hidden\"}" }]), [{ type: "text", text: "{\"name\":\"Dish\"}" }]);
  assert.match(removeUntrustedDescriptions([{ type: "text", text: "untrusted free text" }])[0].text, /withheld/u);
});

test("streams tool activity and authoritative cart response, preserves profile constraints, and replays a completed turn without a second call", async () => {
  const provider = providerFor([
    { functionCalls: [{ callId: "call-cart", name: "view_cart", arguments: "{}" }] },
    { text: "Your cart is empty." },
  ]);
  const deps = dependencies({ provider });
  const events = await run({ turnId: "turn-1", message: "Show my cart" }, deps);
  const conversationId = events.find((event) => event.type === "conversation").conversationId;
  assert.ok(events.some((event) => event.type === "tool_started" && event.toolName === "view_cart"));
  assert.ok(events.some((event) => event.type === "cart_updated" && event.cart.total_inr === 0));
  assert.ok(events.some((event) => event.type === "assistant_delta" && event.text === "Your cart is empty."));
  assert.equal(deps.calls.length, 1);
  assert.equal(deps.calls[0].timeoutMs, 20_000);
  assert.deepEqual(provider.seen[0].input, [{ role: "user", content: "Show my cart" }]);
  assert.deepEqual(provider.seen[1].input.slice(0, 3), [
    { role: "user", content: "Show my cart" },
    { type: "function_call", call_id: "call-cart", name: "view_cart", arguments: "{}" },
    { type: "function_call_output", call_id: "call-cart", output: JSON.stringify({ isError: false, result: cart }) },
  ]);
  assert.equal("previousResponseId" in provider.seen[0], false);
  assert.match(provider.seen[0].instructions, /city=Delhi; diet=veg; allergens=\["peanuts"\]; default INR budget=1500/u);
  assert.equal(JSON.stringify(provider.seen).includes("test-user-token"), false);
  assert.equal(JSON.stringify(provider.seen).includes("12 Test Road"), false);
  const replay = await run({ turnId: "turn-1", conversationId, message: "Show my cart" }, deps);
  assert.equal(deps.calls.length, 1);
  assert.ok(replay.some((event) => event.type === "cart_updated"));

  deps.provider = providerFor([{ text: "Your cart is still empty." }]);
  await run({ turnId: "turn-2", conversationId, message: "Anything else?" }, deps);
  assert.deepEqual(deps.provider.seen[0].input.slice(-1), [{ role: "user", content: "Anything else?" }]);
  assert.ok(deps.provider.seen[0].input.length > 4);
});

test("requires a fresh preview and exact second acknowledgement before high-value placement", async () => {
  const highValuePreview = { ...preview, total_inr: 2001 };
  const provider = providerFor([
    { functionCalls: [{ callId: "preview-call", name: "preview_order", arguments: "{}" }] },
    { text: "Please review this preview." },
  ]);
  const calls = [];
  const deps = dependencies({ provider, calls, resultFor: (name) => name === "preview_order" ? { structuredContent: highValuePreview } : { structuredContent: { ...placedOrder, total_inr: 2001 } } });
  const first = await run({ turnId: "turn-preview", message: "Preview my order" }, deps);
  const conversationId = first.find((event) => event.type === "conversation").conversationId;
  assert.ok(first.some((event) => event.type === "preview_ready"));
  deps.provider = null;
  const approval = await run({ turnId: "turn-approve", conversationId, message: "yes" }, deps);
  assert.ok(approval.some((event) => event.type === "confirmation_required" && event.stage === "high_value"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
  const secondYes = await run({ turnId: "turn-second-yes", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(secondYes.some((event) => event.type === "confirmation_required" && event.stage === "high_value"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
  const wrongAmount = await run({ turnId: "turn-wrong-amount", conversationId, message: "I acknowledge ₹2,000" }, deps);
  assert.equal(wrongAmount.some((event) => event.type === "order_completed"), false);
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
  const acknowledged = await run({ turnId: "turn-ack", conversationId, message: "I acknowledge ₹2,001" }, deps);
  assert.ok(acknowledged.some((event) => event.type === "order_completed" && event.order.id === "order-1"));
  const place = calls.find((call) => call.name === "place_order");
  assert.equal(place.args.acknowledge_high_value, true);
});

test("confirmation parsing fails closed on expiry and requires a separate exact amount acknowledgement", () => {
  const pending = { confirmationId: "id", expiresAt: new Date(Date.now() + 10_000).toISOString(), totalInr: 2001, stage: "order" };
  assert.equal(decideConfirmation(pending, "yes").kind, "request_high_value_ack");
  assert.equal(decideConfirmation({ ...pending, stage: "high_value" }, "I acknowledge ₹2,000").kind, "invalid_high_value_ack");
  assert.equal(decideConfirmation({ ...pending, stage: "high_value" }, "I acknowledge ₹2,001").kind, "place_order");
  assert.equal(decideConfirmation({ ...pending, stage: "high_value" }, "I acknowledge ₹2,001 and approve ₹3,000").kind, "invalid_high_value_ack");
  assert.equal(decideConfirmation({ ...pending, expiresAt: new Date(Date.now() - 1).toISOString() }, "yes").kind, "expired");
});

test("checkout confirmations recognize exact approval, retain ambiguity, and ignore unrelated requests", () => {
  const pending = { confirmationId: "id", expiresAt: new Date(Date.now() + 10_000).toISOString(), totalInr: 2000, stage: "order" };
  assert.deepEqual(decideConfirmation(pending, "Yes, place the order"), { kind: "place_order", acknowledgeHighValue: false });
  assert.deepEqual(decideConfirmation(pending, " YES, PLACE THE ORDER "), { kind: "place_order", acknowledgeHighValue: false });
  for (const phrase of ["yes", "yes please", "yep", "yeah", "go ahead", "confirm", "place it"]) {
    assert.equal(decideConfirmation(pending, phrase).kind, "place_order", phrase);
  }
  for (const phrase of ["no", "No, thanks", "No, I changed my mind", "don't place it", "cancel"]) {
    assert.equal(decideConfirmation(pending, phrase).kind, "declined", phrase);
  }
  for (const phrase of ["okay", "maybe", "no idea", "I don't know", "yes, but make it cheaper", "do it"]) {
    assert.equal(decideConfirmation(pending, phrase).kind, "clarify", phrase);
  }
  assert.equal(decideConfirmation(pending, "Find a cheaper restaurant").kind, "continue");
  assert.equal(decideConfirmation(pending, "I acknowledge ₹2,000, but do not place it").kind, "clarify");
});

test("checkout confirmation places ₹2,000 directly without Groq and refreshes the cart through MCP", async () => {
  const lowValuePreview = { ...preview, total_inr: 2000, requires_high_value_ack: false };
  const calls = [];
  const deps = dependencies({
    provider: providerFor([{ functionCalls: [{ callId: "preview-low", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]),
    calls,
    resultFor: (name) => name === "preview_order" ? { structuredContent: lowValuePreview } : name === "place_order" ? { structuredContent: { ...placedOrder, total_inr: 2000 } } : { structuredContent: { ...cart, items: [], total_inr: 0 } },
  });
  const ready = await run({ turnId: "checkout-preview-2000", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  deps.provider = null;
  const confirmed = await run({ turnId: "checkout-confirm-2000", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(confirmed.some((event) => event.type === "order_completed" && event.order.total_inr === 2000));
  assert.deepEqual(calls.filter((call) => call.name === "place_order").map((call) => call.args), [
    { confirmation_id: lowValuePreview.confirmation_id, acknowledge_high_value: false },
  ]);
  assert.ok(calls.some((call) => call.name === "view_cart"));
  assert.ok(confirmed.some((event) => event.type === "cart_updated" && event.cart.total_inr === 0));
  assert.ok(confirmed.some((event) => event.type === "tool_completed" && event.toolName === "view_cart"));
  const replay = await run({ turnId: "checkout-confirm-2000", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(replay.some((event) => event.type === "order_completed"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 1);
});

test("preview confirmation submits directly to the authenticated Genie chat route", async () => {
  const originalFetch = globalThis.fetch;
  let requestUrl;
  let requestInit;
  globalThis.fetch = async (url, init) => {
    requestUrl = url;
    requestInit = init;
    return new Response(null, { status: 200 });
  };
  try {
    await postGenieTurn("session-token", { conversationId: "conversation-1", turnId: "confirm-button-turn", message: "Yes, place the order" });
  } finally {
    globalThis.fetch = originalFetch;
  }
  assert.equal(requestUrl, "/api/genie/chat");
  assert.equal(requestInit.method, "POST");
  assert.equal(requestInit.headers.Authorization, "Bearer session-token");
  assert.deepEqual(JSON.parse(requestInit.body), { conversationId: "conversation-1", turnId: "confirm-button-turn", message: "Yes, place the order" });
});

test("ambiguous confirmation keeps its preview while a new request cannot authorize that preview", async () => {
  const calls = [];
  const provider = providerFor([{ functionCalls: [{ callId: "preview-ambiguous", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]);
  const deps = dependencies({ provider, calls, resultFor: (name) => name === "preview_order" ? { structuredContent: { ...preview, total_inr: 2000, requires_high_value_ack: false } } : { structuredContent: placedOrder } });
  const ready = await run({ turnId: "ambiguous-preview", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  deps.provider = null;
  const maybe = await run({ turnId: "ambiguous-maybe", conversationId, message: "maybe" }, deps);
  assert.ok(maybe.some((event) => event.type === "confirmation_required" && event.stage === "order"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
  const unrelated = await run({ turnId: "unrelated-request", conversationId, message: "Find a cheaper restaurant" }, deps);
  assert.ok(unrelated.some((event) => event.type === "preview_cleared"));
  assert.ok(unrelated.some((event) => event.type === "error" && event.code === "PROVIDER_NOT_CONFIGURED"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
});

test("a pending preview is inaccessible to another authenticated user", async () => {
  const calls = [];
  const deps = dependencies({
    provider: providerFor([{ functionCalls: [{ callId: "preview-owner", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]),
    calls,
    resultFor: (name) => name === "preview_order" ? { structuredContent: { ...preview, total_inr: 2000, requires_high_value_ack: false } } : { structuredContent: placedOrder },
  });
  const ready = await run({ turnId: "owner-preview", token: "owner-a-token", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  deps.provider = null;
  const foreign = await run({ turnId: "foreign-confirm", token: "owner-b-token", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(foreign.some((event) => event.type === "error" && event.code === "CONVERSATION_NOT_FOUND"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
});

test("expired previews are cleared and cannot be placed", async () => {
  const calls = [];
  const expiredPreview = { ...preview, total_inr: 2000, requires_high_value_ack: false, expires_at: new Date(Date.now() - 1000).toISOString() };
  const deps = dependencies({
    provider: providerFor([{ functionCalls: [{ callId: "preview-expired", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]),
    calls,
    resultFor: (name) => name === "preview_order" ? { structuredContent: expiredPreview } : { structuredContent: placedOrder },
  });
  const ready = await run({ turnId: "expired-preview", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  deps.provider = null;
  const confirmation = await run({ turnId: "confirm-expired", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(confirmation.some((event) => event.type === "error" && event.code === "PREVIEW_EXPIRED"));
  assert.ok(confirmation.some((event) => event.type === "preview_cleared"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 0);
});

test("a consumed confirmation is surfaced and its preview cannot be replayed", async () => {
  const calls = [];
  const deps = dependencies({
    provider: providerFor([{ functionCalls: [{ callId: "preview-consumed", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]),
    calls,
    resultFor: (name) => name === "preview_order"
      ? { structuredContent: { ...preview, total_inr: 2000, requires_high_value_ack: false } }
      : { isError: true, content: [{ text: "CONFIRMATION_USED: This preview was already placed." }] },
  });
  const ready = await run({ turnId: "consumed-preview", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  deps.provider = null;
  const confirmation = await run({ turnId: "confirm-consumed", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(confirmation.some((event) => event.type === "tool_refused" && event.code === "CONFIRMATION_USED"));
  assert.ok(confirmation.some((event) => event.type === "preview_cleared"));
  assert.equal(confirmation.some((event) => event.type === "order_completed"), false);
  assert.equal(calls.filter((call) => call.name === "place_order").length, 1);
});

test("uncertain MCP placement is never retried", async () => {
  const calls = [];
  const deps = dependencies({
    provider: providerFor([{ functionCalls: [{ callId: "preview-uncertain", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]),
    calls,
    resultFor: (name) => name === "preview_order" ? { structuredContent: { ...preview, total_inr: 2000, requires_high_value_ack: false } } : { structuredContent: placedOrder },
  });
  const ready = await run({ turnId: "preview-uncertain", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  deps.provider = null;
  deps.createMcp = () => ({
    async discover() { return definitions; },
    async callTool(tool) {
      calls.push({ name: tool.name });
      if (tool.name === "place_order") throw new Error("simulated timeout after request send");
      return { structuredContent: cart };
    },
    async close() {},
  });
  const unknown = await run({ turnId: "confirm-uncertain", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(unknown.some((event) => event.type === "error" && event.code === "TOOL_OUTCOME_UNKNOWN"));
  const repeated = await run({ turnId: "confirm-uncertain", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(repeated.some((event) => event.type === "error" && event.code === "TURN_OUTCOME_UNKNOWN"));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 1);
});

test("a live cart refresh failure does not erase confirmed order success or retry placement", async () => {
  const lowValuePreview = { ...preview, total_inr: 2000, requires_high_value_ack: false };
  const calls = [];
  const deps = dependencies({
    provider: providerFor([{ functionCalls: [{ callId: "preview-refresh-fail", name: "preview_order", arguments: "{}" }] }, { text: "Preview ready." }]),
    calls,
    resultFor: (name) => name === "preview_order" ? { structuredContent: lowValuePreview } : { structuredContent: { ...placedOrder, total_inr: 2000 } },
  });
  const ready = await run({ turnId: "preview-refresh-fail", message: "Preview my order" }, deps);
  const conversationId = ready.find((event) => event.type === "conversation").conversationId;
  const regularCreateMcp = deps.createMcp;
  deps.createMcp = (token) => {
    const mcp = regularCreateMcp(token);
    const original = mcp.callTool;
    mcp.callTool = async (tool, args, timeoutMs, signal) => {
      if (tool.name === "view_cart") throw new Error("simulated unavailable cart read");
      return original(tool, args, timeoutMs, signal);
    };
    return mcp;
  };
  deps.provider = null;
  const confirmed = await run({ turnId: "confirm-refresh-fail", conversationId, message: "Yes, place the order" }, deps);
  assert.ok(confirmed.some((event) => event.type === "order_completed"));
  assert.ok(confirmed.some((event) => event.type === "tool_refused" && event.code === "CART_REFRESH_FAILED"));
  assert.ok(confirmed.some((event) => event.type === "assistant_notice" && /order was placed/u.test(event.message)));
  assert.equal(calls.filter((call) => call.name === "place_order").length, 1);
});

test("receipt preview restaurant appears only when it matches the returned order", () => {
  const line = { dish_id: "dish-1", name: "Mild bowl", quantity: 2, unit_price_inr: 400, line_total_inr: 800, food_classification: "veg", contains_egg: false, allergens: [] };
  const receiptOrder = { ...placedOrder, total_inr: 800, items: [line] };
  const matchingPreview = { ...preview, total_inr: 800, items: [line], eta_minutes: 30, restaurant_name: "Test Kitchen" };
  assert.deepEqual(matchingPlacedPreviewDetails(receiptOrder, matchingPreview), { restaurantName: "Test Kitchen" });
  assert.equal(matchingPlacedPreviewDetails(receiptOrder, { ...matchingPreview, total_inr: 801 }), null);
  assert.equal(matchingPlacedPreviewDetails(receiptOrder, { ...matchingPreview, restaurant_id: "other-restaurant" }), null);
});

test("order receipt uses serialized line totals and never renders malformed prices", () => {
  assert.equal(formatOrderLineTotal(538), "₹538");
  for (const value of [undefined, null, Number.NaN, "538", -1, Number.POSITIVE_INFINITY]) {
    assert.equal(formatOrderLineTotal(value), "Price unavailable");
  }
});

test("order ETA display handles missing ETA, status labels, Kolkata timezone, and midnight", () => {
  const order = { status: "PLACED", placed_at: "2026-01-01T17:30:00Z", eta_minutes: 120 };
  const display = orderEtaDisplay(order);
  assert.equal(display.unavailable, false);
  assert.equal(display.label, "Estimated delivery");
  assert.equal(display.etaMinutes, 120);
  const parts = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", hour: "numeric", hourCycle: "h23" }).formatToParts(display.expectedArrival);
  assert.equal(parts.find((part) => part.type === "day")?.value, "2");
  assert.equal(parts.find((part) => part.type === "hour")?.value, "01");
  assert.equal(orderEtaDisplay({ ...order, status: "CANCELLED" }).expectedArrival, null);
  assert.equal(orderEtaDisplay({ ...order, status: "DELIVERED" }).label, "Original estimate");
  assert.equal(orderEtaDisplay({ ...order, eta_minutes: null }).unavailable, true);
});

test("recognizes explicit cart quantity, removal, and replacement language without guessing", () => {
  assert.deepEqual(parseCartIntent("Make that two instead of one."), {
    kind: "set_quantity", itemName: null, quantity: 2,
  });
  assert.deepEqual(parseCartIntent("Remove the quinoa bowl"), { kind: "remove", itemName: "quinoa bowl" });
  assert.deepEqual(parseCartIntent("Replace quinoa bowl with paneer rice"), {
    kind: "replace", oldName: "quinoa bowl", newName: "paneer rice",
  });
  assert.equal(parseCartIntent("Make it better"), null);
  assert.equal(parseCartIntent("Add something tasty"), null);
});

test("applies an exact cart quantity through MCP and refreshes the authoritative cart", async () => {
  const liveCart = {
    ...cart,
    restaurant_name: "Test Kitchen",
    items: [{ dish_id: "dish-1", name: "Quinoa bowl", quantity: 1, unit_price_inr: 200, line_total_inr: 200 }],
    total_inr: 200,
  };
  const calls = [];
  const deps = dependencies({
    provider: null,
    calls,
    resultFor: (name, args) => {
      if (name === "view_cart") return { structuredContent: structuredClone(liveCart) };
      if (name === "add_to_cart") {
        Object.assign(liveCart.items[0], { quantity: args.quantity, line_total_inr: args.quantity * 200 });
        liveCart.total_inr = args.quantity * 200;
        liveCart.version += 1;
        return { structuredContent: structuredClone(liveCart) };
      }
      return { structuredContent: cart };
    },
  });
  const events = await run({ turnId: "cart-set-quantity", message: "Make that two instead of one" }, deps);
  const mutation = calls.find((call) => call.name === "add_to_cart");
  assert.deepEqual(mutation.args, {
    dish_id: "dish-1", quantity: 2, mode: "set", expected_cart_version: 4,
  });
  assert.equal(calls.filter((call) => call.name === "view_cart").length, 2);
  assert.ok(events.some((event) => event.type === "cart_updated" && event.cart.items[0].quantity === 2));
});

test("removes the requested cart line and replaces a named line only with an exact menu match", async () => {
  const liveCart = {
    ...cart,
    restaurant_name: "Test Kitchen",
    items: [{ dish_id: "quinoa", name: "Quinoa bowl", quantity: 1, unit_price_inr: 200, line_total_inr: 200 }],
    total_inr: 200,
  };
  const calls = [];
  const deps = dependencies({
    provider: null,
    calls,
    resultFor: (name, args) => {
      if (name === "view_cart") return { structuredContent: structuredClone(liveCart) };
      if (name === "get_menu") return { structuredContent: { restaurant_name: "Test Kitchen", dishes: [{ id: "paneer", name: "Paneer rice" }] } };
      if (name === "add_to_cart") {
        if (args.mode === "set") liveCart.items = [];
        else liveCart.items = [{ dish_id: args.dish_id, name: "Paneer rice", quantity: args.quantity, unit_price_inr: 300, line_total_inr: args.quantity * 300 }];
        liveCart.total_inr = liveCart.items.reduce((sum, item) => sum + item.line_total_inr, 0);
        liveCart.version += 1;
        return { structuredContent: structuredClone(liveCart) };
      }
      return { structuredContent: cart };
    },
  });
  const removed = await run({ turnId: "cart-remove-line", message: "Remove the quinoa bowl" }, deps);
  assert.deepEqual(calls.find((call) => call.name === "add_to_cart").args, {
    dish_id: "quinoa", quantity: 0, mode: "set", expected_cart_version: 4,
  });
  assert.ok(removed.some((event) => event.type === "cart_updated" && event.cart.items.length === 0));

  liveCart.items = [{ dish_id: "quinoa", name: "Quinoa bowl", quantity: 1, unit_price_inr: 200, line_total_inr: 200 }];
  liveCart.total_inr = 200;
  const replaced = await run({ turnId: "cart-replace-line", message: "Replace quinoa bowl with paneer rice" }, deps);
  assert.deepEqual(calls.filter((call) => call.name === "add_to_cart").at(-1).args, {
    dish_id: "paneer", quantity: 1, mode: "add", replace_dish_id: "quinoa", expected_cart_version: 5,
  });
  assert.ok(replaced.some((event) => event.type === "cart_updated" && event.cart.items[0].dish_id === "paneer"));
});

test("restaurant mismatch stops model tools and asks before switching without changing the old cart", async () => {
  const provider = providerFor([
    { functionCalls: [{ callId: "cross-restaurant-add", name: "add_to_cart", arguments: "{\"dish_id\":\"new-dish\",\"quantity\":1}" }] },
  ]);
  const calls = [];
  const oldCart = { ...cart, restaurant_name: "Old Kitchen", items: [{ dish_id: "old-dish", name: "Old bowl", quantity: 1, unit_price_inr: 100 }], total_inr: 100 };
  const deps = dependencies({ provider, calls });
  deps.createMcp = () => ({
    async discover() { return definitions; },
    async callTool(tool, args) {
      calls.push({ name: tool.name, args });
      if (tool.name === "add_to_cart") return { isError: true, content: [{ text: "CART_RESTAURANT_MISMATCH: Ask the customer before replacing the cart. Requested restaurant: New Kitchen" }] };
      if (tool.name === "view_cart") return { structuredContent: oldCart };
      return { structuredContent: cart };
    },
    async close() {},
  });
  const events = await run({ turnId: "cross-restaurant-mismatch", message: "Add rice plate" }, deps);
  assert.equal(provider.seen.length, 1);
  assert.deepEqual(calls.map((call) => call.name), ["add_to_cart", "view_cart"]);
  assert.ok(events.some((event) => event.type === "assistant_notice" && event.message.includes("Old Kitchen") && event.message.includes("New Kitchen")));
  assert.ok(events.some((event) => event.type === "cart_updated" && event.cart.restaurant_name === "Old Kitchen"));
  assert.equal(calls.some((call) => ["preview_order", "place_order"].includes(call.name)), false);
});

test("cart-switch confirmation is deterministic, version-bound, and cannot place an order", async () => {
  const provider = providerFor([
    { functionCalls: [{ callId: "switch-mismatch", name: "add_to_cart", arguments: "{\"dish_id\":\"new-dish\",\"quantity\":1}" }] },
    { functionCalls: [{ callId: "switch-mismatch-again", name: "add_to_cart", arguments: "{\"dish_id\":\"new-dish\",\"quantity\":1}" }] },
  ]);
  const calls = [];
  let liveCart = { ...cart, restaurant_name: "Old Kitchen", items: [{ dish_id: "old-dish", name: "Old bowl", quantity: 1, unit_price_inr: 100 }], total_inr: 100 };
  const deps = dependencies({ provider, calls });
  deps.createMcp = () => ({
    async discover() { return definitions; },
    async callTool(tool, args) {
      calls.push({ name: tool.name, args });
      if (tool.name === "add_to_cart" && args.switch_restaurant) {
        liveCart = { ...cart, restaurant_id: "rest-new", restaurant_name: "New Kitchen", version: 5, items: [{ dish_id: "new-dish", name: "Rice plate", quantity: 1, unit_price_inr: 300 }], total_inr: 300 };
        return { structuredContent: liveCart };
      }
      if (tool.name === "add_to_cart") return { isError: true, content: [{ text: "CART_RESTAURANT_MISMATCH: Ask the customer before replacing the cart. Requested restaurant: New Kitchen" }] };
      if (tool.name === "view_cart") return { structuredContent: liveCart };
      return { structuredContent: cart };
    },
    async close() {},
  });
  const first = await run({ turnId: "switch-request", message: "Add rice plate" }, deps);
  const conversationId = first.find((event) => event.type === "conversation").conversationId;
  const callsBeforeApproval = calls.length;
  const declined = await run({ turnId: "switch-no", conversationId, message: "No" }, deps);
  assert.ok(declined.some((event) => event.type === "assistant_notice" && event.message.includes("existing cart unchanged")));
  assert.equal(calls.length, callsBeforeApproval);

  const second = await run({ turnId: "switch-request-again", conversationId, message: "Add rice plate" }, deps);
  assert.ok(second.some((event) => event.type === "assistant_notice" && event.message.includes("New Kitchen")));
  const beforeAmbiguous = calls.length;
  const unclear = await run({ turnId: "switch-unclear", conversationId, message: "Maybe later" }, deps);
  assert.ok(unclear.some((event) => event.type === "assistant_notice" && event.message.includes("Please answer yes or no")));
  assert.equal(calls.length, beforeAmbiguous);

  const confirmed = await run({ turnId: "switch-yes", conversationId, message: "Yes" }, deps);
  const switchCall = calls.find((call) => call.name === "add_to_cart" && call.args.switch_restaurant);
  assert.deepEqual(switchCall.args, {
    dish_id: "new-dish", quantity: 1, mode: "add", switch_restaurant: true, expected_cart_version: 4,
  });
  assert.ok(confirmed.some((event) => event.type === "cart_updated" && event.cart.restaurant_name === "New Kitchen"));
  assert.equal(calls.some((call) => call.name === "place_order"), false);
  assert.equal(provider.seen.length, 2);
});

test("uses an order budget only when the customer states it explicitly", async () => {
  assert.equal(parseExplicitOrderBudget("Keep this order under ₹2,000"), 2000);
  assert.equal(parseExplicitOrderBudget("Find dinner in Delhi"), null);
  const provider = providerFor([{ functionCalls: [{ callId: "budget-call", name: "preview_order", arguments: "{\"order_budget_inr\":2000}" }] }, { text: "Preview ready." }]);
  const deps = dependencies({ provider });
  const events = await run({ turnId: "turn-budget", message: "I want this order under ₹2,000" }, deps);
  assert.ok(events.some((event) => event.type === "tool_started" && event.toolName === "preview_order"));
  assert.equal(deps.calls[0].args.order_budget_inr, 2000);

  const inventedProvider = providerFor([{ functionCalls: [{ callId: "invented-budget", name: "preview_order", arguments: "{\"order_budget_inr\":2000}" }] }, { text: "I will use your profile budget." }]);
  const invented = dependencies({ provider: inventedProvider });
  const refused = await run({ turnId: "turn-invented-budget", message: "Find dinner" }, invented);
  assert.ok(refused.some((event) => event.type === "tool_refused" && event.code === "ORDER_BUDGET_NOT_STATED"));
  assert.equal(invented.calls.length, 0);
});

test("refuses model-generated place_order calls without an explicit user confirmation", async () => {
  const provider = providerFor([
    { functionCalls: [{ callId: "model-place", name: "place_order", arguments: "{\"confirmation_id\":\"fake\"}" }] },
    { text: "I need a current preview and your confirmation first." },
  ]);
  const deps = dependencies({ provider });
  const events = await run({ turnId: "turn-model-place", message: "Place it" }, deps);
  assert.ok(events.some((event) => event.type === "tool_refused" && event.code === "CONFIRMATION_REQUIRED"));
  assert.equal(deps.calls.some((call) => call.name === "place_order"), false);
});

test("renders tracking as an order status result, not as a new placement", async () => {
  const provider = providerFor([
    { functionCalls: [{ callId: "tracking-call", name: "track_order", arguments: "{\"order_id\":\"order-1\"}" }] },
    { text: "This order is placed." },
  ]);
  const deps = dependencies({ provider, resultFor: () => ({ structuredContent: placedOrder }) });
  const events = await run({ turnId: "turn-track", message: "Track order-1" }, deps);
  assert.ok(events.some((event) => event.type === "order_tracked" && event.order.id === "order-1"));
  assert.equal(events.some((event) => event.type === "order_completed"), false);
});

test("conversation and pending turn state are bound to the authenticated token owner", () => {
  const store = new ConversationStore();
  const first = store.getConversation("owner-a");
  assert.throws(() => store.getConversation("owner-b", first.conversation.id), /CONVERSATION_OWNERSHIP/u);
  const turn = store.startTurn(first.conversation, "same-turn");
  assert.equal(turn.status, "started");
  store.markToolStarted(first.conversation.id, "same-turn");
  store.finishTurn(first.conversation, "same-turn", true);
  assert.equal(store.startTurn(first.conversation, "same-turn").status, "uncertain");
});

test("an MCP timeout is marked uncertain and is not replayed", async () => {
  const provider = providerFor([{ functionCalls: [{ callId: "slow", name: "add_to_cart", arguments: "{\"dish_id\":\"dish-1\",\"quantity\":1}" }] }]);
  const deps = dependencies({ provider });
  let addCalls = 0;
  let cartReads = 0;
  deps.createMcp = () => ({
    async discover() { return definitions; },
    async callTool(tool) {
      if (tool.name === "add_to_cart") addCalls += 1;
      if (tool.name === "view_cart") cartReads += 1;
      throw new Error("timeout");
    },
    async close() {},
  });
  const events = await run({ turnId: "turn-timeout", message: "Add one" }, deps);
  const conversationId = events.find((event) => event.type === "conversation").conversationId;
  assert.ok(events.some((event) => event.type === "tool_refused" && event.code === "CART_REFRESH_FAILED"));
  assert.ok(events.some((event) => event.type === "assistant_notice" && event.message.includes("did not retry it")));
  assert.equal(addCalls, 1);
  assert.equal(cartReads, 1);
  const repeat = await run({ turnId: "turn-timeout", conversationId, message: "Add one" }, deps);
  assert.ok(repeat.some((event) => event.type === "error" && event.code === "TURN_OUTCOME_UNKNOWN"));
  assert.equal(addCalls, 1);
});

test("asks for clarification before a cart mutation when the provider marks a request ambiguous", async () => {
  const provider = providerFor([{ text: "Which restaurant and dish did you mean?" }]);
  const deps = dependencies({ provider });
  const events = await run({ turnId: "turn-ambiguous", message: "Add that dish" }, deps);
  assert.match(provider.seen[0].instructions, /Ask one concise clarifying question before a cart mutation/u);
  assert.ok(events.some((event) => event.type === "assistant_delta" && event.text.includes("Which restaurant")));
  assert.equal(deps.calls.length, 0);
});

test("provider failure is visible and does not fabricate a tool result", async () => {
  const provider = { async stream() { throw new Error("provider failed"); } };
  const deps = dependencies({ provider });
  const events = await run({ turnId: "turn-provider-fail", message: "Find dinner" }, deps);
  assert.ok(events.some((event) => event.type === "error" && event.code === "GENIE_REQUEST_FAILED"));
  assert.equal(deps.calls.length, 0);
});

test("maps Groq quota and authentication failures to safe messages without retry or paid fallback", () => {
  const limited = classifyGroqFailure({ status: 429, message: "sensitive provider response" });
  assert.equal(limited.code, "PROVIDER_RATE_LIMITED");
  assert.match(limited.message, /quota or rate limit is exhausted/u);
  assert.match(limited.message, /will not retry or use a paid fallback/u);
  assert.equal(limited.message.includes("sensitive provider response"), false);
  const invalidKey = classifyGroqFailure({ status: 401 });
  assert.equal(invalidKey.code, "PROVIDER_AUTH_FAILED");
  assert.match(invalidKey.message, /Check the private Groq configuration/u);
});

test("enforces the per-turn tool call ceiling", async () => {
  const actions = Array.from({ length: 9 }, (_, index) => ({ functionCalls: [{ callId: `call-${index}`, name: "view_cart", arguments: "{}" }] }));
  const deps = dependencies({ provider: providerFor(actions) });
  const events = await run({ turnId: "turn-limit", message: "Keep checking" }, deps);
  assert.equal(deps.calls.length, 8);
  assert.ok(events.some((event) => event.type === "assistant_notice" && event.message.includes("tool-call limit")));
});

test("parses incremental and final SSE frames, including a UTF-8 character split between chunks", async () => {
  const encoder = new TextEncoder();
  const frame = `data: ${JSON.stringify({ type: "assistant_delta", text: "café" })}\n\ndata: ${JSON.stringify({ type: "done" })}\n\n`;
  const bytes = encoder.encode(frame);
  const split = bytes.findIndex((byte, index) => byte === 0xc3 && bytes[index + 1] === 0xa9) + 1;
  const body = new ReadableStream({ start(controller) { controller.enqueue(bytes.slice(0, split)); controller.enqueue(bytes.slice(split)); controller.close(); } });
  const events = [];
  await consumeGenieStream(body, (event) => events.push(event));
  assert.deepEqual(events, [{ type: "assistant_delta", text: "café" }, { type: "done" }]);
});

test("surfaces an interrupted event stream instead of replaying it", async () => {
  const body = new ReadableStream({ start(controller) { controller.error(new Error("connection ended")); } });
  await assert.rejects(consumeGenieStream(body, () => {}), /connection ended/u);
});
