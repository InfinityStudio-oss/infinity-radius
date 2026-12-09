"use client";

import { useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { ErrorState, LoadingSkeletonCard, PageHeader, cn } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { KpiTile } from "@/components/network/network-ui";
import { formatSubscriptionDate } from "@/lib/platform-subscription";
import {
  ADMIN_SUBSCRIPTIONS_BASE as BASE,
  money,
  queryString,
  type AdminOverview,
  type AdminPlanRow,
  type AdminTenantRow,
} from "@/lib/platform-subscription-admin";
import {
  PaymentStatusBadge,
  SubscriptionAdminTabs,
  SubscriptionStatusBadge,
  Table,
  fieldClass,
  td,
} from "@/components/subscription/admin/admin-ui";

export type { AdminOverview, AdminTenantRow };

const STATUSES = [
  "",
  "TRIAL",
  "ACTIVE",
  "EXPIRING",
  "TRIAL_EXPIRED",
  "EXPIRED",
  "SUSPENDED",
  "EXEMPT",
] as const;

/** The real platform subscription KPIs (also used on the Command Center). */
export function SubscriptionKpis({ overview }: { overview: AdminOverview }) {
  const t = useTranslations("subscriptionAdmin.overview.kpi");
  const o = overview;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
      <KpiTile label={t("revenueToday")} value={money(o.revenue_today_tzs)} />
      <KpiTile label={t("revenueMonth")} value={money(o.revenue_month_tzs)} />
      <KpiTile label={t("activePaid")} value={o.active_paid_tenants} tone="success" />
      <KpiTile label={t("trial")} value={o.trial_tenants} />
      <KpiTile
        label={t("expired")}
        value={o.expired_tenants}
        tone={o.expired_tenants ? "danger" : "default"}
      />
      <KpiTile
        label={t("expiringSoon")}
        value={o.expiring_soon_tenants}
        tone={o.expiring_soon_tenants ? "warning" : "default"}
      />
      <KpiTile
        label={t("pending")}
        value={o.pending_payments}
        tone={o.pending_payments ? "warning" : "default"}
      />
      <KpiTile
        label={t("review")}
        value={o.payments_requiring_review}
        tone={o.payments_requiring_review ? "danger" : "default"}
      />
      <KpiTile label={t("renewals")} value={o.renewals_this_month} />
      <KpiTile label={t("newPaid")} value={o.new_paid_tenants_this_month} />
      <KpiTile label={t("exempt")} value={o.exempt_tenants} tone="muted" />
      <KpiTile label={t("suspended")} value={o.suspended_tenants} tone="muted" />
    </div>
  );
}

