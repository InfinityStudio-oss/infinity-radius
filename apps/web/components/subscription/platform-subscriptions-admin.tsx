"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ErrorState, LoadingSkeletonCard, PageHeader, StatusBadge, cn } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { FormField, KpiTile, Modal, NoticeBar, fieldClass } from "@/components/network/network-ui";
import { formatSubscriptionDate, formatTzs, type PlatformPlan } from "@/lib/platform-subscription";

const BASE = "/api/v1/super-admin/platform-subscriptions";
const FILTERS = ["", "TRIAL", "ACTIVE", "EXPIRING", "TRIAL_EXPIRED", "EXPIRED", "SUSPENDED", "EXEMPT"] as const;

export interface AdminOverview {
  revenue_today_tzs: string;
  revenue_month_tzs: string;
  active_paid_tenants: number;
  trial_tenants: number;
  expired_tenants: number;
  suspended_tenants: number;
  exempt_tenants: number;
  renewals_this_month: number;
  enforcement_enabled: boolean;
  pilot_tenants: number;
}

export interface AdminTenantRow {
  tenant_id: string;
  tenant_name: string;
  status: string;
  exempt: boolean;
  exempt_reason: string | null;
  billing_enabled: boolean;
  trial_ends_at: string | null;
  plan_code: string | null;
  current_period_end: string | null;
  last_payment_at: string | null;
  last_payment_amount_tzs: string | null;
}

type Action = { kind: "extend" | "trial"; row: AdminTenantRow } | null;
type Notice = { tone: "success" | "error"; text: string } | null;

const VARIANT: Record<string, "success" | "warning" | "danger" | "neutral" | "pending"> = {
  TRIAL: "pending",
  ACTIVE: "success",
  EXPIRING: "warning",
  TRIAL_EXPIRED: "danger",
  EXPIRED: "danger",
  SUSPENDED: "danger",
  PAYMENT_PENDING: "warning",
};

