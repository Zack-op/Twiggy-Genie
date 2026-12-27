"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { ApiError, api } from "@/lib/api";
import { streamGenieTurn } from "@/lib/chat-client";
import { useGenie } from "@/components/genie-provider";
import type { Cart, GenieEvent, Order, OrderPreview } from "@/lib/genie/contracts";
import { formatOrderLineTotal, matchingPlacedPreviewDetails, orderEtaDisplay } from "@/lib/genie/order-summary";

interface ChatMessage { id: string; role: "user" | "assistant"; text: string; }
interface ToolActivity { id: string; name: string; status: "running" | "complete" | "refused"; detail?: string; }
interface SpeechRecognitionAlternativeLike { transcript: string; }
interface SpeechRecognitionResultLike extends ArrayLike<SpeechRecognitionAlternativeLike> { readonly isFinal: boolean; }
interface SpeechRecognitionEventLike { readonly resultIndex: number; readonly results: ArrayLike<SpeechRecognitionResultLike>; }
interface SpeechRecognitionErrorLike { readonly error: string; }
interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onstart: (() => void) | null;
  onspeechend: (() => void) | null;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorLike) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type SpeechRecognitionConstructorLike = new () => SpeechRecognitionLike;
type SpeechRecognitionWindow = Window & {
  SpeechRecognition?: SpeechRecognitionConstructorLike;
  webkitSpeechRecognition?: SpeechRecognitionConstructorLike;
};

const money = (value: number) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(value);

function CartPanel({ cart, loading, error, refresh, mobileOpen, onClose }: {
  cart: Cart | null; loading: boolean; error: string | null; refresh(): void; mobileOpen: boolean; onClose(): void;
}) {
  return <>
    {mobileOpen && <button className="drawer-scrim" aria-label="Close cart" onClick={onClose} />}
    <aside className={`cart-panel${mobileOpen ? " cart-panel-open" : ""}`} aria-label="Live cart">
      <div className="panel-heading"><div><p className="eyebrow">Your order</p><h2>Live cart</h2></div><button className="icon-button mobile-close" aria-label="Close cart" onClick={onClose}>×</button></div>
      <div className="cart-source"><span className="live-dot" /> Updated from Twiggy</div>
      {loading ? <div className="cart-loading" aria-live="polite">Refreshing cart…</div> : error ? <div className="inline-error" role="alert">{error}<button className="text-button" onClick={refresh}>Try again</button></div> : !cart || cart.items.length === 0 ? <div className="cart-empty"><span className="cart-empty-icon">⌑</span><strong>Your cart is ready when you are.</strong><p>Tell Genie what you’d like to eat and it will check the live menu.</p></div> : <>
        <div className="cart-restaurant"><span className="restaurant-avatar" aria-hidden="true">T</span><div><span>ORDERING FROM</span><strong>{cart.restaurant_name ?? "Twiggy restaurant"}</strong></div></div>
        <ul className="cart-lines">{cart.items.map((item) => <li key={item.id}><div><strong>{item.name}</strong><span>{item.quantity} × {money(item.unit_price_inr)}</span>{!item.allowed && <span className="cart-safety-warning">Safety check needed</span>}</div><b>{money(item.line_total_inr)}</b></li>)}</ul>
        <div className="cart-total"><span>Cart total</span><strong>{money(cart.total_inr)}</strong></div>
        {cart.eta_minutes !== null && <p className="cart-meta">Estimated time returned by Twiggy: {cart.eta_minutes} min</p>}
        <p className="cart-footnote">Prices and availability are checked by Twiggy. Ask Genie to change an item.</p>
      </>}
      <button className="refresh-cart" onClick={refresh} disabled={loading}>↻ Refresh from Twiggy</button>
    </aside>
  </>;
}

