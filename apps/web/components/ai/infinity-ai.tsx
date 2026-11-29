"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { ArrowLeft, ArrowUp, History, Plus, Sparkles, Square, Trash2, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { usePreferences } from "@/components/providers/preferences-provider";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import {
  AIRequestError,
  aiGet,
  aiSend,
  streamChat,
  type AIBriefing,
  type AIConversation,
  type AIProposal,
  type AIStatus,
  type AIStoredMessage,
} from "@/lib/ai/client";
import {
  AIActionConfirmation,
  AIMessage,
  AIStatusCard,
  AISuggestedPrompt,
  AIUsageIndicator,
  type ChatMessage,
} from "./ai-parts";

const ERROR_KEYS: Record<string, string> = {
  ai_rate_limited: "errors.rateLimited",
  ai_disabled: "errors.disabled",
  message_too_long: "errors.tooLong",
};

export const AI_PORTAL_ID = "infinity-ai-root";

let keySeq = 0;
const nextKey = () => `m${++keySeq}`;

/**
 * Topbar entry point + right-side drawer. Renders nothing at all when
 * Infinity AI is off (platform flag, not configured, or disabled for the
 * tenant), so no page depends on AI being available.
 */
export function InfinityAI({ enabled, helpHref }: { enabled: boolean; helpHref: string }) {
  const t = useTranslations("ai");
  const { token, ready } = useAccessToken();
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [open, setOpen] = useState(false);
  // The drawer is portalled next to the page content (inside the theme
  // scope), not inside the topbar, whose backdrop-filter would otherwise
  // become the containing block for the fixed-position drawer.
  const [host, setHost] = useState<HTMLElement | null>(null);

  useEffect(() => {
    if (!enabled || !ready || !token) return;
    let cancelled = false;
    aiGet<AIStatus>("/status", token)
      .then((s) => !cancelled && setStatus(s))
      .catch(() => !cancelled && setStatus(null));
    return () => {
      cancelled = true;
    };
  }, [enabled, ready, token]);

  if (!status?.enabled || !token) return null;

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setHost(document.getElementById(AI_PORTAL_ID));
          setOpen(true);
        }}
        aria-label={t("ask")}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={t("ask")}
        className="text-on-surface hover:bg-surface-container-high border-outline-variant inline-flex h-9 items-center gap-1.5 rounded-lg border px-2.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500"
      >
        <Sparkles size={16} className="text-primary" aria-hidden="true" />
        <span className="hidden lg:inline" aria-hidden="true">
          {t("ask")}
        </span>
      </button>
      {open &&
        (() => {
          const drawer = (
            <InfinityAIDrawer token={token} status={status} helpHref={helpHref} onClose={() => setOpen(false)} />
          );
          return host ? createPortal(drawer, host) : drawer;
        })()}
    </>
  );
}