/** Platform Admin → Tenant Plans / Subscriptions. SUPER_ADMIN-only on the API. */
export function PlatformSubscriptionsAdmin() {
  const t = useTranslations("subscription.admin");
  const tStatus = useTranslations("subscription.status");
  const locale = useLocale();
  const { token } = useAccessToken();
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("");
  const [search, setSearch] = useState("");
  const [action, setAction] = useState<Action>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const overview = useApiQuery<ApiEnvelope<AdminOverview>>(`${BASE}/overview`);
  const params = new URLSearchParams();
  if (filter) params.set("status", filter);
  if (search.trim()) params.set("search", search.trim());
  const tenants = useApiQuery<ApiEnvelope<AdminTenantRow[]>>(`${BASE}/tenants?${params.toString()}`);
  const plans = useApiQuery<ApiEnvelope<PlatformPlan[]>>(`${BASE}/plans`);

  const o = overview.data?.data;
  const refresh = () => {
    overview.refetch();
    tenants.refetch();
    plans.refetch();
  };

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("description")} />
      <NoticeBar notice={notice} />
      {o && (
        <p
          className={cn(
            "rounded-xl border px-4 py-3 text-sm",
            o.enforcement_enabled
              ? "border-emerald-500/30 bg-emerald-500/10"
              : "border-amber-500/30 bg-amber-500/10",
          )}
        >
          {o.enforcement_enabled ? t("enforcementOn") : t("enforcementOff", { count: o.pilot_tenants })}
        </p>
      )}
      {overview.state === "loading" ? (
        <LoadingSkeletonCard />
      ) : overview.state === "error" || !o ? (
        <ErrorState title={t("loadError")} onRetry={overview.refetch} />
      ) : (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <KpiTile label={t("kpi.revenueToday")} value={`TZS ${formatTzs(o.revenue_today_tzs)}`} />
          <KpiTile label={t("kpi.revenueMonth")} value={`TZS ${formatTzs(o.revenue_month_tzs)}`} />
          <KpiTile label={t("kpi.activePaid")} value={o.active_paid_tenants} tone="success" />
          <KpiTile label={t("kpi.trial")} value={o.trial_tenants} />
          <KpiTile label={t("kpi.expired")} value={o.expired_tenants} tone={o.expired_tenants ? "danger" : "default"} />
          <KpiTile label={t("kpi.renewals")} value={o.renewals_this_month} />
          <KpiTile label={t("kpi.exempt")} value={o.exempt_tenants} tone="muted" />
          <KpiTile label={t("kpi.suspended")} value={o.suspended_tenants} tone="muted" />
        </div>
      )}

      <section className="flex flex-col gap-3">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <h2 className="text-on-surface text-base font-bold">{t("tenantsTitle")}</h2>
          <div className="flex gap-2">
            <input
              className={cn(fieldClass, "sm:w-56")}
              placeholder={t("search")}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label={t("search")}
            />
            <select
              className={cn(fieldClass, "sm:w-44")}
              value={filter}
              onChange={(e) => setFilter(e.target.value as (typeof FILTERS)[number])}
              aria-label={t("filter")}
            >
              {FILTERS.map((f) => (
                <option key={f} value={f}>
                  {f ? (f === "EXEMPT" ? tStatus("LEGACY") : tStatus(f)) : t("all")}
                </option>
              ))}
            </select>
          </div>
        </div>
        {tenants.state === "error" ? (
          <ErrorState title={t("loadError")} onRetry={tenants.refetch} />
        ) : (
          <div className="border-outline-variant/30 overflow-x-auto rounded-xl border">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead className="bg-surface-container-low text-on-surface-variant text-xs">
                <tr>
                  {["tenant", "status", "trialEnd", "plan", "subscriptionEnd", "lastPayment", "amount", "actions"].map((c) => (
                    <th key={c} className="px-3 py-2 font-semibold">
                      {t(`col.${c}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {(tenants.data?.data ?? []).map((row) => (
                  <tr key={row.tenant_id} className="border-outline-variant/20 border-t">
                    <td className="px-3 py-2 font-semibold">{row.tenant_name}</td>
                    <td className="px-3 py-2">
                      <StatusBadge
                        variant={row.exempt ? "neutral" : (VARIANT[row.status] ?? "neutral")}
                        label={row.exempt ? tStatus("LEGACY") : tStatus.has(row.status) ? tStatus(row.status) : row.status}
                      />
                    </td>
                    <td className="px-3 py-2">{formatSubscriptionDate(row.trial_ends_at, locale) || "—"}</td>
                    <td className="px-3 py-2">{row.plan_code ?? "—"}</td>
                    <td className="px-3 py-2">{formatSubscriptionDate(row.current_period_end, locale) || "—"}</td>
                    <td className="px-3 py-2">{formatSubscriptionDate(row.last_payment_at, locale) || "—"}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {row.last_payment_amount_tzs ? `TZS ${formatTzs(row.last_payment_amount_tzs)}` : "—"}
                    </td>
                    <td className="px-3 py-2">
                      {row.exempt ? (
                        <button type="button" className="text-primary text-xs font-semibold" onClick={() => setAction({ kind: "trial", row })}>
                          {t("startTrial")}
                        </button>
                      ) : (
                        <button type="button" className="text-primary text-xs font-semibold" onClick={() => setAction({ kind: "extend", row })}>
                          {t("extend")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <PlansEditor plans={plans.data?.data ?? []} token={token} onSaved={refresh} onNotice={setNotice} />

      {action && (
        <ActionDialog
          action={action}
          token={token}
          onClose={() => setAction(null)}
          onDone={(text) => {
            setAction(null);
            setNotice({ tone: "success", text });
            refresh();
          }}
        />
      )}
    </div>
  );
}

function ActionDialog({
  action,
  token,
  onClose,
  onDone,
}: {
  action: NonNullable<Action>;
  token: string | null;
  onClose: () => void;
  onDone: (text: string) => void;
}) {
  const t = useTranslations("subscription.admin");
  const [days, setDays] = useState("7");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const extend = action.kind === "extend";

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await apiMutate(`${BASE}/tenants/${action.row.tenant_id}/${extend ? "extend" : "start-trial"}`, {
        accessToken: token,
        method: "POST",
        body: extend ? { days: Number(days), reason } : { reason },
      });
      onDone(extend ? t("extended", { name: action.row.tenant_name }) : t("trialStarted", { name: action.row.tenant_name }));
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("actionFailed"));
      setBusy(false);
    }
  }

  return (
    <Modal open title={extend ? t("extendTitle") : t("startTrialTitle")} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col gap-4">
        <p className="text-on-surface-variant text-sm">
          {extend ? t("extendBody", { name: action.row.tenant_name }) : t("startTrialBody", { name: action.row.tenant_name })}
        </p>
        {extend && (
          <FormField label={t("days")}>
            <input className={fieldClass} type="number" min={1} max={366} value={days} onChange={(e) => setDays(e.target.value)} />
          </FormField>
        )}
        <FormField label={t("reason")} hint={t("reasonHint")}>
          <textarea className={fieldClass} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
        </FormField>
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <button
          type="button"
          onClick={submit}
          disabled={busy || reason.trim().length < 5 || (extend && !(Number(days) >= 1 && Number(days) <= 366))}
          className="bg-primary text-on-primary rounded-xl px-4 py-2.5 text-sm font-semibold disabled:opacity-50"
        >
          {extend ? t("extend") : t("startTrial")}
        </button>
      </div>
    </Modal>
  );
}

function PlansEditor({
  plans,
  token,
  onSaved,
  onNotice,
}: {
  plans: PlatformPlan[];
  token: string | null;
  onSaved: () => void;
  onNotice: (n: Notice) => void;
}) {
  const t = useTranslations("subscription.admin");
  const tSub = useTranslations("subscription");
  const [drafts, setDrafts] = useState<Record<string, { price: string; promo: string; active: boolean; order: string }>>({});
  const [saving, setSaving] = useState<string | null>(null);

  function draftFor(p: PlatformPlan) {
    return (
      drafts[p.code] ?? {
        price: String(Math.round(Number(p.price_tzs))),
        promo: p.promotion_label ?? "",
        active: p.is_active,
        order: String(p.sort_order),
      }
    );
  }

  async function save(p: PlatformPlan) {
    const d = draftFor(p);
    setSaving(p.code);
    try {
      await apiMutate(`${BASE}/plans/${p.code}`, {
        accessToken: token,
        method: "PUT",
        body: {
          price_tzs: d.price,
          promotion_label: d.promo,
          clear_promotion: d.promo.trim() === "",
          is_active: d.active,
          sort_order: Number(d.order),
        },
      });
      onNotice({ tone: "success", text: t("planSaved", { plan: p.label }) });
      setDrafts((all) => {
        const next = { ...all };
        delete next[p.code];
        return next;
      });
      onSaved();
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("actionFailed") });
    } finally {
      setSaving(null);
    }
  }

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-on-surface text-base font-bold">{t("plansTitle")}</h2>
      <p className="text-on-surface-variant text-sm">{t("plansNote")}</p>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {plans.map((p) => {
          const d = draftFor(p);
          const set = (patch: Partial<typeof d>) => setDrafts((all) => ({ ...all, [p.code]: { ...d, ...patch } }));
          return (
            <div key={p.code} className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-xl border p-4">
              <div className="flex items-center justify-between">
                <p className="text-on-surface font-semibold">
                  {tSub("duration", { count: p.duration_months })} <span className="text-on-surface-variant text-xs">({p.code})</span>
                </p>
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={d.active} onChange={(e) => set({ active: e.target.checked })} />
                  {t("enabled")}
                </label>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <FormField label={t("price")}>
                  <input className={fieldClass} inputMode="numeric" value={d.price} onChange={(e) => set({ price: e.target.value.replace(/[^\d]/g, "") })} />
                </FormField>
                <FormField label={t("promotion")}>
                  <input className={fieldClass} value={d.promo} maxLength={40} onChange={(e) => set({ promo: e.target.value })} />
                </FormField>
                <FormField label={t("order")}>
                  <input className={fieldClass} inputMode="numeric" value={d.order} onChange={(e) => set({ order: e.target.value.replace(/[^\d]/g, "") })} />
                </FormField>
              </div>
              <p className="text-on-surface-variant text-xs">
                {Number(p.savings_tzs) > 0 ? tSub("save", { amount: formatTzs(p.savings_tzs) }) : tSub("flexible")} ·{" "}
                {tSub("perMonth", { amount: formatTzs(p.monthly_equivalent_tzs) })}
              </p>
              <button
                type="button"
                onClick={() => save(p)}
                disabled={saving === p.code || !d.price || Number(d.price) <= 0}
                className="bg-surface-container-high text-on-surface self-start rounded-lg px-3 py-1.5 text-sm font-semibold disabled:opacity-50"
              >
                {t("savePlan")}
              </button>
            </div>
          );
        })}
      </div>
    </section>
  );
}
