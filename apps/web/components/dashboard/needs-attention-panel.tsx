"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { AlertOctagon, AlertTriangle, CheckCircle2, ChevronRight, Info } from "lucide-react";
import { DashboardListSkeleton, ErrorState } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";

export type AttentionSeverity = "critical" | "warning" | "info";

export interface AttentionItem {
  code: string;
  severity: AttentionSeverity;
  count: number;
  href: string;
}

interface AttentionResponse {
  success: boolean;
  data: AttentionItem[];
}

/** Codes the API emits (app/services/dashboard.py::attention). An unknown
 * code is skipped rather than shown as a raw machine key. */
const KNOWN_CODES = new Set([
  "collections_requires_review",
  "withdrawals_ambiguous",
  "activation_requires_review",
  "gateway_unavailable",
  "failed_transactions_today",
  "routers_offline",
  "subscriptions_expiring",
  "withdrawals_pending",
]);

const SEVERITY_STYLE: Record<AttentionSeverity, { icon: typeof Info; className: string }> = {
  critical: { icon: AlertOctagon, className: "text-danger bg-danger/10" },
  warning: { icon: AlertTriangle, className: "text-warning bg-warning/10" },
  info: { icon: Info, className: "text-tertiary bg-tertiary/10" },
};

/**
 * "Needs Attention" — only real conditions from GET /dashboard/attention,
 * each linking to the page where it can be resolved. Severity is conveyed
 * by icon shape and a text label, never by colour alone.
 */
export function NeedsAttentionPanel() {
  const t = useTranslations("dashboard.attention");
  const { state, data, error, refetch } = useApiQuery<AttentionResponse>("/api/v1/dashboard/attention");

  if (state === "loading") return <DashboardListSkeleton rows={3} />;
  if (state === "error" || !data) {
    return <ErrorState title={t("loadError")} description={error?.message} onRetry={refetch} />;
  }

  const items = data.data.filter((item) => KNOWN_CODES.has(item.code));
  if (items.length === 0) {
    return (
      <div className="flex items-center gap-3 rounded-lg px-1 py-2" role="status">
        <span className="bg-success/10 text-success rounded-lg p-2">
          <CheckCircle2 size={18} aria-hidden="true" />
        </span>
        <div>
          <p className="text-on-surface text-sm font-semibold">{t("allGood")}</p>
          <p className="text-on-surface-variant text-xs">{t("allGoodBody")}</p>
        </div>
      </div>
    );
  }

  return (
    <ul className="flex flex-col gap-1.5" aria-label={t("listLabel")}>
      {items.map((item) => {
        const style = SEVERITY_STYLE[item.severity] ?? SEVERITY_STYLE.info;
        const Icon = style.icon;
        return (
          <li key={item.code}>
            <Link
              href={item.href}
              className="hover:bg-surface-container focus-visible:ring-primary group flex items-center gap-3 rounded-lg px-2 py-2 outline-none focus-visible:ring-2"
            >
              <span className={`shrink-0 rounded-lg p-1.5 ${style.className}`}>
                <Icon size={16} aria-hidden="true" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="text-on-surface block text-sm font-medium">
                  {t(`items.${item.code}`, { count: item.count })}
                </span>
                <span className="text-on-surface-variant block text-xs">{t(`severity.${item.severity}`)}</span>
              </span>
              <ChevronRight
                size={16}
                className="text-on-surface-variant shrink-0 transition-transform group-hover:translate-x-0.5"
                aria-hidden="true"
              />
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
