"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ErrorState, LoadingSkeletonCard, PageHeader, cn } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { FormField, KpiTile } from "@/components/network/network-ui";
import {
  ADMIN_SUBSCRIPTIONS_BASE as BASE,
  money,
  queryString,
  type RevenueReport,
} from "@/lib/platform-subscription-admin";
import {
  SubscriptionAdminTabs,
  Table,
  fieldClass,
  td,
} from "@/components/subscription/admin/admin-ui";

function monthLabel(ym: string, locale: string): string {
  const [y = 1970, m = 1] = ym.split("-").map(Number);
  return new Intl.DateTimeFormat(locale === "sw" ? "sw-TZ" : "en-GB", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, 1)));
}

/** Platform Admin → Reports → Subscription Revenue. Completed platform payments only. */
export function SubscriptionRevenueReport() {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const q = useApiQuery<ApiEnvelope<RevenueReport>>(
    `${BASE}/revenue${queryString({ date_from: from, date_to: to })}`,
  );
  const r = q.data?.data;
  const peak = Math.max(1, ...(r?.by_month ?? []).map((m) => Number(m.revenue_tzs)));

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("revenue.title")} description={t("revenue.description")} />
      <SubscriptionAdminTabs />
      <p className="text-on-surface-variant text-xs">{t("common.separateNote")}</p>
      <div className="grid max-w-md grid-cols-2 gap-2">
        <FormField label={t("revenue.from")}>
          <input
            type="date"
            className={fieldClass}
            value={from || r?.date_from || ""}
            onChange={(e) => setFrom(e.target.value)}
          />
        </FormField>
        <FormField label={t("revenue.to")}>
          <input
            type="date"
            className={fieldClass}
            value={to || r?.date_to || ""}
            onChange={(e) => setTo(e.target.value)}
          />
        </FormField>
      </div>
      {q.state === "loading" ? (
        <LoadingSkeletonCard />
      ) : q.state === "error" || !r ? (
        <ErrorState
          title={q.error?.status === 403 ? t("common.noAccess") : t("common.loadError")}
          onRetry={q.refetch}
        />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <KpiTile label={t("revenue.kpi.gross")} value={money(r.gross_revenue_tzs)} />
            <KpiTile label={t("revenue.kpi.count")} value={r.payments_count} />
            <KpiTile label={t("revenue.kpi.newPaid")} value={r.new_paid_tenants} tone="success" />
            <KpiTile label={t("revenue.kpi.renewals")} value={r.renewals} />
            <KpiTile
              label={t("revenue.kpi.avgDuration")}
              value={
                r.average_paid_duration_months
                  ? t("revenue.avgMonths", {
                      value: Number(r.average_paid_duration_months).toFixed(1),
                    })
                  : "—"
              }
            />
          </div>
          {r.payments_count === 0 ? (
            <p className="text-on-surface-variant text-sm">{t("revenue.empty")}</p>
          ) : (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
              <section className="flex flex-col gap-3">
                <h2 className="text-on-surface text-base font-bold">{t("revenue.byPlan")}</h2>
                <Table
                  head={[
                    t("revenue.col.plan"),
                    t("revenue.col.payments"),
                    t("revenue.col.revenue"),
                  ]}
                  minWidth={400}
                >
                  {r.by_plan.map((p) => (
                    <tr key={p.plan_code}>
                      <td className={cn(td, "font-semibold")}>{p.plan_label}</td>
                      <td className={cn(td, "tabular-nums")}>{p.payments}</td>
                      <td className={cn(td, "tabular-nums")}>{money(p.revenue_tzs)}</td>
                    </tr>
                  ))}
                </Table>
              </section>
              <section className="flex flex-col gap-3">
                <h2 className="text-on-surface text-base font-bold">{t("revenue.byMonth")}</h2>
                <Table
                  head={[
                    t("revenue.col.month"),
                    t("revenue.col.payments"),
                    t("revenue.col.revenue"),
                  ]}
                  minWidth={400}
                >
                  {r.by_month.map((m) => (
                    <tr key={m.month}>
                      <td className={cn(td, "whitespace-nowrap font-semibold")}>
                        {monthLabel(m.month, locale)}
                      </td>
                      <td className={cn(td, "tabular-nums")}>{m.payments}</td>
                      <td className={td}>
                        <div className="flex items-center gap-2">
                          <span className="tabular-nums">{money(m.revenue_tzs)}</span>
                          <span
                            aria-hidden
                            className="bg-primary/70 h-2 rounded-full"
                            style={{
                              width: `${Math.max(4, (Number(m.revenue_tzs) / peak) * 120)}px`,
                            }}
                          />
                        </div>
                      </td>
                    </tr>
                  ))}
                </Table>
              </section>
            </div>
          )}
        </>
      )}
    </div>
  );
}
