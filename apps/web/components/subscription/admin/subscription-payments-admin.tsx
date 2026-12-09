"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Download, Loader2 } from "lucide-react";
import { ErrorState, PageHeader, cn } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { Modal, NoticeBar } from "@/components/network/network-ui";
import { formatSubscriptionDate } from "@/lib/platform-subscription";
import {
  ADMIN_PAYMENT_STATUSES,
  ADMIN_SUBSCRIPTIONS_BASE as BASE,
  downloadCsv,
  money,
  queryString,
  type AdminPaymentDetail,
  type AdminPaymentPage,
  type AdminPlanRow,
  type AdminTenantRow,
} from "@/lib/platform-subscription-admin";
import {
  DetailRow,
  PaymentStatusBadge,
  SubscriptionAdminTabs,
  Table,
  fieldClass,
  td,
  type Notice,
} from "@/components/subscription/admin/admin-ui";

const PERIODS = ["all", "today", "7d", "30d", "month", "custom"] as const;
const PAGE = 50;
const PROVIDER_LABEL: Record<string, string> = { SELCOM_COLLECTION: "Selcom" };

function dateTime(iso: string | null, locale: string): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(locale === "sw" ? "sw-TZ" : "en-GB", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Africa/Dar_es_Salaam",
  }).format(new Date(iso));
}

