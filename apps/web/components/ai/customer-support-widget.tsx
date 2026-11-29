"use client";

import { useState, type FormEvent } from "react";
import { ArrowUp, Loader2, MessageCircle, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { clientEnv } from "@/lib/env";
import type { AILanguage } from "@/lib/ai/client";
import { AIErrorState, AIRichText } from "./ai-parts";

interface Turn {
  role: "user" | "assistant";
  content: string;
}

/**
 * Reusable customer-facing support assistant (packages, payment help,
 * WiFi troubleshooting, escalation). Anonymous and stateless: it never
 * sees account data.
 *
 * Intentionally NOT mounted anywhere yet. The backend endpoint returns 404
 * unless CUSTOMER_AI_ENABLED is set, which stays off until customer
 * identity verification and a privacy review are complete. To use later,
 * render <CustomerSupportWidget tenantSlug=... language=... /> inside a
 * page that has the NextIntl provider.
 */
export function CustomerSupportWidget({ tenantSlug, language }: { tenantSlug: string; language: AILanguage }) {
  const t = useTranslations("ai.customer");
  const tErr = useTranslations("ai.errors");
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [escalate, setEscalate] = useState(false);

  async function send(event: FormEvent) {
    event.preventDefault();
    const message = input.trim();
    if (!message || busy) return;
    setInput("");
    setBusy(true);
    setError(null);
    const history = turns.slice(-6);
    setTurns((prev) => [...prev, { role: "user", content: message }]);
    try {
      const response = await fetch(
        `${clientEnv.NEXT_PUBLIC_API_BASE_URL}/api/v1/public/ai/${encodeURIComponent(tenantSlug)}/chat`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ message, history, language }),
        },
      );
      if (!response.ok) throw new Error(String(response.status));
      const { data } = (await response.json()) as { data: { answer: string; escalate: boolean } };
      setTurns((prev) => [...prev, { role: "assistant", content: data.answer }]);
      setEscalate(data.escalate);
    } catch {
      setError(tErr("unavailable"));
    } finally {
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="bg-primary text-on-primary fixed bottom-4 right-4 z-50 inline-flex items-center gap-2 rounded-full px-4 py-3 text-sm font-semibold shadow-lg"
      >
        <MessageCircle size={18} aria-hidden="true" /> {t("open")}
      </button>
    );
  }

  return (
    <section
      role="dialog"
      aria-label={t("title")}
      className="bg-surface-container-lowest text-on-surface border-outline-variant fixed bottom-4 right-4 z-50 flex max-h-[70vh] w-[min(380px,calc(100vw-2rem))] flex-col rounded-2xl border shadow-2xl"
    >
      <header className="border-outline-variant/60 flex items-center justify-between border-b px-4 py-3">
        <h2 className="text-sm font-semibold">{t("title")}</h2>
        <button type="button" onClick={() => setOpen(false)} aria-label={t("close")} className="p-1">
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      <div className="flex-1 space-y-3 overflow-y-auto p-4 text-sm" aria-live="polite">
        {turns.length === 0 && <p className="text-on-surface-variant">{t("intro")}</p>}
        {turns.map((turn, i) =>
          turn.role === "user" ? (
            <p key={i} className="bg-primary text-on-primary ml-auto w-fit max-w-[85%] rounded-2xl px-3 py-2">
              {turn.content}
            </p>
          ) : (
            <AIRichText key={i} text={turn.content} />
          ),
        )}
        {busy && <Loader2 size={14} className="text-on-surface-variant animate-spin" aria-hidden="true" />}
        {error && <AIErrorState message={error} />}
        {escalate && <p className="text-on-surface-variant text-xs">{t("escalate")}</p>}
      </div>
      <form onSubmit={send} className="border-outline-variant/60 flex items-center gap-2 border-t p-3">
        <label htmlFor="customer-ai-input" className="sr-only">
          {t("placeholder")}
        </label>
        <input
          id="customer-ai-input"
          value={input}
          maxLength={1000}
          onChange={(e) => setInput(e.target.value)}
          placeholder={t("placeholder")}
          className="bg-surface border-outline-variant flex-1 rounded-xl border px-3 py-2 text-sm outline-none"
        />
        <button type="submit" disabled={!input.trim() || busy} aria-label={t("send")} className="bg-primary text-on-primary rounded-xl p-2 disabled:opacity-40">
          <ArrowUp size={16} aria-hidden="true" />
        </button>
      </form>
    </section>
  );
}
