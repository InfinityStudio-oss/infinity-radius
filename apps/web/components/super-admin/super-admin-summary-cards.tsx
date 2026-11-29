"use client";

import {
  Activity,
  AlertTriangle,
  Banknote,
  Building2,
  Coins,
  Router,
  Scale,
  UserX,
} from "lucide-react";
import {
  DashboardMetricCard,
  DashboardMetricGridSkeleton,
  ErrorState,
  formatMoney,
  type MetricStatus,
} from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";

interface MetricValue {
  status: MetricStatus;
  value: number | string | null;
  caption: string | null;
}

export interface SuperAdminSummary {
  active_tenants: number;
  suspended_tenants: number;
  routers_total: number;
  routers_online: number;
  radius_active_sessions: number;
  collections_today_tzs: string;
  pending_payouts: number;
  pending_payouts_amount_tzs: string;
  failed_webhooks: number;
  reconciliation_exceptions: MetricValue;
}

interface SuperAdminSummaryResponse {
  success: boolean;
  data: SuperAdminSummary;
}

/** The 9 real, platform-wide KPI cards — see
 * GET /api/v1/super-admin/dashboard-summary. Every value is a real
 * COUNT()/SUM() across every tenant; 0 is a legitimate, honestly-rendered
 * answer on a brand-new platform. reconciliation_exceptions has no
 * backing table yet, so it renders "Not configured" rather than a
 * fabricated 0 — see the backend's module docstring. */
export function SuperAdminSummaryCards() {
  const t = useTranslations("admin.summary");
  const { state, data, error, refetch } = useApiQuery<SuperAdminSummaryResponse>(
    "/api/v1/super-admin/dashboard-summary",
  );

  if (state === "loading") {
    return (
      <DashboardMetricGridSkeleton
        count={9}
        className="grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5"
      />
    );
  }

  if (state === "error" || !data) {
    return (
      <ErrorState
        title={t("loadError")}
        description={error?.message}
        onRetry={refetch}
      />
    );
  }

  const summary = data.data;
  const pendingAmount = formatMoney(summary.pending_payouts_amount_tzs);
  const cardClassName = "shadow-sm hover:shadow-md";

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
      <DashboardMetricCard
        label={t("activeTenants")}
        icon={<Building2 size={14} />}
        accent="primary"
        status="ok"
        value={summary.active_tenants}
        caption={t("currentlyActive")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("suspendedTenants")}
        icon={<UserX size={14} />}
        accent="warning"
        status="ok"
        value={summary.suspended_tenants}
        caption={t("currentlySuspended")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("routerFleet")}
        icon={<Router size={14} />}
        accent="tertiary"
        status="ok"
        value={summary.routers_total}
        caption={t("provisioned")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("onlineRouters")}
        icon={<Router size={14} />}
        accent="secondary"
        status="ok"
        format="raw"
        value={`${summary.routers_online} / ${summary.routers_total}`}
        caption={t("ofFleet")}
        progress={summary.routers_total > 0 ? summary.routers_online / summary.routers_total : 0}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("radiusSessions")}
        icon={<Activity size={14} />}
        accent="secondary"
        status="ok"
        value={summary.radius_active_sessions}
        caption={t("onlineNow")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("collectionsToday")}
        icon={<Coins size={14} />}
        accent="primary"
        status="ok"
        format="money"
        value={summary.collections_today_tzs}
        caption={t("sinceMidnight")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("pendingPayouts")}
        icon={<Banknote size={14} />}
        accent="warning"
        status="ok"
        value={summary.pending_payouts}
        caption={pendingAmount ? t("awaitingAmount", { amount: pendingAmount }) : t("awaiting")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("failedWebhooks")}
        icon={<AlertTriangle size={14} />}
        accent="danger"
        status="ok"
        value={summary.failed_webhooks}
        caption={t("verificationRejected")}
        className={cardClassName}
        compact
      />
      <DashboardMetricCard
        label={t("reconciliationExceptions")}
        icon={<Scale size={14} />}
        accent="tertiary"
        status={summary.reconciliation_exceptions.status}
        value={summary.reconciliation_exceptions.value ?? undefined}
        className={cardClassName}
        compact
      />
    </div>
  );
}
