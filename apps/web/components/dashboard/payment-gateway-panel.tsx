"use client";

import Link from "next/link";
import { CreditCard } from "lucide-react";
import { DashboardSection, LoadingSkeleton, StatusBadge } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { GATEWAY_STATUS, WITHDRAWALS_LABEL, type PaymentGatewaysOverview } from "@/lib/payment-gateways";

/**
 * Which gateway is collecting this tenant's payments, and whether it is
 * healthy. Hidden (not an error) for staff without access to payment
 * settings — the API refuses them, and that's expected.
 */
export function PaymentGatewayPanel() {
  const { state, data, error } = useApiQuery<{ data: PaymentGatewaysOverview }>("/api/v1/payment-gateways");
  if (state === "error" && error?.status === 403) return null;

  let body: React.ReactNode;
  if (state === "loading") {
    body = <LoadingSkeleton className="h-16 w-full rounded-xl" />;
  } else if (state === "error" || !data) {
    body = <p className="text-on-surface-variant text-sm">Gateway status is unavailable right now.</p>;
  } else {
    const overview = data.data;
    const own = overview.gateways.find((g) => g.is_default);
    const attention = overview.gateways.filter((g) => g.status !== "connected" && g.is_enabled).length;
    body = (
      <div className="flex flex-col gap-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-on-surface-variant text-xs uppercase tracking-wide">Collecting through</p>
            <p className="text-on-surface font-semibold">{own ? own.display_name : "Infinity Billing Gateway"}</p>
          </div>
          {own ? (
            <StatusBadge variant={GATEWAY_STATUS[own.status].variant} label={GATEWAY_STATUS[own.status].label} />
          ) : (
            <StatusBadge
              variant={overview.infinity_billing.collections_enabled ? "success" : "warning"}
              label={overview.infinity_billing.collections_enabled ? "Active" : "Collections paused"}
            />
          )}
        </div>
        {!own && (
          <p className="text-on-surface-variant text-xs">
            Withdrawals: {WITHDRAWALS_LABEL[overview.infinity_billing.withdrawals]}
          </p>
        )}
        {attention > 0 && (
          <p className="text-warning text-xs">
            {attention} connected gateway{attention > 1 ? "s need" : " needs"} attention.
          </p>
        )}
        <Link href="/dashboard/payments/gateways" className="text-primary text-xs font-semibold hover:underline">
          Manage payment gateways →
        </Link>
      </div>
    );
  }

  return (
    <DashboardSection title="Payment Gateway" description="Where customer payments are collected.">
      <div className="flex items-start gap-3">
        <CreditCard size={18} className="text-on-surface-variant mt-1 shrink-0" aria-hidden="true" />
        <div className="min-w-0 flex-1">{body}</div>
      </div>
    </DashboardSection>
  );
}
