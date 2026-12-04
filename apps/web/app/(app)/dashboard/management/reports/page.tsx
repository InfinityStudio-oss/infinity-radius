"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Download, Info, Loader2 } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  EmptyChartState,
  ErrorState,
  FilterBar,
  FilterPill,
  LoadingSkeleton,
  PageHeader,
  formatMoney,
} from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { clientEnv } from "@/lib/env";
import { formatBytes } from "@/lib/format";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { queryString } from "@/lib/network";
import { InfoBanner, KpiTile, fieldClass } from "@/components/network/network-ui";

/** Mirrors apps/api/app/schemas/report_overview.py. */
interface ReportOverview {
  range: { key: string; start_date: string; end_date: string; timezone: string };
  revenue: {
    total: string;
    count: number;
    infinity_gateway: string;
    own_gateway: string;
    captive_portal: string;
    manual_collections: string;
    daily: { date: string; amount: string; count: number }[];
  };
  payments: { completed: number; pending: number; under_review: number; failed: number };
  customers: { new: number; total: number };
  subscriptions: { activated: number; active_now: number; expired: number };
  vouchers: { generated: number; redeemed: number; unused_now: number };
  sessions: { accounting_connected: boolean; started: number; traffic_bytes: number };
  routers: { total: number; online: number; offline: number; unknown: number };
  gateways: { provider: string; count: number; amount: string }[];
  withdrawals: { requested: number; successful: number; successful_amount: string; in_progress: number; failed: number };
}

const PRESETS = ["today", "yesterday", "7d", "30d", "month", "custom"] as const;
type Preset = (typeof PRESETS)[number];
const EXPORTS = ["payments", "subscriptions", "vouchers", "withdrawals", "customers"] as const;

const money = (value: string | number) => formatMoney(value) ?? "—";

function RevenueTooltip({
  active,
  payload,
  label,
  paymentsLabel,
}: {
  active?: boolean;
  payload?: { value: number; payload: { count: number } }[];
  label?: string;
  paymentsLabel: string;
}) {
  const point = payload?.[0];
  if (!active || !point) return null;
  return (
    <div className="bg-surface-container-high border-outline-variant rounded-lg border px-3 py-2 text-xs shadow-lg">
      <p className="text-on-surface-variant">{label}</p>
      <p className="text-on-surface font-mono font-semibold">{money(point.value)}</p>
      <p className="text-on-surface-variant">
        {paymentsLabel}: {point.payload.count}
      </p>
    </div>
  );
}