/** Platform Admin → Subscription Payments. */
export function SubscriptionPaymentsAdmin({ initialTenantId = "" }: { initialTenantId?: string }) {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const { token } = useAccessToken();
  const [period, setPeriod] = useState<(typeof PERIODS)[number]>("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [plan, setPlan] = useState("");
  const [status, setStatus] = useState("");
  const [tenantId, setTenantId] = useState(initialTenantId);
  const [provider, setProvider] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [openId, setOpenId] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);

  const filters = {
    period: period === "all" ? "" : period,
    date_from: period === "custom" ? from : "",
    date_to: period === "custom" ? to : "",
    plan,
    status,
    tenant_id: tenantId,
    provider,
    search: search.trim(),
  };
  const page = useApiQuery<ApiEnvelope<AdminPaymentPage>>(
    `${BASE}/payments${queryString({ ...filters, limit: PAGE, offset })}`,
  );
  const plans = useApiQuery<ApiEnvelope<AdminPlanRow[]>>(`${BASE}/plans`);
  const tenants = useApiQuery<ApiEnvelope<AdminTenantRow[]>>(`${BASE}/tenants`);
  const data = page.data?.data;
  const reset =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setOffset(0);
    };

  async function exportCsv() {
    setExporting(true);
    try {
      await downloadCsv(
        `${BASE}/payments/export.csv${queryString(filters)}`,
        token,
        "subscription-payments.csv",
      );
    } catch {
      setNotice({ tone: "error", text: t("common.exportFailed") });
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("payments.title")} description={t("payments.description")} />
      <SubscriptionAdminTabs />
      <NoticeBar notice={notice} />

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <select
          className={fieldClass}
          aria-label={t("payments.period")}
          value={period}
          onChange={(e) => reset(setPeriod)(e.target.value as (typeof PERIODS)[number])}
        >
          {PERIODS.map((p) => (
            <option key={p} value={p}>
              {t(`payments.periods.${p}`)}
            </option>
          ))}
        </select>
        {period === "custom" && (
          <>
            <input
              type="date"
              className={fieldClass}
              aria-label={t("payments.from")}
              value={from}
              onChange={(e) => reset(setFrom)(e.target.value)}
            />
            <input
              type="date"
              className={fieldClass}
              aria-label={t("payments.to")}
              value={to}
              onChange={(e) => reset(setTo)(e.target.value)}
            />
          </>
        )}
        <select
          className={fieldClass}
          aria-label={t("payments.plan")}
          value={plan}
          onChange={(e) => reset(setPlan)(e.target.value)}
        >
          <option value="">{t("tenants.allPlans")}</option>
          {(plans.data?.data ?? []).map((p) => (
            <option key={p.code} value={p.code}>
              {p.label}
              {p.is_custom ? ` (${t("common.custom")})` : ""}
            </option>
          ))}
        </select>
        <select
          className={fieldClass}
          aria-label={t("payments.status")}
          value={status}
          onChange={(e) => reset(setStatus)(e.target.value)}
        >
          <option value="">{t("tenants.allStatuses")}</option>
          {ADMIN_PAYMENT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`paymentStatus.${s}`)}
            </option>
          ))}
        </select>
        <select
          className={fieldClass}
          aria-label={t("payments.tenant")}
          value={tenantId}
          onChange={(e) => reset(setTenantId)(e.target.value)}
        >
          <option value="">{t("payments.allTenants")}</option>
          {(tenants.data?.data ?? []).map((row) => (
            <option key={row.tenant_id} value={row.tenant_id}>
              {row.tenant_name}
            </option>
          ))}
        </select>
        <select
          className={fieldClass}
          aria-label={t("payments.provider")}
          value={provider}
          onChange={(e) => reset(setProvider)(e.target.value)}
        >
          <option value="">{t("payments.allProviders")}</option>
          {Object.entries(PROVIDER_LABEL).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input
          className={cn(fieldClass, "lg:col-span-2")}
          placeholder={t("payments.search")}
          aria-label={t("payments.search")}
          value={search}
          onChange={(e) => reset(setSearch)(e.target.value)}
        />
      </div>

      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-on-surface-variant text-sm">
          {data
            ? t("payments.summary", {
                total: data.total,
                completed: data.completed_count,
                amount: money(data.completed_amount_tzs),
              })
            : " "}
        </p>
        <button
          type="button"
          onClick={() => void exportCsv()}
          disabled={exporting}
          className="bg-surface-container-high text-on-surface inline-flex items-center gap-2 self-start rounded-lg px-3 py-1.5 text-sm font-semibold disabled:opacity-60"
        >
          {exporting ? (
            <Loader2 size={14} className="animate-spin" aria-hidden />
          ) : (
            <Download size={14} aria-hidden />
          )}
          {exporting ? t("common.exporting") : t("common.export")}
        </button>
      </div>

      {page.state === "error" ? (
        <ErrorState
          title={page.error?.status === 403 ? t("common.noAccess") : t("common.loadError")}
          onRetry={page.refetch}
        />
      ) : (
        <Table
          minWidth={1500}
          head={[
            t("payments.col.tenant"),
            t("payments.col.owner"),
            t("payments.col.plan"),
            t("payments.col.duration"),
            t("payments.col.amount"),
            t("payments.col.currency"),
            t("payments.col.date"),
            t("payments.col.provider"),
            t("payments.col.providerRef"),
            t("payments.col.internalRef"),
            t("payments.col.status"),
            t("payments.col.activatedUntil"),
            "",
          ]}
        >
          {(data?.items ?? []).map((p) => (
            <tr key={p.id}>
              <td className={cn(td, "font-semibold")}>{p.tenant_name}</td>
              <td className={td}>{p.owner_name ?? "—"}</td>
              <td className={td}>{p.plan_label}</td>
              <td className={td}>{t("common.months", { count: p.duration_months })}</td>
              <td className={cn(td, "tabular-nums")}>{money(p.amount_tzs).replace("TZS ", "")}</td>
              <td className={td}>{p.currency}</td>
              <td className={cn(td, "whitespace-nowrap")}>
                {dateTime(p.paid_at ?? p.created_at, locale)}
              </td>
              <td className={td}>{PROVIDER_LABEL[p.provider ?? ""] ?? p.provider ?? "—"}</td>
              <td className={cn(td, "font-mono text-xs")}>{p.provider_reference ?? "—"}</td>
              <td className={cn(td, "font-mono text-xs")}>{p.reference}</td>
              <td className={td}>
                <PaymentStatusBadge status={p.status} />
              </td>
              <td className={td}>{formatSubscriptionDate(p.activated_until, locale) || "—"}</td>
              <td className={td}>
                <button
                  type="button"
                  className="text-primary text-xs font-semibold"
                  onClick={() => setOpenId(p.id)}
                >
                  {t("payments.open")}
                </button>
              </td>
            </tr>
          ))}
        </Table>
      )}
      {page.state === "success" && data && data.items.length === 0 && (
        <p className="text-on-surface-variant text-sm">{t("payments.empty")}</p>
      )}
      {data && data.total > PAGE && (
        <div className="flex items-center justify-end gap-3 text-sm">
          <span className="text-on-surface-variant">
            {t("common.showing", {
              from: offset + 1,
              to: Math.min(offset + PAGE, data.total),
              total: data.total,
            })}
          </span>
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE))}
            className="font-semibold disabled:opacity-40"
          >
            {t("common.previous")}
          </button>
          <button
            type="button"
            disabled={offset + PAGE >= data.total}
            onClick={() => setOffset(offset + PAGE)}
            className="font-semibold disabled:opacity-40"
          >
            {t("common.next")}
          </button>
        </div>
      )}

      {openId && (
        <PaymentDetailDialog
          id={openId}
          onClose={() => setOpenId(null)}
          onChecked={() => {
            setNotice({ tone: "success", text: t("payments.rechecked") });
            page.refetch();
          }}
        />
      )}
    </div>
  );
}

