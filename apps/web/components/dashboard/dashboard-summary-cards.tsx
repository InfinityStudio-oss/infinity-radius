"use client";

import { useTranslations } from "next-intl";

import { Activity, Banknote, Coins, Router, ShieldAlert, Ticket, Wallet, Wifi } from "lucide-react";
import { DashboardMetricCard, DashboardMetricGridSkeleton, ErrorState } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";

export interface DashboardSummary {
  online_users: number;
  today_collections_tzs: string;
  active_vouchers: number;
  routers_online: number;
  routers_total: number;
  failed_transactions: number;
  available_wallet_balance_tzs: string;
  today_payment_count?: number;
  yesterday_collections_tzs?: string;
  active_subscriptions?: number;
  pending_withdrawals?: number;
  pending_withdrawals_tzs?: string;
  network_monitoring_configured?: boolean;
}

interface DashboardSummaryResponse {
  success: boolean;
  data: DashboardSummary;
}

/**
 * Day-over-day change, or null when there is no valid baseline. A
 * percentage is only meaningful against a non-zero yesterday — "∞% vs
 * nothing" is not a comparison, so nothing is shown instead.
 */
export function dayOverDayPercent(today: string, yesterday: string | undefined): number | null {
  if (yesterday === undefined) return null;
  const base = Number(yesterday);
  const now = Number(today);
  if (!Number.isFinite(base) || !Number.isFinite(now) || base <= 0) return null;
  return Math.round(((now - base) / base) * 100);
}

/**
 * Two rows of four real, tenant-scoped KPIs (GET /api/v1/dashboard/summary).
 * Row 1 is "what is happening now", row 2 is "money and risk". Every value
 * is a COUNT()/SUM() over this tenant's own rows; 0 is an honest answer.
 */
export function DashboardSummaryCards() {
  const t = useTranslations("dashboard.cards");
  const { state, data, error, refetch } =
    useApiQuery<DashboardSummaryResponse>("/api/v1/dashboard/summary");

  if (state === "loading") return <DashboardMetricGridSkeleton count={8} />;

  if (state === "error" || !data) {
    return <ErrorState title={t("loadError")} description={error?.message} onRetry={refetch} />;
  }

  const s = data.data;
  const change = dayOverDayPercent(s.today_collections_tzs, s.yesterday_collections_tzs);
  const collectionsCaption =
    change !== null ? (
      <span className={change >= 0 ? "text-success" : "text-danger"}>
        {t("vsYesterday", { change: `${change > 0 ? "+" : ""}${change}%` })}
      </span>
    ) : s.today_payment_count !== undefined ? (
      t("paymentsToday", { count: s.today_payment_count })
    ) : (
      t("todaysCollectionsCaption")
    );

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="kpi-grid">
      <DashboardMetricCard
        label={t("todaysCollections")}
        icon={<Coins size={14} aria-hidden="true" />}
        accent="primary"
        status="ok"
        format="money"
        value={s.today_collections_tzs}
        caption={
          <>
            {change !== null && s.today_payment_count !== undefined && (
              <span className="block">{t("paymentsToday", { count: s.today_payment_count })}</span>
            )}
            {collectionsCaption}
          </>
        }
        compact
      />
      <DashboardMetricCard
        label={t("onlineUsers")}
        icon={<Wifi size={14} aria-hidden="true" />}
        accent="secondary"
        status="ok"
        value={s.online_users}
        caption={t("onlineUsersCaption")}
        compact
      />
      {s.active_subscriptions !== undefined && (
        <DashboardMetricCard
          label={t("activeSubscriptions")}
          icon={<Activity size={14} aria-hidden="true" />}
          accent="tertiary"
          status="ok"
          value={s.active_subscriptions}
          caption={t("activeSubscriptionsCaption")}
          compact
        />
      )}
      <DashboardMetricCard
        label={t("routersOnline")}
        icon={<Router size={14} aria-hidden="true" />}
        accent="secondary"
        status="ok"
        format="raw"
        value={`${s.routers_online} / ${s.routers_total}`}
        caption={s.routers_total === 0 ? t("routersNoneCaption") : t("routersOnlineCaption")}
        progress={s.routers_total > 0 ? s.routers_online / s.routers_total : undefined}
        compact
      />
      <DashboardMetricCard
        label={t("walletBalance")}
        icon={<Wallet size={14} aria-hidden="true" />}
        accent="primary"
        status="ok"
        format="money"
        value={s.available_wallet_balance_tzs}
        caption={t("walletBalanceCaption")}
        compact
      />
      <DashboardMetricCard
        label={t("failedTransactions")}
        icon={<ShieldAlert size={14} aria-hidden="true" />}
        accent={s.failed_transactions > 0 ? "danger" : "success"}
        status="ok"
        value={s.failed_transactions}
        caption={t("failedTransactionsCaption")}
        compact
      />
      <DashboardMetricCard
        label={t("activeVouchers")}
        icon={<Ticket size={14} aria-hidden="true" />}
        accent="tertiary"
        status="ok"
        value={s.active_vouchers}
        caption={t("activeVouchersCaption")}
        compact
      />
      {s.pending_withdrawals !== undefined && (
        <DashboardMetricCard
          label={t("pendingWithdrawals")}
          icon={<Banknote size={14} aria-hidden="true" />}
          accent={s.pending_withdrawals > 0 ? "warning" : "primary"}
          status="ok"
          value={s.pending_withdrawals}
          caption={
            s.pending_withdrawals > 0 && s.pending_withdrawals_tzs
              ? t("pendingWithdrawalsAmount", {
                  amount: `TZS ${new Intl.NumberFormat("en-TZ", { maximumFractionDigits: 0 }).format(Number(s.pending_withdrawals_tzs))}`,
                })
              : t("pendingWithdrawalsCaption")
          }
          compact
        />
      )}
    </div>
  );
}
