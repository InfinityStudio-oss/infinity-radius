"use client";

import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { cn } from "@infinity-radius/ui";

export const TOPBAR_ICON_BUTTON =
  "text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface relative inline-flex h-9 min-w-9 items-center justify-center gap-1.5 rounded-lg px-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500";

interface PopoverProps {
  /** Accessible name for the trigger (also its tooltip). */
  label: string;
  trigger: ReactNode;
  children: (close: () => void) => ReactNode;
  align?: "left" | "right";
  panelClassName?: string;
  triggerClassName?: string;
  onOpenChange?: (open: boolean) => void;
}

/**
 * Button + dropdown panel. Escape or a click outside closes it and returns
 * focus to the trigger. The panel is a labelled region (menus inside use
 * real buttons/links, so keyboard users Tab through them normally).
 */
export function Popover({
  label,
  trigger,
  children,
  align = "right",
  panelClassName,
  triggerClassName,
  onOpenChange,
}: PopoverProps) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const triggerId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  function setOpenState(next: boolean) {
    setOpen(next);
    onOpenChange?.(next);
  }

  // Focus returns via the trigger's id (not a ref) so this callback is safe
  // to hand to render-prop children.
  const close = useCallback(() => {
    setOpen(false);
    onOpenChange?.(false);
    document.getElementById(triggerId)?.focus();
  }, [onOpenChange, triggerId]);

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        onOpenChange?.(false);
        triggerRef.current?.focus();
      }
    }
    function onPointer(event: MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
        onOpenChange?.(false);
      }
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open, onOpenChange]);

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        aria-label={label}
        title={label}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpenState(!open)}
        className={cn(TOPBAR_ICON_BUTTON, open && "bg-surface-container-high text-on-surface", triggerClassName)}
      >
        {trigger}
      </button>
      {open && (
        <div
          id={panelId}
          role="region"
          aria-label={label}
          className={cn(
            "bg-surface-container-low border-outline-variant absolute top-full z-50 mt-2 w-80 max-w-[calc(100vw-1.5rem)] rounded-xl border shadow-xl",
            align === "right" ? "right-0" : "left-0",
            panelClassName,
          )}
        >
          {children(close)}
        </div>
      )}
    </div>
  );
}