function PreviewCard({ preview, confirmationStage, onConfirm, onAcknowledge, busy }: {
  preview: OrderPreview; confirmationStage: "order" | "high_value"; onConfirm(): void; onAcknowledge(): void; busy: boolean;
}) {
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    const timeout = setTimeout(() => setExpired(true), Math.max(0, Date.parse(preview.expires_at) - Date.now()));
    return () => clearTimeout(timeout);
  }, [preview.expires_at]);
  return <section className="preview-card" aria-label="Order preview">
    <div className="preview-top"><div><p className="eyebrow">Twiggy order preview</p><h3>Review before placing</h3></div><span className="preview-valid">{expired ? "Expired" : "Confirmation required"}</span></div>
    <p className="preview-restaurant">{preview.restaurant_name} <span>·</span> {preview.city} <span>·</span> {preview.eta_minutes} min</p>
    <ul className="preview-lines">{preview.items.map((item) => <li key={item.dish_id}><span>{item.quantity} × {item.name}<small>{item.food_classification}{item.contains_egg ? " · contains egg" : ""} · {item.allergens === null ? "allergen data unknown" : item.allergens.length ? `allergens: ${item.allergens.join(", ")}` : "no declared allergens"}</small></span><strong>{money(item.line_total_inr)}</strong></li>)}</ul>
    <div className="preview-budget"><span>Order budget checked by Twiggy</span><strong>{money(preview.effective_budget_inr)}</strong></div>
    <div className="preview-total"><span>Server-calculated total</span><strong>{money(preview.total_inr)}</strong></div>
    {preview.address && <p className="preview-address"><span>Delivery address</span>{preview.address}</p>}
    <p className="preview-expiry">This preview is valid until {new Date(preview.expires_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}. Any cart or profile change can make it stale.</p>
    {preview.requires_high_value_ack && <div className="high-value-note">This total is above ₹2,000. Twiggy requires a separate acknowledgement of the exact amount after you approve this preview.</div>}
    <div className="preview-actions">
      {preview.requires_high_value_ack && confirmationStage === "high_value" ? <button type="button" className="button button-outline" onClick={onAcknowledge} disabled={busy || expired}>Acknowledge {money(preview.total_inr)}</button> : <button type="button" className="button button-dark" onClick={onConfirm} disabled={busy || expired}>{preview.requires_high_value_ack ? "Approve order preview" : "Confirm and place"}</button>}
      <span>{preview.requires_high_value_ack && confirmationStage === "order" ? "A second exact amount acknowledgement is required." : "This sends your confirmation directly to Genie."}</span>
    </div>
  </section>;
}

