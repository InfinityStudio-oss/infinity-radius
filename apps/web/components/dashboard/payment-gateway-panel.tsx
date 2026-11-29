"use client";

import Link from "next/link";
import { CreditCard } from "lucide-react";
import { DashboardSection, LoadingSkeleton, StatusBadge } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { GATEWAY_STATUS, type PaymentGatewaysOverview } from "@/lib/payment-gateways";
import { useStatusLabel } from "@/lib/use-status-label";

/**
 * Which gateway is collecting this tenant's payments, and whether it is
 * healthy. Hidden (not an error) for staff without access to payment
 * settings — the API refuses them, and that's expected.
 */
export function PaymentGatewayPanel() {
  const t = useTranslations("dashboard.gatewayPanel");
  const tw = useTranslations("payments.withdrawals");
  const status = useStatusLabel();
  const { state, data, error } = useApiQuery<{ data: PaymentGatewaysOverview }>("/api/v1/payment-gateways");
  if (state === "error" && error?.status === 403) return null;

  let body: React.ReactNode;
  if (state === "loading") {
    body = <LoadingSkeleton className="h-16 w-full rounded-xl" />;
  } else if (state === "error" || !data) {
    body = <p className="text-on-surface-variant text-sm">{t("unavailable")}</p>;
  } else {
    const overview = data.data;
    const own = overview.gateways.find((g) => g.is_default);
    const attention = overview.gateways.filter((g) => g.status !== "connected" && g.is_enabled).length;
    body = (
      <div className="flex flex-col gap-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-on-surface-variant text-xs uppercase tracking-wide">{t("collectingThrough")}</p>
            <p className="text-on-surface font-semibold">{own ? own.display_name : "Infinity Billing Gateway"}</p>
          </div>
          {own ? (
            <StatusBadge variant={GATEWAY_STATUS[own.status].variant} label={status("gateway", own.status)} />
          ) : (
            <StatusBadge
              variant={overview.infinity_billing.collections_enabled ? "success" : "warning"}
              label={overview.infinity_billing.collections_enabled ? t("active") : t("paused")}
            />
          )}
        </div>
        {!own && (
          <p className="text-on-surface-variant text-xs">
            {t("withdrawals", {
              status:
                overview.infinity_billing.withdrawals === "available"
                  ? tw("available")
                  : overview.infinity_billing.withdrawals === "paused"
                    ? tw("pausedShort")
                    : tw("settledDirectly"),
            })}
          </p>
        )}
        {attention > 0 && (
          <p className="text-warning text-xs">
            {t("attention", { count: attention })}
          </p>
        )}
        <Link href="/dashboard/payments/gateways" className="text-primary text-xs font-semibold hover:underline">
          {t("manage")}
        </Link>
      </div>
    );
  }

  return (
    <DashboardSection title={t("title")} description={t("description")}>
      <div className="flex items-start gap-3">
        <CreditCard size={18} className="text-on-surface-variant mt-1 shrink-0" aria-hidden="true" />
        <div className="min-w-0 flex-1">{body}</div>
      </div>
    </DashboardSection>
  );
}
