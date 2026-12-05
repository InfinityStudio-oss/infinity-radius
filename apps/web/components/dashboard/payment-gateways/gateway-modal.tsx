"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

interface GatewayModalProps {
  open: boolean;
  title: string;
  description?: string;
  /** Shown beside the title, e.g. the provider logo. */
  icon?: ReactNode;
  /** "dialog": centered from `sm` up. "drawer": full-height panel on the right from `sm` up. */
  variant?: "dialog" | "drawer";
  onClose: () => void;
  children: ReactNode;
}

/** Bottom sheet on mobile; a centered dialog or a right-hand drawer from `sm` up. Escape closes. */
export function GatewayModal({ open, title, description, icon, variant = "dialog", onClose, children }: GatewayModalProps) {
  const titleId = useId();
  const panelRef = useRef<HTMLDivElement>(null);
  // Latest onClose without re-running effects: callers often pass a new
  // function every render, and re-running the focus effect on each
  // keystroke would yank focus out of the field being typed in.
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onCloseRef.current();
    }
    document.addEventListener("keydown", onKey);
    panelRef.current?.focus(); // once, when the dialog opens
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  if (!open) return null;

  return (
    <div
      className={
        variant === "drawer"
          ? "fixed inset-0 z-50 flex items-end justify-center bg-black/50 sm:items-stretch sm:justify-end"
          : "fixed inset-0 z-50 flex items-end justify-center bg-black/50 p-0 sm:items-center sm:p-4"
      }
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={
          variant === "drawer"
            ? "bg-surface-container-low border-outline-variant/60 max-h-[92vh] w-full overflow-y-auto rounded-t-2xl p-5 outline-none sm:h-full sm:max-h-none sm:max-w-md sm:rounded-none sm:rounded-l-2xl sm:border-l sm:p-6"
            : "bg-surface-container-low max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-2xl p-5 outline-none sm:rounded-2xl sm:p-6"
        }
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <div className="flex min-w-0 items-center gap-3">
            {icon}
            <div className="min-w-0">
              <h2 id={titleId} className="text-on-surface text-lg font-semibold">
                {title}
              </h2>
              {description && <p className="text-on-surface-variant mt-1 text-sm">{description}</p>}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="text-on-surface-variant hover:text-on-surface rounded-md p-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