export default function ReportsPage() {
  const t = useTranslations("reports");
  const { token } = useAccessToken();
  const [preset, setPreset] = useState<Preset>("30d");
  const [customDraft, setCustomDraft] = useState({ start: "", end: "" });
  const [custom, setCustom] = useState<{ start: string; end: string } | null>(null);
  const [exporting, setExporting] = useState<string | null>(null);
  const [exportError, setExportError] = useState(false);

  const rangeParams =
    preset === "custom"
      ? custom
        ? { range: "custom", start: custom.start, end: custom.end }
        : null
      : { range: preset };
  const query = useApiQuery<ApiEnvelope<ReportOverview>>(
    rangeParams ? `/api/v1/reports/overview${queryString(rangeParams)}` : null,
  );
  const data = query.data?.data ?? null;

  async function download(category: (typeof EXPORTS)[number]) {
    if (!rangeParams) return;
    setExporting(category);
    setExportError(false);
    try {
      // Authenticated fetch, then a local blob: the CSV never travels via a
      // URL carrying the access token.
      const response = await fetch(
        `${clientEnv.NEXT_PUBLIC_API_BASE_URL}/api/v1/reports/export${queryString({ ...rangeParams, category })}`,
        { headers: { Authorization: `Bearer ${token ?? ""}` } },
      );
      if (!response.ok) throw new Error(String(response.status));
      const blob = await response.blob();
      const disposition = response.headers.get("content-disposition") ?? "";
      const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? `${category}.csv`;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      setExportError(true);
    } finally {
      setExporting(null);
    }
  }

  const customValid =
    customDraft.start &&
    customDraft.end &&
    customDraft.start <= customDraft.end &&
    (new Date(customDraft.end).getTime() - new Date(customDraft.start).getTime()) / 86_400_000 < 366;

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={t("description")} />

      <div className="flex flex-col gap-3">
        <FilterBar>
          {PRESETS.map((p) => (
            <FilterPill key={p} active={preset === p} onClick={() => setPreset(p)}>
              {t(`range.${p}`)}
            </FilterPill>
          ))}
        </FilterBar>
        {preset === "custom" && (
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-xs font-semibold">
              {t("range.from")}
              <input
                type="date"
                className={fieldClass}
                value={customDraft.start}
                onChange={(e) => setCustomDraft({ ...customDraft, start: e.target.value })}
              />
            </label>
            <label className="flex flex-col gap-1 text-xs font-semibold">
              {t("range.to")}
              <input
                type="date"
                className={fieldClass}
                value={customDraft.end}
                onChange={(e) => setCustomDraft({ ...customDraft, end: e.target.value })}
              />
            </label>
            <button
              type="button"
              disabled={!customValid}
              onClick={() => setCustom({ ...customDraft })}
              className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
            >
              {t("range.apply")}
            </button>
            {!customValid && (customDraft.start || customDraft.end) && (
              <span className="text-xs text-red-600">{t("range.invalid")}</span>
            )}
          </div>
        )}
        {data && (
          <p className="text-on-surface-variant text-xs">
            {t("range.showing", { start: data.range.start_date, end: data.range.end_date })}
          </p>
        )}
      </div>

      {!rangeParams ? null : !data ? (
        query.state === "error" ? (
          <ErrorState
            title={t("loadError")}
            description={query.error?.status === 403 ? t("noAccess") : query.error?.message}
            onRetry={query.refetch}
          />
        ) : (
          <LoadingSkeleton className="h-96 w-full rounded-2xl" />
        )
      ) : (
        <>
          <Section title={t("revenue.title")}>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
              <KpiTile label={t("revenue.total")} value={money(data.revenue.total)} hint={t("revenue.count", { count: data.revenue.count })} />
              <KpiTile label={t("revenue.infinity")} value={money(data.revenue.infinity_gateway)} hint={t("revenue.infinityHint")} />
              <KpiTile label={t("revenue.own")} value={money(data.revenue.own_gateway)} hint={t("revenue.ownHint")} />
              <KpiTile label={t("revenue.captive")} value={money(data.revenue.captive_portal)} />
              <KpiTile label={t("revenue.manual")} value={money(data.revenue.manual_collections)} />
            </div>
            <RevenueChart daily={data.revenue.daily} />
          </Section>

          <div className="grid gap-5 lg:grid-cols-2">
            <Section title={t("payments.title")}>
              <div className="grid grid-cols-2 gap-3">
                <KpiTile label={t("payments.completed")} value={data.payments.completed} tone="success" />
                <KpiTile label={t("payments.pending")} value={data.payments.pending} />
                <KpiTile label={t("payments.underReview")} value={data.payments.under_review} tone={data.payments.under_review ? "warning" : "default"} />
                <KpiTile label={t("payments.failed")} value={data.payments.failed} tone={data.payments.failed ? "danger" : "default"} />
              </div>
            </Section>
            <Section title={t("gateways.title")}>
              {data.gateways.length === 0 ? (
                <p className="text-on-surface-variant text-sm">{t("gateways.empty")}</p>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-on-surface-variant text-left text-xs">
                      <th className="pb-2 font-semibold">{t("gateways.provider")}</th>
                      <th className="pb-2 text-right font-semibold">{t("gateways.count")}</th>
                      <th className="pb-2 text-right font-semibold">{t("gateways.amount")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-outline-variant/30 divide-y">
                    {data.gateways.map((g) => (
                      <tr key={g.provider}>
                        <td className="text-on-surface py-2 font-medium">{g.provider.replace(/_/g, " ")}</td>
                        <td className="py-2 text-right tabular-nums">{g.count}</td>
                        <td className="py-2 text-right font-mono tabular-nums">{money(g.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Section>
          </div>

          <div className="grid gap-5 lg:grid-cols-3">
            <Section title={t("customers.title")}>
              <div className="grid grid-cols-2 gap-3">
                <KpiTile label={t("customers.new")} value={data.customers.new} />
                <KpiTile label={t("customers.total")} value={data.customers.total} />
              </div>
            </Section>
            <Section title={t("subscriptions.title")}>
              <div className="grid grid-cols-3 gap-3">
                <KpiTile label={t("subscriptions.activated")} value={data.subscriptions.activated} />
                <KpiTile label={t("subscriptions.activeNow")} value={data.subscriptions.active_now} tone="success" />
                <KpiTile label={t("subscriptions.expired")} value={data.subscriptions.expired} />
              </div>
            </Section>
            <Section title={t("vouchers.title")}>
              <div className="grid grid-cols-3 gap-3">
                <KpiTile label={t("vouchers.generated")} value={data.vouchers.generated} />
                <KpiTile label={t("vouchers.redeemed")} value={data.vouchers.redeemed} />
                <KpiTile label={t("vouchers.unusedNow")} value={data.vouchers.unused_now} />
              </div>
            </Section>
          </div>

          <div className="grid gap-5 lg:grid-cols-3">
            <Section title={t("sessions.title")}>
              {data.sessions.accounting_connected ? (
                <div className="grid grid-cols-2 gap-3">
                  <KpiTile label={t("sessions.started")} value={data.sessions.started} />
                  <KpiTile label={t("sessions.traffic")} value={formatBytes(data.sessions.traffic_bytes)} />
                </div>
              ) : (
                <InfoBanner icon={<Info size={16} />}>{t("sessions.notConnected")}</InfoBanner>
              )}
            </Section>
            <Section title={t("routers.title")}>
              <div className="grid grid-cols-2 gap-3">
                <KpiTile label={t("routers.total")} value={data.routers.total} />
                <KpiTile label={t("routers.online")} value={data.routers.online} tone="success" />
                <KpiTile label={t("routers.offline")} value={data.routers.offline} tone={data.routers.offline ? "danger" : "default"} />
                <KpiTile label={t("routers.unknown")} value={data.routers.unknown} />
              </div>
            </Section>
            <Section title={t("withdrawals.title")}>
              <div className="grid grid-cols-2 gap-3">
                <KpiTile label={t("withdrawals.successfulAmount")} value={money(data.withdrawals.successful_amount)} />
                <KpiTile label={t("withdrawals.successful")} value={data.withdrawals.successful} tone="success" />
                <KpiTile label={t("withdrawals.inProgress")} value={data.withdrawals.in_progress} />
                <KpiTile label={t("withdrawals.failed")} value={data.withdrawals.failed} tone={data.withdrawals.failed ? "danger" : "default"} />
              </div>
            </Section>
          </div>

          <Section title={t("export.title")}>
            <p className="text-on-surface-variant mb-3 text-xs">{t("export.hint")}</p>
            <div className="flex flex-wrap gap-2">
              {EXPORTS.map((category) => (
                <button
                  key={category}
                  type="button"
                  disabled={exporting !== null}
                  onClick={() => void download(category)}
                  className="border-outline-variant/60 text-on-surface flex items-center gap-1.5 rounded-lg border px-3 py-2 text-sm font-semibold disabled:opacity-50"
                >
                  {exporting === category ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
                  {t(`export.${category}`)}
                </button>
              ))}
            </div>
            {exportError && <p className="mt-2 text-sm text-red-600">{t("export.failed")}</p>}
          </Section>
        </>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-4">
      <h2 className="text-on-surface text-sm font-bold">{title}</h2>
      {children}
    </section>
  );
}

/** Single series (verified revenue per Dar es Salaam day): one hue, no
 *  legend, recessive grid, hover tooltip, and a table view for anyone who
 *  can't read the bars. */
function RevenueChart({ daily }: { daily: { date: string; amount: string; count: number }[] }) {
  const t = useTranslations("reports.revenue");
  const points = daily.map((d) => ({ date: d.date.slice(5), full: d.date, amount: Number(d.amount), count: d.count }));
  const hasRevenue = points.some((p) => p.amount > 0);

  if (!hasRevenue) {
    return <EmptyChartState title={t("chartEmpty")} description={t("chartEmptyBody")} />;
  }

  return (
    <div className="flex flex-col gap-2">
      <p className="text-on-surface-variant text-xs font-semibold">{t("chartTitle")}</p>
      <ResponsiveContainer width="100%" height={240}>
        <BarChart data={points} margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barCategoryGap={2}>
          <CartesianGrid stroke="var(--color-outline-variant)" strokeOpacity={0.5} vertical={false} />
          <XAxis
            dataKey="date"
            tick={{ fill: "var(--color-on-surface-variant)", fontSize: 11 }}
            tickLine={false}
            axisLine={{ stroke: "var(--color-outline-variant)" }}
            minTickGap={12}
          />
          <YAxis
            tick={{ fill: "var(--color-on-surface-variant)", fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            width={44}
            tickFormatter={(value: number) => (value >= 1000 ? `${Math.round(value / 1000)}k` : String(value))}
          />
          <Tooltip
            cursor={{ fill: "var(--color-outline-variant)", fillOpacity: 0.25 }}
            content={<RevenueTooltip paymentsLabel={t("payments")} />}
          />
          <Bar dataKey="amount" fill="var(--color-primary)" radius={[4, 4, 0, 0]} maxBarSize={28} />
        </BarChart>
      </ResponsiveContainer>
      <details className="text-sm">
        <summary className="text-primary cursor-pointer text-xs font-semibold">{t("tableView")}</summary>
        <table className="mt-2 w-full text-sm">
          <thead>
            <tr className="text-on-surface-variant text-left text-xs">
              <th className="pb-1 font-semibold">{t("date")}</th>
              <th className="pb-1 text-right font-semibold">{t("payments")}</th>
              <th className="pb-1 text-right font-semibold">{t("amount")}</th>
            </tr>
          </thead>
          <tbody className="divide-outline-variant/30 divide-y">
            {points.map((p) => (
              <tr key={p.full}>
                <td className="py-1">{p.full}</td>
                <td className="py-1 text-right tabular-nums">{p.count}</td>
                <td className="py-1 text-right font-mono tabular-nums">{money(p.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
