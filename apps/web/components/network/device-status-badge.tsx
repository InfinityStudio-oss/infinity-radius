"use client";

import { useTranslations } from "next-intl";
import { AlertTriangle, CheckCircle2, CircleHelp, Loader2, RefreshCw, Wrench, XCircle } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import type { DeviceStatus } from "@/lib/device-status";

const STYLE: Record<DeviceStatus, { icon: typeof CheckCircle2; className: string }> = {
  ONLINE: { icon: CheckCircle2, className: "bg-success/10 text-success" },
  OFFLINE: { icon: XCircle, className: "bg-danger/10 text-danger" },
  DEGRADED: { icon: AlertTriangle, className: "bg-warning/10 text-warning" },
  PROVISIONING: { icon: Loader2, className: "bg-primary/10 text-primary" },
  SYNC_PENDING: { icon: RefreshCw, className: "bg-primary/10 text-primary" },
  SETUP_REQUIRED: { icon: Wrench, className: "bg-warning/10 text-warning" },
  UNKNOWN: { icon: CircleHelp, className: "bg-surface-container-high text-on-surface-variant" },
};

/** Icon + localized word, so status never depends on colour alone. */
export function DeviceStatusBadge({ status, className }: { status: DeviceStatus; className?: string }) {
  const t = useTranslations("network.deviceStatus");
  const { icon: Icon, className: tone } = STYLE[status];
  return (
    <span
      data-status={status}
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold",
        tone,
        className,
      )}
    >
      <Icon size={12} aria-hidden />
      {t(status)}
    </span>
  );
}
