"use client";

import { useEffect, type ReactNode } from "react";
import { X } from "lucide-react";
import { cn, type StatusVariant } from "@infinity-radius/ui";

/** Badge colour for a capability/availability or a reported state. Unknown
 *  is always neutral grey — never green by default. */
export function stateVariant(value: string | null | undefined): StatusVariant {
  switch (value) {
    case "supported":
    case "configured":
    case "provisioned":
    case "online":
    case "active":
    case "synced":
      return "success";
    case "setup_required":
    case "degraded":
    case "pending":
      return "warning";
    case "offline":
      return "danger";
    default:
      return "neutral";
  }
}

export function KpiTile({
  label,
  value,
  hint,
  tone = "default",
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  tone?: "default" | "success" | "warning" | "danger" | "muted";
}) {
  return (
    <div className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-1 rounded-xl border px-4 py-3">
      <span className="text-on-surface-variant text-xs font-semibold">{label}</span>
      <span
        className={cn(
          "text-2xl font-bold tabular-nums",
          tone === "success" && "text-success",
          tone === "warning" && "text-warning",
          tone === "danger" && "text-danger",
          tone === "muted" && "text-on-surface-variant text-base font-semibold",
          tone === "default" && "text-on-surface",
        )}
      >
        {value}
      </span>
      {hint && <span className="text-on-surface-variant text-xs">{hint}</span>}
    </div>
  );
}

export function InfoBanner({
  icon,
  title,
  children,
  tone = "info",
}: {
  icon?: ReactNode;
  title?: string;
  children: ReactNode;
  tone?: "info" | "warning";
}) {
  return (
    <div
      className={cn(
        "flex items-start gap-3 rounded-xl border px-4 py-3 text-sm",
        tone === "warning"
          ? "border-amber-500/30 bg-amber-500/10 text-on-surface"
          : "bg-surface-container-low border-outline-variant/60 text-on-surface-variant",
      )}
    >
      {icon && <span className="mt-0.5 shrink-0">{icon}</span>}
      <div>
        {title && <p className="text-on-surface font-semibold">{title}</p>}
        <div>{children}</div>
      </div>
    </div>
  );
}

export function Modal({
  open,
  title,
  onClose,
  closeLabel,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  closeLabel: string;
  children: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4">
      <div
        role="dialog"
        aria-modal
        aria-label={title}
        className="bg-surface text-on-surface flex max-h-[92dvh] w-full flex-col overflow-hidden rounded-t-2xl shadow-xl sm:max-w-lg sm:rounded-2xl"
      >
        <div className="border-outline-variant/30 flex items-center justify-between border-b px-5 py-4">
          <h2 className="text-base font-bold">{title}</h2>
          <button type="button" onClick={onClose} aria-label={closeLabel} className="text-on-surface-variant">
            <X size={18} />
          </button>
        </div>
        <div className="overflow-y-auto px-5 py-4">{children}</div>
      </div>
    </div>
  );
}

export const fieldClass =
  "bg-surface-container-low text-on-surface border-outline-variant/50 focus:border-primary w-full rounded-lg border px-3 py-2 text-sm outline-none disabled:opacity-60";

export function FormField({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-on-surface text-sm font-semibold">{label}</span>
      {children}
      {hint && <span className="text-on-surface-variant text-xs">{hint}</span>}
    </label>
  );
}

export function NoticeBar({ notice }: { notice: { tone: "success" | "error"; text: string } | null }) {
  if (!notice) return null;
  return (
    <div
      role="status"
      className={cn(
        "rounded-xl border px-4 py-3 text-sm",
        notice.tone === "success"
          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700"
          : "border-red-500/30 bg-red-500/10 text-red-600",
      )}
    >
      {notice.text}
    </div>
  );
}
