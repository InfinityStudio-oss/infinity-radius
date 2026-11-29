"use client";

import { Activity, Receipt, Router as RouterIcon, UsersRound, Wallet } from "lucide-react";
import { ErrorState, MetricCard, PageHeader, formatMoney } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";

interface TenantSummary {
  customers_total: number;
  routers_total: number;
  routers_online: number;
  active_subscriptions: number;
  transactions_total: number;
  wallet_balance: string;
}

export default function ReportsPage() {
  const t = useTranslations("lists.reports");
  const { state, data, error, refetch } = useApiQuery<{ data: TenantSummary }>("/api/v1/reports/summary");
  const header = (
    <PageHeader title={t("title")} description={t("description")} />
  );

  if (state === "error") {
    const forbidden = error?.status === 403;
    return (
      <div className="flex flex-col gap-6">
        {header}
        <ErrorState
          title={forbidden ? t("noAccess") : t("loadError")}
          description={forbidden ? t("noAccessBody") : error?.message}
          onRetry={forbidden ? undefined : refetch}
        />
      </div>
    );
  }

  const s = data?.data;
  const status = s ? "ok" : "no_data";

  return (
    <div className="flex flex-col gap-6">
      {header}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <MetricCard label={t("customers")} icon={<UsersRound size={18} />} status={status} value={s?.customers_total} />
        <MetricCard
          label={t("activeSubscriptions")}
          icon={<Activity size={18} />}
          status={status}
          value={s?.active_subscriptions}
        />
        <MetricCard label={t("paymentsRecorded")} icon={<Receipt size={18} />} status={status} value={s?.transactions_total} />
        <MetricCard
          label={t("routersOnline")}
          icon={<RouterIcon size={18} />}
          status={status}
          value={s ? `${s.routers_online} / ${s.routers_total}` : undefined}
          progress={s && s.routers_total > 0 ? s.routers_online / s.routers_total : undefined}
        />
        <MetricCard
          label={t("walletBalance")}
          icon={<Wallet size={18} />}
          accent="primary"
          status={status}
          value={s ? (formatMoney(s.wallet_balance, "TZS") ?? undefined) : undefined}
        />
      </div>
    </div>
  );
}
