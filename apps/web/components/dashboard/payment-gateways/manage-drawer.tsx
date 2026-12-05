"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowRight, ReceiptText } from "lucide-react";
import type { ProviderDef, TenantGateway } from "@/lib/payment-gateways";
import { GatewayModal } from "./gateway-modal";
import { TenantGatewayCard, type GatewayCardActions } from "./gateway-cards";
import { ProviderLogo } from "./provider-logo";

interface ManageDrawerProps {
  provider: Pick<ProviderDef, "key" | "name" | "monogram"> | null;
  /** The tenant's integrations with this provider (one per environment). */
  gateways: TenantGateway[];
  canManage: boolean;
  busyActionFor: (gateway: TenantGateway) => string | null;
  actionsFor: (gateway: TenantGateway) => GatewayCardActions;
  /** The page's latest notice, repeated here so results of Test/Default/
   * Disable are visible without closing the drawer. */
  notice: { tone: "success" | "error" | "info"; text: string } | null;
  onClose: () => void;
}

const NOTICE_STYLE = {
  success: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  error: "border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-300",
  info: "border-primary/30 bg-primary/10 text-on-surface",
} as const;

/**
 * Manage a connected provider: status, environment, last verified,
 * webhook, credential status, capabilities and health come from the
 * integration card; actions are Test connection, Set default, Replace
 * credentials, Disable and Disconnect (each still gated by can_manage and
 * the server's own rules).
 */
export function ManageDrawer({ provider, gateways, canManage, busyActionFor, actionsFor, notice, onClose }: ManageDrawerProps) {
  const t = useTranslations("gateways.manage");
  if (!provider || gateways.length === 0) return null;

  return (
    <GatewayModal
      open
      variant="drawer"
      title={canManage ? t("title", { name: provider.name }) : t("viewTitle", { name: provider.name })}
      icon={<ProviderLogo provider={provider} size="lg" />}
      onClose={onClose}
    >
      <div className="flex flex-col gap-4">
        {notice && (
          <p
            role={notice.tone === "error" ? "alert" : "status"}
            className={`rounded-xl border px-3 py-2 text-sm ${NOTICE_STYLE[notice.tone]}`}
          >
            {notice.text}
          </p>
        )}
        {gateways.map((gateway) => (
          <TenantGatewayCard
            key={gateway.id}
            gateway={gateway}
            canManage={canManage}
            busyAction={busyActionFor(gateway)}
            actions={actionsFor(gateway)}
          />
        ))}
        <section aria-labelledby="manage-transactions" className="bg-surface-container rounded-xl p-3">
          <h3 id="manage-transactions" className="text-on-surface flex items-center gap-1.5 text-xs font-semibold">
            <ReceiptText size={14} aria-hidden="true" /> {t("transactions")}
          </h3>
          <p className="text-on-surface-variant mt-1 text-xs">{t("transactionsBody")}</p>
          <Link
            href="/dashboard/finance/payments"
            className="text-primary mt-2 inline-flex items-center gap-1 text-xs font-semibold hover:underline"
          >
            {t("viewPayments")} <ArrowRight size={12} aria-hidden="true" />
          </Link>
        </section>
      </div>
    </GatewayModal>
  );
}