/** Platform Admin → Subscriptions: overview metrics and every business's subscription. */
export function PlatformSubscriptionsAdmin() {
  const t = useTranslations("subscriptionAdmin");
  const tStatus = useTranslations("subscription.status");
  const locale = useLocale();
  const [status, setStatus] = useState<(typeof STATUSES)[number]>("");
  const [plan, setPlan] = useState("");
  const [search, setSearch] = useState("");
  const overview = useApiQuery<ApiEnvelope<AdminOverview>>(`${BASE}/overview`);
  const tenants = useApiQuery<ApiEnvelope<AdminTenantRow[]>>(
    `${BASE}/tenants${queryString({ status, plan, search: search.trim() })}`,
  );
  const plans = useApiQuery<ApiEnvelope<AdminPlanRow[]>>(`${BASE}/plans`);
  const o = overview.data?.data;
  const date = (iso: string | null) => formatSubscriptionDate(iso, locale) || "—";

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("overview.title")} description={t("overview.description")} />
      <SubscriptionAdminTabs />
      {o && (
        <p
          className={cn(
            "rounded-xl border px-4 py-3 text-sm",
            o.enforcement_enabled
              ? "border-emerald-500/30 bg-emerald-500/10"
              : "border-amber-500/30 bg-amber-500/10",
          )}
        >
          {o.enforcement_enabled
            ? t("overview.enforcementOn")
            : t("overview.enforcementOff", { count: o.pilot_tenants })}
        </p>
      )}
      {overview.state === "loading" ? (
        <LoadingSkeletonCard />
      ) : overview.state === "error" || !o ? (
        <ErrorState
          title={overview.error?.status === 403 ? t("common.noAccess") : t("common.loadError")}
          onRetry={overview.refetch}
        />
      ) : (
        <SubscriptionKpis overview={o} />
      )}
      <p className="text-on-surface-variant text-xs">{t("common.separateNote")}</p>

      <section className="flex flex-col gap-3">
        <div className="flex flex-col gap-2 lg:flex-row lg:items-center lg:justify-between">
          <h2 className="text-on-surface text-base font-bold">{t("tenants.title")}</h2>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              className={cn(fieldClass, "sm:w-60")}
              placeholder={t("tenants.search")}
              aria-label={t("tenants.search")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select
              className={cn(fieldClass, "sm:w-44")}
              aria-label={t("tenants.statusFilter")}
              value={status}
              onChange={(e) => setStatus(e.target.value as (typeof STATUSES)[number])}
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s ? (s === "EXEMPT" ? tStatus("LEGACY") : tStatus(s)) : t("tenants.allStatuses")}
                </option>
              ))}
            </select>
            <select
              className={cn(fieldClass, "sm:w-44")}
              aria-label={t("tenants.planFilter")}
              value={plan}
              onChange={(e) => setPlan(e.target.value)}
            >
              <option value="">{t("tenants.allPlans")}</option>
              {(plans.data?.data ?? [])
                .filter((p) => !p.is_custom)
                .map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.label}
                  </option>
                ))}
            </select>
          </div>
        </div>
        {tenants.state === "error" ? (
          <ErrorState title={t("common.loadError")} onRetry={tenants.refetch} />
        ) : (
          <Table
            minWidth={1400}
            head={[
              t("tenants.col.tenant"),
              t("tenants.col.owner"),
              t("tenants.col.phone"),
              t("tenants.col.status"),
              t("tenants.col.plan"),
              t("tenants.col.period"),
              t("tenants.col.amountPaid"),
              t("tenants.col.start"),
              t("tenants.col.end"),
              t("tenants.col.lastPayment"),
              t("tenants.col.paymentStatus"),
              t("tenants.col.daysRemaining"),
              t("tenants.col.actions"),
            ]}
          >
            {(tenants.data?.data ?? []).map((row) => (
              <tr key={row.tenant_id}>
                <td className={cn(td, "font-semibold")}>{row.tenant_name}</td>
                <td className={td}>{row.owner_name ?? "—"}</td>
                <td className={cn(td, "whitespace-nowrap")}>{row.phone ?? "—"}</td>
                <td className={td}>
                  <SubscriptionStatusBadge status={row.status} exempt={row.exempt} />
                </td>
                <td className={td}>
                  {row.plan_label ?? "—"}
                  {row.plan_is_custom && (
                    <span className="text-on-surface-variant ml-1 text-xs">
                      ({t("common.custom")})
                    </span>
                  )}
                  {row.scheduled_plan_code && (
                    <p className="text-on-surface-variant text-xs">
                      {t("tenants.scheduled", {
                        plan: row.scheduled_plan_code,
                        date: date(row.scheduled_plan_effective_at),
                      })}
                    </p>
                  )}
                </td>
                <td className={td}>
                  {row.billing_period_months
                    ? t("common.months", { count: row.billing_period_months })
                    : "—"}
                </td>
                <td className={cn(td, "tabular-nums")}>
                  {row.last_payment_amount_tzs ? money(row.last_payment_amount_tzs) : "—"}
                </td>
                <td className={td}>{date(row.current_period_start)}</td>
                <td className={td}>{date(row.current_period_end ?? row.trial_ends_at)}</td>
                <td className={td}>{date(row.last_payment_at)}</td>
                <td className={td}>
                  <PaymentStatusBadge status={row.last_payment_status} />
                </td>
                <td className={cn(td, "tabular-nums")}>{row.days_remaining ?? "—"}</td>
                <td className={td}>
                  <Link
                    href={`/super-admin/tenants/${row.tenant_id}#platform-subscription`}
                    className="text-primary text-xs font-semibold"
                  >
                    {t("tenants.manage")}
                  </Link>
                </td>
              </tr>
            ))}
          </Table>
        )}
        {tenants.state === "success" && (tenants.data?.data ?? []).length === 0 && (
          <p className="text-on-surface-variant text-sm">{t("tenants.empty")}</p>
        )}
      </section>
    </div>
  );
}