function PaymentDetailDialog({
  id,
  onClose,
  onChecked,
}: {
  id: string;
  onClose: () => void;
  onChecked: () => void;
}) {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const { token } = useAccessToken();
  const q = useApiQuery<ApiEnvelope<AdminPaymentDetail>>(`${BASE}/payments/${id}`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const d = q.data?.data;
  const canRecheck = d && (d.status === "PENDING" || d.status === "REQUIRES_REVIEW");

  async function recheck() {
    setBusy(true);
    setError(null);
    try {
      await apiMutate(`${BASE}/payments/${id}/recheck`, { accessToken: token });
      q.refetch();
      onChecked();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("common.actionFailed"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open title={t("payments.detailTitle")} onClose={onClose} closeLabel={t("common.close")}>
      {q.state === "error" ? (
        <ErrorState title={t("common.loadError")} onRetry={q.refetch} />
      ) : !d ? (
        <Loader2 className="animate-spin" aria-hidden />
      ) : (
        <div className="flex flex-col gap-3">
          <div className="divide-outline-variant/30 divide-y">
            <DetailRow label={t("payments.detail.tenant")} value={d.tenant_name} />
            <DetailRow
              label={t("payments.detail.plan")}
              value={`${d.plan_label} · ${t("common.months", { count: d.duration_months })}`}
            />
            <DetailRow
              label={t("payments.detail.version")}
              value={d.plan_version ? `v${d.plan_version}` : "—"}
            />
            <DetailRow label={t("payments.detail.amount")} value={money(d.amount_tzs)} />
            <DetailRow label={t("payments.detail.phone")} value={d.phone_masked ?? "—"} />
            <DetailRow
              label={t("payments.detail.provider")}
              value={PROVIDER_LABEL[d.provider ?? ""] ?? d.provider ?? "—"}
            />
            <DetailRow label={t("payments.detail.channel")} value={d.channel ?? "—"} />
            <DetailRow
              label={t("payments.detail.providerRef")}
              value={d.provider_reference ?? "—"}
            />
            <DetailRow label={t("payments.detail.internalRef")} value={d.reference} />
            <DetailRow
              label={t("payments.detail.status")}
              value={<PaymentStatusBadge status={d.status} />}
            />
            <DetailRow label={t("payments.detail.providerStatus")} value={d.transaction_status} />
            {d.provider_message && (
              <DetailRow label={t("payments.detail.providerMessage")} value={d.provider_message} />
            )}
            <DetailRow
              label={t("payments.detail.created")}
              value={dateTime(d.created_at, locale)}
            />
            <DetailRow
              label={t("payments.detail.completed")}
              value={dateTime(d.paid_at ?? d.completed_at, locale)}
            />
            <DetailRow
              label={t("payments.detail.before")}
              value={formatSubscriptionDate(d.subscription_before, locale) || "—"}
            />
            <DetailRow
              label={t("payments.detail.after")}
              value={formatSubscriptionDate(d.subscription_after, locale) || "—"}
            />
            <DetailRow
              label={t("payments.detail.renewal")}
              value={d.is_renewal ? t("common.yes") : t("common.no")}
            />
          </div>
          <p className="text-on-surface-variant text-xs">{t("payments.recheckNote")}</p>
          {error && (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          )}
          {canRecheck && (
            <button
              type="button"
              onClick={() => void recheck()}
              disabled={busy}
              className="bg-surface-container-high text-on-surface self-start rounded-lg px-3 py-1.5 text-sm font-semibold disabled:opacity-60"
            >
              {t("payments.recheck")}
            </button>
          )}
        </div>
      )}
    </Modal>
  );
}