export function InfinityAIDrawer({
  token,
  status,
  helpHref,
  onClose,
}: {
  token: string;
  status: AIStatus;
  helpHref: string;
  onClose: () => void;
}) {
  const t = useTranslations("ai");
  const { locale } = usePreferences();
  const [briefing, setBriefing] = useState<AIBriefing | null>(null);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [used, setUsed] = useState(status.used_today);
  const [view, setView] = useState<"chat" | "history">("chat");
  const [history, setHistory] = useState<AIConversation[] | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const lastPromptRef = useRef<string>("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    aiGet<AIBriefing>(`/briefing?language=${locale}`, token)
      .then((b) => !cancelled && setBriefing(b))
      .catch(() => undefined);
    aiGet<string[]>(`/suggestions?language=${locale}`, token)
      .then((s) => !cancelled && setSuggestions(s))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [locale, token]);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      abortRef.current?.abort();
    };
  }, [onClose]);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages]);

  const patchLast = useCallback((patch: (m: ChatMessage) => ChatMessage) => {
    setMessages((prev) => {
      const next = [...prev];
      const i = next.length - 1;
      const last = next[i];
      if (last && last.role === "assistant") next[i] = patch(last);
      return next;
    });
  }, []);

  const send = useCallback(
    async (text: string) => {
      const message = text.trim();
      if (!message || busy) return;
      lastPromptRef.current = message;
      setInput("");
      setBusy(true);
      setMessages((prev) => [
        ...prev,
        { key: nextKey(), role: "user", content: message },
        { key: nextKey(), role: "assistant", content: "", pending: true },
      ]);
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        await streamChat(
          token,
          { message, conversation_id: conversationId, language: locale },
          (event) => {
            if (event.type === "meta") setConversationId(event.conversation_id);
            else if (event.type === "delta") patchLast((m) => ({ ...m, content: m.content + event.text, toolRunning: false }));
            else if (event.type === "tool") patchLast((m) => ({ ...m, toolRunning: event.status === "running" }));
            else if (event.type === "proposal")
              patchLast((m) => ({ ...m, proposals: [...(m.proposals ?? []), event.proposal] }));
            else if (event.type === "done")
              patchLast((m) => ({ ...m, pending: false, toolRunning: false, sources: event.sources, escalate: event.escalate }));
            else if (event.type === "error") patchLast((m) => ({ ...m, pending: false, error: t("errors.unavailable") }));
          },
          controller.signal,
        );
        setUsed((n) => n + 1);
      } catch (err) {
        if (controller.signal.aborted) {
          patchLast((m) => ({ ...m, pending: false, toolRunning: false, stopped: true }));
        } else {
          const code = err instanceof AIRequestError ? err.code : "ai_unavailable";
          patchLast((m) => ({ ...m, pending: false, error: t(ERROR_KEYS[code] ?? "errors.unavailable") }));
        }
      } finally {
        abortRef.current = null;
        setBusy(false);
        patchLast((m) => (m.pending ? { ...m, pending: false } : m));
      }
    },
    [busy, conversationId, locale, patchLast, t, token],
  );

  const retry = useCallback(() => {
    const prompt = lastPromptRef.current;
    setMessages((prev) => prev.slice(0, -2));
    void send(prompt);
  }, [send]);

  function stop() {
    abortRef.current?.abort();
  }

  function newChat() {
    abortRef.current?.abort();
    setMessages([]);
    setConversationId(null);
    setView("chat");
    inputRef.current?.focus();
  }

  async function openHistory() {
    setView("history");
    try {
      setHistory(await aiGet<AIConversation[]>("/conversations", token));
    } catch {
      setHistory([]);
    }
  }

  async function loadConversation(id: string) {
    try {
      const detail = await aiGet<AIConversation & { messages: AIStoredMessage[] }>(`/conversations/${id}`, token);
      setMessages(detail.messages.map((m) => ({ key: m.id, role: m.role, content: m.content, sources: m.sources })));
      setConversationId(id);
      setView("chat");
    } catch {
      setView("chat");
    }
  }

  async function deleteConversation(id: string) {
    await aiSend(`/conversations/${id}`, token, undefined, "DELETE").catch(() => undefined);
    setHistory((h) => (h ? h.filter((c) => c.id !== id) : h));
    if (conversationId === id) newChat();
  }

  async function decide(proposal: AIProposal, approve: boolean) {
    try {
      const result = await aiSend<{ status: string }>(`/actions/${proposal.proposal_id}/confirm`, token, { approve });
      return (result?.status === "executed" ? "executed" : "rejected") as "executed" | "rejected";
    } catch (err) {
      return err instanceof AIRequestError && err.status === 410 ? "expired" : "failed";
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void send(input);
  }

  function onInputKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void send(input);
    }
  }

  const name = briefing?.first_name;
  const tod = briefing?.time_of_day ?? "morning";
  const greeting = name ? t(`greeting.${tod}`, { name }) : t(`greeting.${tod}NoName`);

  return (
    <>
      <div className="fixed inset-0 z-[60] bg-black/40 sm:bg-black/20" aria-hidden="true" onClick={onClose} />
      <section
        role="dialog"
        aria-modal="true"
        aria-label={t("title")}
        className="bg-surface-container-lowest text-on-surface border-outline-variant fixed inset-y-0 right-0 z-[61] flex w-full flex-col border-l shadow-2xl sm:w-[440px]"
      >
        <header className="border-outline-variant/60 flex h-14 shrink-0 items-center gap-1 border-b px-3">
          {view === "history" ? (
            <button type="button" onClick={() => setView("chat")} aria-label={t("backToChat")} className="hover:bg-surface-container-high rounded-lg p-2">
              <ArrowLeft size={18} aria-hidden="true" />
            </button>
          ) : (
            <Sparkles size={18} className="text-primary mx-2" aria-hidden="true" />
          )}
          <h2 className="flex-1 truncate text-base font-semibold">{view === "history" ? t("history") : t("title")}</h2>
          <button type="button" onClick={() => void openHistory()} aria-label={t("history")} title={t("history")} className="hover:bg-surface-container-high rounded-lg p-2">
            <History size={18} aria-hidden="true" />
          </button>
          <button type="button" onClick={newChat} aria-label={t("newChat")} title={t("newChat")} className="hover:bg-surface-container-high rounded-lg p-2">
            <Plus size={18} aria-hidden="true" />
          </button>
          <button type="button" onClick={onClose} aria-label={t("close")} className="hover:bg-surface-container-high rounded-lg p-2">
            <X size={18} aria-hidden="true" />
          </button>
        </header>

        {view === "history" ? (
          <div className="flex-1 overflow-y-auto p-3">
            {history === null ? null : history.length === 0 ? (
              <p className="text-on-surface-variant p-4 text-center text-sm">{t("noHistory")}</p>
            ) : (
              <ul className="flex flex-col gap-1">
                {history.map((c) => (
                  <li key={c.id} className="hover:bg-surface-container-high flex items-center gap-2 rounded-lg">
                    <button type="button" onClick={() => void loadConversation(c.id)} className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm">
                      {c.title}
                    </button>
                    <button
                      type="button"
                      onClick={() => void deleteConversation(c.id)}
                      aria-label={t("deleteConversation")}
                      className="text-on-surface-variant hover:text-danger p-2"
                    >
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <div className="flex-1 overflow-y-auto px-4 py-4" aria-live="polite">
            {messages.length === 0 ? (
              <div className="flex flex-col gap-4">
                <div>
                  <p className="text-lg font-semibold">{greeting}</p>
                  {briefing && <Briefing briefing={briefing} />}
                </div>
                {suggestions.length > 0 && (
                  <div>
                    <p className="text-on-surface-variant mb-2 text-xs font-semibold uppercase tracking-wide">{t("suggested")}</p>
                    <div className="flex flex-col gap-1.5">
                      {suggestions.map((s) => (
                        <AISuggestedPrompt key={s} text={s} onPick={(text) => void send(text)} />
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="flex flex-col gap-4">
                {messages.map((m, i) => (
                  <AIMessage
                    key={m.key}
                    message={m}
                    helpHref={helpHref}
                    onRetry={i === messages.length - 1 && m.error ? retry : undefined}
                    proposalSlot={m.proposals?.map((p) => (
                      <AIActionConfirmation key={p.proposal_id} proposal={p} onDecide={(approve) => decide(p, approve)} />
                    ))}
                  />
                ))}
                <div ref={endRef} />
              </div>
            )}
          </div>
        )}

        <form onSubmit={onSubmit} className="border-outline-variant/60 shrink-0 border-t p-3">
          <div className="border-outline-variant bg-surface focus-within:border-primary flex items-end gap-2 rounded-2xl border p-2">
            <label htmlFor="infinity-ai-input" className="sr-only">
              {t("placeholder")}
            </label>
            <textarea
              id="infinity-ai-input"
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onInputKey}
              rows={1}
              maxLength={2000}
              placeholder={t("placeholder")}
              className="text-on-surface placeholder:text-on-surface-variant/70 max-h-32 min-h-[36px] flex-1 resize-none bg-transparent px-1 py-1.5 text-sm outline-none"
            />
            {busy ? (
              <button type="button" onClick={stop} aria-label={t("stop")} title={t("stop")} className="bg-on-surface text-surface flex h-9 w-9 shrink-0 items-center justify-center rounded-xl">
                <Square size={14} aria-hidden="true" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim()}
                aria-label={t("send")}
                title={t("send")}
                className="bg-primary text-on-primary flex h-9 w-9 shrink-0 items-center justify-center rounded-xl disabled:opacity-40"
              >
                <ArrowUp size={16} aria-hidden="true" />
              </button>
            )}
          </div>
          <div className="mt-1.5 flex items-center justify-between gap-2 px-1">
            <span className="text-on-surface-variant text-[11px]">{t("disclaimer")}</span>
            <AIUsageIndicator used={used} limit={status.daily_limit} />
          </div>
        </form>
      </section>
    </>
  );
}

const OPERATOR_CARDS = ["revenue_today", "successful_payments_today", "failed_payments_today", "subscriptions_expiring_24h"] as const;
const ADMIN_CARDS = ["active_tenants", "collections_today", "pending_payouts", "failed_webhooks"] as const;

function Briefing({ briefing }: { briefing: AIBriefing }) {
  const t = useTranslations("ai");
  const cards = briefing.cards;
  const keys = (briefing.scope === "super_admin" ? ADMIN_CARDS : OPERATOR_CARDS).filter((k) => k in cards);
  return (
    <div className="mt-2 flex flex-col gap-3">
      <p className={cn("text-sm", briefing.attention.length ? "text-on-surface" : "text-on-surface-variant")}>
        {briefing.attention.length === 0 ? (
          t("allClear")
        ) : (
          <>
            <span className="font-semibold">{t("needsAttention")}: </span>
            {briefing.attention
              .map((a) => (t.has(`attention.${a.code}`) ? t(`attention.${a.code}`, { count: a.count }) : null))
              .filter(Boolean)
              .join(" · ")}
          </>
        )}
      </p>
      {keys.length > 0 && (
        <div className="grid grid-cols-2 gap-2">
          {keys.map((k) => (
            <AIStatusCard
              key={k}
              label={t(`cards.${k}`)}
              value={String(cards[k])}
              tone={(k === "failed_payments_today" || k === "failed_webhooks") && Number(cards[k]) > 0 ? "warning" : undefined}
            />
          ))}
          {"routers_online" in cards && (
            <AIStatusCard label={t("cards.routers_online")} value={`${cards.routers_online} / ${cards.routers_total}`} />
          )}
          {"gateways_needing_attention" in cards && (
            <AIStatusCard
              label={t("cards.gateway_health")}
              value={
                Number(cards.gateways_needing_attention) > 0
                  ? t("cards.gatewayIssues", { count: Number(cards.gateways_needing_attention) })
                  : t("cards.gatewayOk")
              }
              tone={Number(cards.gateways_needing_attention) > 0 ? "warning" : undefined}
            />
          )}
        </div>
      )}
      {cards.network_monitoring_connected === false && (
        <p className="text-on-surface-variant text-xs">{t("cards.networkNotConnected")}</p>
      )}
    </div>
  );
}