export function ChatWorkspace() {
  const { token, profile, signOut } = useGenie();
  const [messages, setMessages] = useState<ChatMessage[]>([{ id: "welcome", role: "assistant", text: "Hi, I’m Genie. Tell me what sounds good, and I’ll check Twiggy’s live restaurants and menus against your preferences." }]);
  const [activities, setActivities] = useState<ToolActivity[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartLoading, setCartLoading] = useState(false);
  const [cartError, setCartError] = useState<string | null>(null);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [confirmationStage, setConfirmationStage] = useState<"order" | "high_value">("order");
  const [order, setOrder] = useState<Order | null>(null);
  const [placedPreview, setPlacedPreview] = useState<OrderPreview | null>(null);
  const [orderJustPlaced, setOrderJustPlaced] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [speechLanguage, setSpeechLanguage] = useState("en-IN");
  const [speechListening, setSpeechListening] = useState(false);
  const [speechStatus, setSpeechStatus] = useState<string | null>(null);
  const [mobileCartOpen, setMobileCartOpen] = useState(false);
  const [providerStatus, setProviderStatus] = useState<"ready" | "missing" | "invalid" | null>(null);
  const [conversationId, setConversationId] = useState<string | undefined>();
  const bottomRef = useRef<HTMLDivElement>(null);
  const sendingRef = useRef(false);
  const speechRecognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const wantsSpeechListeningRef = useRef(false);
  const speechRestartTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const startSpeechSessionRef = useRef<(language: string) => void>(() => {});

  useEffect(() => () => {
    wantsSpeechListeningRef.current = false;
    if (speechRestartTimerRef.current) clearTimeout(speechRestartTimerRef.current);
    const recognition = speechRecognitionRef.current;
    speechRecognitionRef.current = null;
    recognition?.abort();
  }, []);

  const stopSpeechForSend = () => {
    wantsSpeechListeningRef.current = false;
    if (speechRestartTimerRef.current) clearTimeout(speechRestartTimerRef.current);
    speechRestartTimerRef.current = null;
    const recognition = speechRecognitionRef.current;
    speechRecognitionRef.current = null;
    setSpeechListening(false);
    setSpeechStatus(null);
    recognition?.abort();
  };

  startSpeechSessionRef.current = (language) => {
    if (!wantsSpeechListeningRef.current || speechRecognitionRef.current) return;
    const Recognition = (window as SpeechRecognitionWindow).SpeechRecognition
      || (window as SpeechRecognitionWindow).webkitSpeechRecognition;
    if (!Recognition) {
      wantsSpeechListeningRef.current = false;
      setSpeechStatus("Speech input is not supported in this browser.");
      return;
    }

    const recognition = new Recognition();
    recognition.lang = language;
    recognition.continuous = true;
    recognition.interimResults = true;
    speechRecognitionRef.current = recognition;
    const interimByIndex = new Map<number, string>();
    const finalIndexes = new Set<number>();
    let noSpeechDetected = false;
    const appendTranscript = (transcript: string) => {
      const cleanTranscript = transcript.trim();
      if (cleanTranscript) setDraft((current) => current.trimEnd() ? `${current.trimEnd()} ${cleanTranscript}` : cleanTranscript);
    };
    recognition.onstart = () => {
      if (speechRecognitionRef.current !== recognition) return;
      setSpeechListening(true);
      setSpeechStatus("Listening…");
    };
    recognition.onspeechend = () => {
      if (speechRecognitionRef.current === recognition) setSpeechStatus("Processing…");
    };
    recognition.onresult = (event) => {
      if (speechRecognitionRef.current !== recognition) return;
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcript = result?.[0]?.transcript.trim();
        if (!transcript) continue;
        if (result.isFinal) {
          if (!finalIndexes.has(index)) appendTranscript(transcript);
          finalIndexes.add(index);
          interimByIndex.delete(index);
        } else if (!finalIndexes.has(index)) {
          interimByIndex.set(index, transcript);
        }
      }
      const interim = [...interimByIndex.entries()].sort(([left], [right]) => left - right).map(([, text]) => text).join(" ");
      setSpeechStatus(interim ? `Listening… ${interim}` : "Listening…");
    };
    recognition.onerror = (event) => {
      if (speechRecognitionRef.current !== recognition) return;
      if (event.error === "aborted") {
        wantsSpeechListeningRef.current = false;
        setSpeechListening(false);
        return;
      }
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        wantsSpeechListeningRef.current = false;
        setSpeechListening(false);
        setSpeechStatus("Microphone permission is blocked. Allow microphone access in your browser settings.");
      } else if (event.error === "no-speech") {
        noSpeechDetected = true;
        setSpeechStatus("No speech detected yet. Still listening…");
      } else {
        wantsSpeechListeningRef.current = false;
        setSpeechListening(false);
        setSpeechStatus("Speech input failed. Please try again.");
      }
    };
    recognition.onend = () => {
      if (speechRecognitionRef.current !== recognition) return;
      const unfinished = [...interimByIndex.entries()]
        .filter(([index]) => !finalIndexes.has(index))
        .sort(([left], [right]) => left - right)
        .map(([, text]) => text)
        .join(" ");
      appendTranscript(unfinished);
      interimByIndex.clear();
      speechRecognitionRef.current = null;
      if (wantsSpeechListeningRef.current) {
        setSpeechListening(true);
        setSpeechStatus(noSpeechDetected ? "No speech detected yet. Still listening…" : "Listening…");
        if (speechRestartTimerRef.current) clearTimeout(speechRestartTimerRef.current);
        speechRestartTimerRef.current = setTimeout(() => {
          speechRestartTimerRef.current = null;
          if (wantsSpeechListeningRef.current && !speechRecognitionRef.current) startSpeechSessionRef.current(language);
        }, 150);
      } else {
        setSpeechListening(false);
        setSpeechStatus((current) => current === "Listening…" ? null : current);
      }
    };
    try {
      recognition.start();
    } catch {
      if (speechRecognitionRef.current === recognition) speechRecognitionRef.current = null;
      wantsSpeechListeningRef.current = false;
      setSpeechListening(false);
      setSpeechStatus("Speech input failed to start. Please try again.");
    }
  };

  const toggleSpeechInput = () => {
    if (wantsSpeechListeningRef.current) {
      wantsSpeechListeningRef.current = false;
      if (speechRestartTimerRef.current) clearTimeout(speechRestartTimerRef.current);
      speechRestartTimerRef.current = null;
      const activeRecognition = speechRecognitionRef.current;
      if (activeRecognition) {
        setSpeechStatus("Processing…");
        activeRecognition.stop();
      } else {
        setSpeechListening(false);
        setSpeechStatus(null);
      }
      return;
    }

    wantsSpeechListeningRef.current = true;
    setSpeechStatus(null);
    startSpeechSessionRef.current(speechLanguage);
  };

  const refreshCart = useCallback(async () => {
    if (!token) return;
    setCartLoading(true); setCartError(null);
    try { setCart(await api.cart(token)); }
    catch (cause) {
      setCartError(cause instanceof Error ? cause.message : "Cart is unavailable.");
      if (cause instanceof ApiError && cause.status === 401) void signOut();
    }
    finally { setCartLoading(false); }
  }, [signOut, token]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    void Promise.resolve().then(() => {
      if (active) { setCartLoading(true); setCartError(null); }
      return api.cart(token);
    }).then((nextCart) => { if (active) setCart(nextCart); }).catch((cause: unknown) => {
      if (!active) return;
      setCartError(cause instanceof Error ? cause.message : "Cart is unavailable.");
      if (cause instanceof ApiError && cause.status === 401) void signOut();
    }).finally(() => { if (active) setCartLoading(false); });
    return () => { active = false; };
  }, [signOut, token]);
  useEffect(() => {
    let active = true;
    void api.genieStatus().then((status) => { if (active) setProviderStatus(status.providerConfigured ? (status.configurationValid ? "ready" : "invalid") : "missing"); }).catch(() => { if (active) setProviderStatus(null); });
    return () => { active = false; };
  }, []);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages, activities, notice]);

  const submitMessage = async (rawMessage: string, clearDraft = false) => {
    const message = rawMessage.trim();
    if (!token || !message || sendingRef.current) return;
    stopSpeechForSend();
    sendingRef.current = true;
    const userId = crypto.randomUUID();
    const assistantId = crypto.randomUUID();
    setMessages((current) => [...current, { id: userId, role: "user", text: message }, { id: assistantId, role: "assistant", text: "" }]);
    if (clearDraft) setDraft("");
    setSending(true); setStreamError(null); setNotice(null); setOrder(null); setOrderJustPlaced(false);
    const turnId = crypto.randomUUID();
    const updateAssistant = (text: string) => setMessages((current) => current.map((item) => item.id === assistantId ? { ...item, text: item.text + text } : item));
    const handle = (eventValue: GenieEvent) => {
      switch (eventValue.type) {
        case "conversation": setConversationId(eventValue.conversationId); break;
        case "assistant_delta": updateAssistant(eventValue.text); break;
        case "tool_started": setActivities((current) => [{ id: eventValue.callId, name: eventValue.toolName, status: "running" as const }, ...current].slice(0, 12)); break;
        case "tool_completed": setActivities((current) => current.map((item) => item.id === eventValue.callId ? { ...item, status: "complete", detail: "Twiggy returned current results." } : item)); break;
        case "tool_refused":
          setActivities((current) => current.map((item) => item.id === eventValue.callId ? { ...item, status: "refused", detail: eventValue.message } : item));
          if (eventValue.toolName === "view_cart") setCartError(eventValue.message);
          break;
        case "cart_updated": setCart(eventValue.cart); setCartError(null); break;
        case "preview_ready": setPreview(eventValue.preview); setConfirmationStage("order"); break;
        case "preview_cleared": setPreview(null); setConfirmationStage("order"); break;
        case "confirmation_required": setConfirmationStage(eventValue.stage); setNotice(eventValue.stage === "high_value" ? `Please acknowledge the exact total of ${money(eventValue.totalInr)} in a separate message.` : "Please confirm the current order preview."); break;
        case "order_completed": setOrder(eventValue.order); setPlacedPreview(preview); setOrderJustPlaced(true); setPreview(null); setConfirmationStage("order"); break;
        case "order_tracked": setOrder(eventValue.order); setOrderJustPlaced(false); break;
        case "assistant_notice": setNotice(eventValue.message); break;
        case "error": setStreamError(eventValue.message); if (eventValue.code.includes("PREVIEW") || eventValue.code.includes("CONFIRMATION")) setPreview(null); break;
        case "done": break;
      }
    };
    try {
      const turn = { ...(conversationId ? { conversationId } : {}), turnId, message };
      await streamGenieTurn(token, turn, handle);
    } catch (cause) {
      const text = cause instanceof ApiError ? cause.message : "The chat connection ended. I did not automatically repeat the request. Refresh the cart before retrying any change.";
      setStreamError(text);
      updateAssistant("The connection ended before I could finish. Please check the live cart before repeating a request.");
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  };

  const send = (event: FormEvent<HTMLFormElement>) => { event.preventDefault(); void submitMessage(draft, true); };
  const clearConversation = () => {
    setConversationId(undefined); setPreview(null); setConfirmationStage("order"); setOrder(null); setPlacedPreview(null); setOrderJustPlaced(false); setActivities([]); setNotice(null); setStreamError(null);
    setMessages([{ id: crypto.randomUUID(), role: "assistant", text: "A fresh conversation is ready. What are you in the mood for?" }]);
  };

  const receiptDetails = order ? matchingPlacedPreviewDetails(order, placedPreview) : null;
  const etaDisplay = order ? orderEtaDisplay(order) : null;

  if (!token) return <main className="auth-gate"><div className="auth-gate-mark">✦</div><p className="eyebrow">A little help with what to eat</p><h1>Meet Genie.</h1><p>Sign in to chat with Genie using your Twiggy profile and live commerce account.</p><Link className="button button-dark" href="/login">Sign in to continue</Link></main>;

  return <main className="genie-shell">
    <section className="chat-column" aria-label="Genie conversation">
      <div className="chat-heading"><div><p className="eyebrow">Your food, thoughtfully found</p><h1>What sounds good{profile ? `, ${profile.city}` : ""}?</h1><p>Tell Genie what you’re craving. It checks live Twiggy data and your saved preferences.</p></div><button className="subtle-button" onClick={clearConversation} disabled={sending}>＋ New chat</button></div>
      {profile && <div className="preference-strip"><span>Profile applied</span><b>{profile.diet}</b>{profile.allergens.length > 0 && <b>{profile.allergens.length} allergen{profile.allergens.length === 1 ? "" : "s"}</b>}<Link href="/profile">Edit preferences ↗</Link></div>}
      {providerStatus === "missing" && <div className="notice notice-error provider-banner" role="status">Groq is not configured on this server. An administrator must set <code>GROQ_API_KEY</code> privately before Genie can answer. Your session and cart are still available.</div>}
      {providerStatus === "invalid" && <div className="notice notice-error provider-banner" role="status">Groq settings do not match the approved model or API endpoint. Set <code>GROQ_MODEL=openai/gpt-oss-120b</code> and <code>GROQ_BASE_URL=https://api.groq.com/openai/v1</code>.</div>}
      <div className="conversation" aria-live="polite" aria-relevant="additions text">
        {messages.map((message) => <article className={`message message-${message.role}`} key={message.id}>
          <span className="message-avatar" aria-hidden="true">{message.role === "assistant" ? "✦" : "Y"}</span>
          <div className="message-body"><span className="message-label">{message.role === "assistant" ? "Genie" : "You"}</span><p>{message.text || (sending && message.role === "assistant" ? <span className="thinking"><i /><i /><i /> Genie is checking…</span> : "")}</p></div>
        </article>)}
        {activities.length > 0 && <section className="tool-activity" aria-label="Twiggy tool activity"><div className="activity-label">LIVE ACTIVITY <span>· MCP</span></div>{activities.map((item) => <div className={`activity-row activity-${item.status}`} key={item.id}><span className="activity-indicator">{item.status === "running" ? <i /> : item.status === "complete" ? "✓" : "!"}</span><code>{item.name}</code><span>{item.status === "running" ? "Working" : item.status === "complete" ? item.detail : item.detail}</span></div>)}</section>}
        {notice && <div className="notice notice-neutral" role="status">{notice}</div>}
        {streamError && <div className="notice notice-error" role="alert">{streamError}</div>}
        {preview && <PreviewCard key={preview.confirmation_id} preview={preview} confirmationStage={confirmationStage} busy={sending} onConfirm={() => void submitMessage("Yes, place the order")} onAcknowledge={() => void submitMessage(`I acknowledge ${money(preview.total_inr)}`)} />}
        {order && <section className="order-success" role="status"><span className="success-check">{orderJustPlaced ? "✓" : "↗"}</span><div><p className="eyebrow">{orderJustPlaced ? "Order placed through Twiggy" : "Live order status from Twiggy"}</p><h3>Order reference {order.id}</h3>{receiptDetails && <p className="order-restaurant">{receiptDetails.restaurantName}</p>}<p>Current status: <strong>{order.status}</strong> · Total {money(order.total_inr)}</p>{etaDisplay?.unavailable ? <p>Delivery estimate unavailable</p> : etaDisplay && <><p>{etaDisplay.label}: approximately {etaDisplay.etaMinutes} minutes</p>{etaDisplay.expectedArrival && <p>Expected arrival: {new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" }).format(etaDisplay.expectedArrival)} (Asia/Kolkata). This estimate excludes live traffic.</p>}</>}{order.items.length > 0 && <ul className="order-items" aria-label="Placed order items">{order.items.map((item) => <li key={item.dish_id}><span>{item.quantity} × {item.name}</span><strong>{formatOrderLineTotal(item.line_total_inr)}</strong></li>)}</ul>}{order.events.length > 0 && <ol className="order-timeline" aria-label="Order tracking history">{order.events.map((event) => <li key={event.sequence}><span>{event.to_status}</span><time dateTime={event.created_at}>{new Date(event.created_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}</time></li>)}</ol>}<button className="text-button order-track-button" type="button" disabled={sending} onClick={() => void submitMessage(`Track order ${order.id}`)}>Refresh order tracking through Twiggy</button><p className="order-followup">Ask Genie to request cancellation if the current order status allows it.</p></div></section>}
        <div ref={bottomRef} />
      </div>
      <div className="suggestion-row" aria-label="Try asking Genie">{["Find vegetarian food nearby", "Show my cart", "Help me choose something mild"].map((suggestion) => <button key={suggestion} onClick={() => setDraft(suggestion)} disabled={sending}>{suggestion}</button>)}</div>
      <form className="composer" onSubmit={send}>
        <label className="sr-only" htmlFor="genie-message">Message Genie</label>
        <textarea id="genie-message" value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="Tell Genie what you’re craving…" rows={2} maxLength={2000} disabled={sending} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
        {speechStatus && <p className="speech-status" role="status" aria-live="polite">{speechStatus}</p>}
        <p className="speech-hint">Hindi may appear in Devanagari. Mixed Hindi-English accuracy depends on your browser.</p>
        <div className="composer-footer"><span>Genie checks food safety and prices with Twiggy.</span><div className="speech-controls"><label className="sr-only" htmlFor="speech-language">Voice input language</label><select id="speech-language" value={speechLanguage} onChange={(event) => setSpeechLanguage(event.target.value)} disabled={speechListening}><option value="en-IN">English (India)</option><option value="hi-IN">Hindi (India)</option></select><button className="speech-button" type="button" aria-label={speechListening ? "Stop voice input" : "Start voice input"} onClick={toggleSpeechInput} disabled={sending}>{speechListening ? "■" : "🎙"}</button></div><button className="send-button" type="submit" disabled={sending || !draft.trim()}>{sending ? <span className="spinner" /> : "Send ↗"}</button></div>
      </form>
      <button className="mobile-cart-trigger" onClick={() => setMobileCartOpen(true)}>{cart?.items.length ? `${cart.items.length} item${cart.items.length === 1 ? "" : "s"} · ${money(cart.total_inr)}` : "Live cart"}<span>View cart →</span></button>
    </section>
    <CartPanel cart={cart} loading={cartLoading} error={cartError} refresh={() => void refreshCart()} mobileOpen={mobileCartOpen} onClose={() => setMobileCartOpen(false)} />
  </main>;
}
