"use client";

import { Fragment, useState, type ReactNode } from "react";
import Link from "next/link";
import { AlertTriangle, Check, Loader2, LifeBuoy, RotateCcw, Send, Sparkles, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import type { AIProposal } from "@/lib/ai/client";

/** Minimal, safe rendering of the assistant's plain-text answers: line
 * breaks, "- " / "1." lists and **bold**. Never injects HTML. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : <Fragment key={i}>{part}</Fragment>,
  );
}

export function AIRichText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  const flush = () => {
    if (!list) return;
    const Tag = list.ordered ? "ol" : "ul";
    blocks.push(
      <Tag key={blocks.length} className={cn("my-1 space-y-0.5 pl-5", list.ordered ? "list-decimal" : "list-disc")}>
        {list.items.map((item, i) => (
          <li key={i}>{inline(item)}</li>
        ))}
      </Tag>,
    );
    list = null;
  };
  for (const line of text.split("\n")) {
    const bullet = /^\s*[-*•]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (bullet || numbered) {
      const ordered = Boolean(numbered);
      if (!list || list.ordered !== ordered) {
        flush();
        list = { ordered, items: [] };
      }
      list.items.push((bullet ?? numbered)?.[1] ?? "");
      continue;
    }
    flush();
    if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line)}</p>);
  }
  flush();
  return <div className="space-y-1.5 break-words">{blocks}</div>;
}

export interface ChatMessage {
  key: string;
  role: "user" | "assistant";
  content: string;
  sources?: string[];
  escalate?: boolean;
  proposals?: AIProposal[];
  pending?: boolean;
  toolRunning?: boolean;
  error?: string;
  stopped?: boolean;
}

export function AIMessage({
  message,
  helpHref,
  onRetry,
  proposalSlot,
}: {
  message: ChatMessage;
  helpHref: string;
  onRetry?: () => void;
  proposalSlot?: ReactNode;
}) {
  const t = useTranslations("ai");
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="bg-primary text-on-primary max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-md px-3.5 py-2 text-sm">
          <span className="sr-only">{t("you")}: </span>
          {message.content}
        </div>
      </div>
    );
  }
  return (
    <div className="flex gap-2.5">
      <span className="bg-primary-container text-on-primary-container mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full" aria-hidden="true">
        <Sparkles size={14} />
      </span>
      <div className="min-w-0 flex-1 text-sm">
        {message.content ? (
          <div className="text-on-surface">
            <AIRichText text={message.content} />
          </div>
        ) : null}
        {message.pending && <AIToolResult running={Boolean(message.toolRunning) || !message.content} />}
        {message.stopped && !message.content && <p className="text-on-surface-variant italic">{t("stopped")}</p>}
        {message.error && <AIErrorState message={message.error} onRetry={onRetry} />}
        {proposalSlot}
        {!message.pending && message.sources && message.sources.length > 0 && <AISources sources={message.sources} />}
        {!message.pending && message.escalate && !message.proposals?.length && (
          <p className="text-on-surface-variant mt-2 flex flex-wrap items-center gap-1.5 text-xs">
            {t("escalate.prompt")}
            <Link href={helpHref} className="text-primary inline-flex items-center gap-1 font-semibold hover:underline">
              <LifeBuoy size={12} aria-hidden="true" /> {t("escalate.contact")}
            </Link>
          </p>
        )}
      </div>
    </div>
  );
}

function AISources({ sources }: { sources: string[] }) {
  const t = useTranslations("ai");
  const names = sources.map((s) => (t.has(`sources.${s}`) ? t(`sources.${s}`) : s));
  return (
    <p className="text-on-surface-variant mt-2 text-[11px]">
      {t("sourcesLabel")}: {names.join(" · ")}
    </p>
  );
}

export function AIToolResult({ running }: { running: boolean }) {
  const t = useTranslations("ai");
  if (!running) return null;
  return (
    <p role="status" className="text-on-surface-variant mt-1 flex items-center gap-1.5 text-xs">
      <Loader2 size={12} className="animate-spin" aria-hidden="true" /> {t("thinking")}
    </p>
  );
}

export function AIErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const t = useTranslations("ai");
  return (
    <div role="alert" className="bg-error-container text-on-error-container mt-1 flex items-start gap-2 rounded-xl px-3 py-2 text-xs">
      <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span className="flex-1">{message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="inline-flex shrink-0 items-center gap-1 font-semibold underline-offset-2 hover:underline">
          <RotateCcw size={12} aria-hidden="true" /> {t("retry")}
        </button>
      )}
    </div>
  );
}

export function AISuggestedPrompt({ text, onPick }: { text: string; onPick: (text: string) => void }) {
  return (
    <button
      type="button"
      onClick={() => onPick(text)}
      className="border-outline-variant text-on-surface hover:bg-surface-container-high hover:border-outline w-full rounded-xl border px-3 py-2 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500"
    >
      {text}
    </button>
  );
}

export function AIStatusCard({ label, value, tone }: { label: string; value: ReactNode; tone?: "warning" }) {
  return (
    <div className="bg-surface-container-low border-outline-variant/60 rounded-xl border px-3 py-2">
      <p className="text-on-surface-variant truncate text-[11px] font-medium">{label}</p>
      <p className={cn("mt-0.5 truncate text-sm font-semibold", tone === "warning" ? "text-warning" : "text-on-surface")}>{value}</p>
    </div>
  );
}

export function AIUsageIndicator({ used, limit }: { used: number; limit: number }) {
  const t = useTranslations("ai");
  return <span className="text-on-surface-variant text-[11px]">{t("usage", { used, limit })}</span>;
}

type DecisionState = "idle" | "busy" | "sent" | "cancelled" | "expired" | "failed";

export function AIActionConfirmation({
  proposal,
  onDecide,
}: {
  proposal: AIProposal;
  onDecide: (approve: boolean) => Promise<"executed" | "rejected" | "expired" | "failed">;
}) {
  const t = useTranslations("ai.proposal");
  const [state, setState] = useState<DecisionState>("idle");

  async function decide(approve: boolean) {
    setState("busy");
    const result = await onDecide(approve);
    setState(result === "executed" ? "sent" : result === "rejected" ? "cancelled" : result);
  }

  return (
    <div className="border-outline-variant bg-surface-container-low mt-2 rounded-xl border p-3">
      <p className="text-on-surface text-xs font-semibold">{t("title")}</p>
      <p className="text-on-surface mt-1.5 text-xs font-medium">{proposal.subject}</p>
      <p className="text-on-surface-variant mt-1 whitespace-pre-wrap text-xs">{proposal.message}</p>
      {state === "idle" || state === "busy" ? (
        <>
          <p className="text-on-surface-variant mt-2 text-[11px]">{t("hint")}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={state === "busy"}
              onClick={() => void decide(true)}
              className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold disabled:opacity-60"
            >
              {state === "busy" ? <Loader2 size={12} className="animate-spin" aria-hidden="true" /> : <Send size={12} aria-hidden="true" />}
              {t("confirm")}
            </button>
            <button
              type="button"
              disabled={state === "busy"}
              onClick={() => void decide(false)}
              className="border-outline-variant text-on-surface inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-60"
            >
              <X size={12} aria-hidden="true" /> {t("cancel")}
            </button>
          </div>
        </>
      ) : (
        <p role="status" className={cn("mt-2 flex items-center gap-1.5 text-xs font-medium", state === "sent" ? "text-success" : "text-on-surface-variant")}>
          {state === "sent" && <Check size={12} aria-hidden="true" />}
          {t(state === "sent" ? "sent" : state === "cancelled" ? "cancelled" : state === "expired" ? "expired" : "failed")}
        </p>
      )}
    </div>
  );
}
