"use client";

import { useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { FormField, NoticeBar } from "@/components/network/network-ui";
import { formatSubscriptionDate } from "@/lib/platform-subscription";
import {
  ADMIN_SUBSCRIPTIONS_BASE as BASE,
  isoDate,
  money,
  todayIsoDate,
  usePlatformPermissions,
  type AdminPlanRow,
  type AdminTenantDetail,
} from "@/lib/platform-subscription-admin";
import {
  ConfirmActionDialog,
  DetailRow,
  NotifyFields,
  PaymentStatusBadge,
  SubscriptionStatusBadge,
  Table,
  fieldClass,
  td,
  type Notice,
  type NotifyState,
} from "@/components/subscription/admin/admin-ui";

type Action =
  | "changePlan"
  | "extend"
  | "activate"
  | "setExpiry"
  | "startTrial"
  | "customPlan"
  | "cancelSchedule";
const NO_NOTIFY: NotifyState = { notify_email: false, notify_sms: false };
const digits = (v: string) => v.replace(/[^\d]/g, "");

/** Section on the Super Admin tenant page. Hidden without platform_subscriptions.view. */
export function TenantSubscriptionSection({ tenantId }: { tenantId: string }) {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const { can } = usePlatformPermissions();
  const q = useApiQuery<ApiEnvelope<AdminTenantDetail>>(`${BASE}/tenants/${tenantId}`);
  const [action, setAction] = useState<Action | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const d = q.data?.data;
  if (q.state === "error" || !d) return null;

  const date = (iso: string | null) => formatSubscriptionDate(iso, locale) || "—";
  const manage = can("platform_subscriptions.manage");
  const override = can("platform_subscriptions.override");
  const onPlatformBilling = d.has_subscription && d.activation_source !== "LEGACY";
  const done = () => {
    setAction(null);
    setNotice({ tone: "success", text: t("tenant.done", { name: d.tenant_name }) });
    q.refetch();
  };

  const buttons: { key: Action; show: boolean }[] = [
    { key: "changePlan", show: manage && onPlatformBilling },
    { key: "extend", show: manage && onPlatformBilling },
    { key: "setExpiry", show: manage && onPlatformBilling },
    { key: "activate", show: override },
    { key: "startTrial", show: manage && !onPlatformBilling },
    { key: "customPlan", show: override },
    { key: "cancelSchedule", show: manage && !!d.scheduled_plan_code },
  ];

  return (
    <section
      id="platform-subscription"
      className="border-outline-variant/40 bg-surface-container-low scroll-mt-24 rounded-lg border p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-on-surface-variant text-xs font-semibold uppercase tracking-wider">
          {t("tenant.title")}
        </h2>
        <SubscriptionStatusBadge status={d.status} exempt={d.exempt} />
      </div>
      <div className="mt-3 flex flex-col gap-3">
        <NoticeBar notice={notice} />
        {!d.has_subscription && (
          <p className="text-on-surface-variant text-sm">{t("tenant.noSubscription")}</p>
        )}
        {d.activation_source === "LEGACY" && (
          <p className="text-on-surface-variant text-sm">{t("tenant.legacy")}</p>
        )}
        {d.has_subscription && !d.billing_enabled && (
          <p className="text-on-surface-variant text-sm">{t("tenant.billingOff")}</p>
        )}
        {d.scheduled_plan_code && (
          <p className="rounded-lg bg-amber-500/10 px-3 py-2 text-sm">
            {t("tenant.scheduled", {
              plan: d.scheduled_plan_label ?? d.scheduled_plan_code,
              date: date(d.scheduled_plan_effective_at),
            })}
          </p>
        )}
        <div className="divide-outline-variant/30 grid grid-cols-1 gap-x-8 md:grid-cols-2">
          <div className="divide-outline-variant/30 divide-y">
            <DetailRow
              label={t("tenant.plan")}
              value={
                d.plan_label
                  ? `${d.plan_label}${d.plan_is_custom ? ` (${t("common.custom")})` : ""}`
                  : "—"
              }
            />
            <DetailRow
              label={t("tenant.source")}
              value={d.activation_source ? t(`common.sources.${d.activation_source}`) : "—"}
            />
            <DetailRow label={t("tenant.trialStart")} value={date(d.trial_started_at)} />
            <DetailRow label={t("tenant.trialEnd")} value={date(d.trial_ends_at)} />
            <DetailRow label={t("tenant.paidStart")} value={date(d.paid_subscription_start)} />
          </div>
          <div className="divide-outline-variant/30 divide-y">
            <DetailRow label={t("tenant.paidEnd")} value={date(d.current_period_end)} />
            <DetailRow label={t("tenant.nextExpiry")} value={date(d.next_expiry)} />
            <DetailRow label={t("tenant.daysRemaining")} value={d.days_remaining ?? "—"} />
            <DetailRow label={t("tenant.lastPayment")} value={date(d.last_payment_at)} />
            <DetailRow
              label={t("tenant.totalPayments")}
              value={t("tenant.totalPaymentsValue", {
                count: d.total_payments_count,
                amount: money(d.total_payments_tzs),
              })}
            />
          </div>
        </div>

        {buttons.some((b) => b.show) && (
          <div className="flex flex-wrap gap-2">
            {buttons
              .filter((b) => b.show)
              .map((b) => (
                <button
                  key={b.key}
                  type="button"
                  onClick={() => setAction(b.key)}
                  className="bg-surface-container-high text-on-surface rounded-lg px-3 py-1.5 text-sm font-semibold"
                >
                  {t(`tenant.actions.${b.key}`)}
                </button>
              ))}
          </div>
        )}

        <h3 className="text-on-surface mt-2 text-sm font-semibold">{t("tenant.paymentsTitle")}</h3>
        {d.payments.length === 0 ? (
          <p className="text-on-surface-variant text-sm">{t("tenant.noPayments")}</p>
        ) : (
          <>
            <Table
              minWidth={700}
              head={[
                t("payments.col.date"),
                t("payments.col.plan"),
                t("payments.col.amount"),
                t("payments.col.status"),
                t("payments.col.internalRef"),
              ]}
            >
              {d.payments.map((p) => (
                <tr key={p.id}>
                  <td className={td}>{date(p.paid_at ?? p.created_at)}</td>
                  <td className={td}>{p.plan_label}</td>
                  <td className={cn(td, "tabular-nums")}>{money(p.amount_tzs)}</td>
                  <td className={td}>
                    <PaymentStatusBadge status={p.status} />
                  </td>
                  <td className={cn(td, "font-mono text-xs")}>{p.reference}</td>
                </tr>
              ))}
            </Table>
            <Link
              href={`/super-admin/subscriptions/payments?tenant=${d.tenant_id}`}
              className="text-primary self-start text-sm font-semibold"
            >
              {t("tenant.viewAllPayments")}
            </Link>
          </>
        )}

        <h3 className="text-on-surface mt-2 text-sm font-semibold">
          {t("tenant.adjustmentsTitle")}
        </h3>
        <p className="text-on-surface-variant text-xs">{t("tenant.adjustmentsNote")}</p>
        {d.adjustments.length === 0 ? (
          <p className="text-on-surface-variant text-sm">{t("tenant.noAdjustments")}</p>
        ) : (
          <Table
            minWidth={900}
            head={[
              t("tenant.adjCol.when"),
              t("tenant.adjCol.change"),
              t("tenant.adjCol.plan"),
              t("tenant.adjCol.expiry"),
              t("tenant.adjCol.source"),
              t("tenant.adjCol.by"),
              t("tenant.adjCol.reason"),
            ]}
          >
            {d.adjustments.map((a) => (
              <tr key={a.id}>
                <td className={cn(td, "whitespace-nowrap")}>{date(a.created_at)}</td>
                <td className={td}>{t(`tenant.kind.${a.kind}`)}</td>
                <td className={td}>
                  {a.old_plan_code ?? "—"} → {a.new_plan_code ?? "—"}
                </td>
                <td className={cn(td, "whitespace-nowrap")}>
                  {date(a.old_expiry ?? a.old_trial_end)} → {date(a.new_expiry ?? a.new_trial_end)}
                </td>
                <td className={td}>{t(`common.sources.${a.source}`)}</td>
                <td className={td}>{a.actor_name ?? "—"}</td>
                <td className={cn(td, "max-w-[20rem] text-xs")}>{a.reason}</td>
              </tr>
            ))}
          </Table>
        )}
      </div>

      {action === "changePlan" && (
        <ChangePlanDialog d={d} onClose={() => setAction(null)} onDone={done} />
      )}
      {action === "extend" && <ExtendDialog d={d} onClose={() => setAction(null)} onDone={done} />}
      {action === "activate" && (
        <ActivateDialog d={d} onClose={() => setAction(null)} onDone={done} />
      )}
      {action === "setExpiry" && (
        <SetExpiryDialog d={d} onClose={() => setAction(null)} onDone={done} />
      )}
      {action === "customPlan" && (
        <CustomPlanDialog d={d} onClose={() => setAction(null)} onDone={done} />
      )}
      {action === "startTrial" && (
        <ConfirmActionDialog
          title={t("dialogs.startTrial.title")}
          description={t("dialogs.startTrial.body", { name: d.tenant_name })}
          submitLabel={t("tenant.actions.startTrial")}
          path={`${BASE}/tenants/${tenantId}/start-trial`}
          buildBody={() => ({})}
          onClose={() => setAction(null)}
          onDone={done}
        />
      )}
      {action === "cancelSchedule" && (
        <ConfirmActionDialog
          title={t("dialogs.cancelSchedule.title")}
          description={t("dialogs.cancelSchedule.body", {
            name: d.tenant_name,
            plan: d.scheduled_plan_label ?? d.scheduled_plan_code ?? "",
          })}
          submitLabel={t("tenant.actions.cancelSchedule")}
          path={`${BASE}/tenants/${tenantId}/cancel-scheduled-plan`}
          buildBody={() => ({})}
          onClose={() => setAction(null)}
          onDone={done}
        />
      )}
    </section>
  );
}

interface DialogProps {
  d: AdminTenantDetail;
  onClose: () => void;
  onDone: () => void;
}

/** The current end date that admin date changes compare against. */
function currentEnd(d: AdminTenantDetail): string {
  return isoDate(d.current_period_end ?? d.trial_ends_at);
}

function useShortening(d: AdminTenantDetail, next: string) {
  const t = useTranslations("subscriptionAdmin.common");
  const locale = useLocale();
  const current = currentEnd(d);
  const shortens = !!next && !!current && next < current;
  const warning = shortens
    ? t("shortenWarning", {
        next: formatSubscriptionDate(`${next}T12:00:00Z`, locale),
        current: formatSubscriptionDate(d.current_period_end ?? d.trial_ends_at, locale),
      })
    : undefined;
  return { shortens, warning };
}

function usePlans(tenantId: string): AdminPlanRow[] {
  const q = useApiQuery<ApiEnvelope<AdminPlanRow[]>>(`${BASE}/plans`);
  return (q.data?.data ?? []).filter(
    (p) => p.status !== "ARCHIVED" && (!p.is_custom || p.tenant_id === tenantId),
  );
}

function PlanSelect({
  plans,
  value,
  onChange,
}: {
  plans: AdminPlanRow[];
  value: string;
  onChange: (v: string) => void;
}) {
  const t = useTranslations("subscriptionAdmin");
  return (
    <select className={fieldClass} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="" />
      {plans.map((p) => (
        <option key={p.code} value={p.code}>
          {p.label} · {t("common.months", { count: p.duration_months })} · {money(p.price_tzs)}
          {p.is_custom ? ` (${t("common.custom")})` : ""}
          {!p.is_active ? ` (${t("dialogs.changePlan.inactive")})` : ""}
        </option>
      ))}
    </select>
  );
}

function ChangePlanDialog({ d, onClose, onDone }: DialogProps) {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const plans = usePlans(d.tenant_id).filter((p) => p.code !== d.plan_code);
  const [mode, setMode] = useState<"SCHEDULE" | "IMMEDIATE" | "CORRECTION">("SCHEDULE");
  const [plan, setPlan] = useState("");
  const [effective, setEffective] = useState("");
  const [expiryMode, setExpiryMode] = useState<"KEEP" | "RECALCULATE" | "CUSTOM">("KEEP");
  const [customExpiry, setCustomExpiry] = useState("");
  const [notify, setNotify] = useState(NO_NOTIFY);
  const { shortens, warning } = useShortening(
    d,
    mode !== "SCHEDULE" && expiryMode === "CUSTOM" ? customExpiry : "",
  );
  const valid =
    !!plan &&
    (mode !== "SCHEDULE" || !effective || effective > todayIsoDate()) &&
    (mode === "SCHEDULE" || expiryMode !== "CUSTOM" || !!customExpiry);

  return (
    <ConfirmActionDialog
      title={t("dialogs.changePlan.title")}
      submitLabel={t("tenant.actions.changePlan")}
      path={`${BASE}/tenants/${d.tenant_id}/change-plan`}
      valid={valid}
      warning={warning}
      requireAck={shortens}
      buildBody={(_reason, extras) => ({
        mode,
        plan_code: plan,
        ...(effective ? { effective_date: effective } : {}),
        ...(mode === "SCHEDULE" ? {} : { expiry_mode: expiryMode }),
        ...(mode !== "SCHEDULE" && expiryMode === "CUSTOM" ? { custom_expiry: customExpiry } : {}),
        ...notify,
        ...extras,
      })}
      onClose={onClose}
      onDone={onDone}
    >
      <FormField
        label={t("dialogs.changePlan.mode")}
        hint={t(`dialogs.changePlan.modeHints.${mode}`)}
      >
        <select
          className={fieldClass}
          value={mode}
          onChange={(e) => setMode(e.target.value as typeof mode)}
        >
          {(["SCHEDULE", "IMMEDIATE", "CORRECTION"] as const).map((m) => (
            <option key={m} value={m}>
              {t(`dialogs.changePlan.modes.${m}`)}
            </option>
          ))}
        </select>
      </FormField>
      <FormField label={t("dialogs.changePlan.plan")}>
        <PlanSelect plans={plans} value={plan} onChange={setPlan} />
      </FormField>
      {mode !== "IMMEDIATE" && (
        <FormField
          label={t("dialogs.changePlan.effectiveDate")}
          hint={
            mode === "SCHEDULE"
              ? t("dialogs.changePlan.effectiveScheduleHint", {
                  date:
                    formatSubscriptionDate(d.current_period_end ?? d.trial_ends_at, locale) || "—",
                })
              : undefined
          }
        >
          <input
            type="date"
            className={fieldClass}
            value={effective}
            onChange={(e) => setEffective(e.target.value)}
          />
        </FormField>
      )}
      {mode !== "SCHEDULE" && (
        <FormField label={t("dialogs.changePlan.expiry")}>
          <select
            className={fieldClass}
            value={expiryMode}
            onChange={(e) => setExpiryMode(e.target.value as typeof expiryMode)}
          >
            {(["KEEP", "RECALCULATE", "CUSTOM"] as const).map((m) => (
              <option key={m} value={m}>
                {t(`dialogs.changePlan.expiryModes.${m}`)}
              </option>
            ))}
          </select>
        </FormField>
      )}
      {mode !== "SCHEDULE" && expiryMode === "CUSTOM" && (
        <FormField label={t("dialogs.changePlan.customExpiry")}>
          <input
            type="date"
            className={fieldClass}
            value={customExpiry}
            onChange={(e) => setCustomExpiry(e.target.value)}
          />
        </FormField>
      )}
      <NotifyFields value={notify} onChange={setNotify} />
    </ConfirmActionDialog>
  );
}

function ExtendDialog({ d, onClose, onDone }: DialogProps) {
  const t = useTranslations("subscriptionAdmin");
  const [option, setOption] = useState<"d7" | "m1" | "m3" | "custom">("d7");
  const [until, setUntil] = useState("");
  const [source, setSource] = useState<"ADMIN_OVERRIDE" | "PROMOTION">("ADMIN_OVERRIDE");
  const [notify, setNotify] = useState(NO_NOTIFY);
  const current = currentEnd(d);
  const valid = option !== "custom" || (!!until && (!current || until > current));
  const amount =
    option === "d7"
      ? { days: 7 }
      : option === "m1"
        ? { months: 1 }
        : option === "m3"
          ? { months: 3 }
          : { until };

  return (
    <ConfirmActionDialog
      title={t("dialogs.extend.title")}
      description={t("dialogs.extend.body", { name: d.tenant_name })}
      submitLabel={t("tenant.actions.extend")}
      path={`${BASE}/tenants/${d.tenant_id}/extend`}
      valid={valid}
      buildBody={() => ({ ...amount, source, ...notify })}
      onClose={onClose}
      onDone={onDone}
    >
      <div className="flex flex-wrap gap-3 text-sm">
        {(["d7", "m1", "m3", "custom"] as const).map((o) => (
          <label key={o} className="flex items-center gap-1.5">
            <input
              type="radio"
              name="extend"
              checked={option === o}
              onChange={() => setOption(o)}
            />
            {t(`dialogs.extend.options.${o}`)}
          </label>
        ))}
      </div>
      {option === "custom" && (
        <FormField label={t("dialogs.extend.until")}>
          <input
            type="date"
            className={fieldClass}
            min={current || undefined}
            value={until}
            onChange={(e) => setUntil(e.target.value)}
          />
        </FormField>
      )}
      <SourceSelect value={source} onChange={setSource} />
      <NotifyFields value={notify} onChange={setNotify} />
    </ConfirmActionDialog>
  );
}

function SourceSelect({
  value,
  onChange,
}: {
  value: "ADMIN_OVERRIDE" | "PROMOTION";
  onChange: (v: "ADMIN_OVERRIDE" | "PROMOTION") => void;
}) {
  const t = useTranslations("subscriptionAdmin.common");
  return (
    <FormField label={t("source")}>
      <select
        className={fieldClass}
        value={value}
        onChange={(e) => onChange(e.target.value as "ADMIN_OVERRIDE" | "PROMOTION")}
      >
        <option value="ADMIN_OVERRIDE">{t("sources.ADMIN_OVERRIDE")}</option>
        <option value="PROMOTION">{t("sources.PROMOTION")}</option>
      </select>
    </FormField>
  );
}

function ActivateDialog({ d, onClose, onDone }: DialogProps) {
  const t = useTranslations("subscriptionAdmin");
  const plans = usePlans(d.tenant_id);
  const [plan, setPlan] = useState(d.plan_code ?? "");
  const [byDate, setByDate] = useState(false);
  const [months, setMonths] = useState("1");
  const [until, setUntil] = useState("");
  const [category, setCategory] = useState<
    "PROMOTION" | "SUPPORT_CORRECTION" | "COMPLIMENTARY" | "TEST"
  >("PROMOTION");
  const [endLegacy, setEndLegacy] = useState(false);
  const [notify, setNotify] = useState(NO_NOTIFY);
  const { shortens, warning } = useShortening(d, byDate ? until : "");
  const isLegacy = d.activation_source === "LEGACY";
  const valid =
    !!plan &&
    (byDate ? !!until && until > todayIsoDate() : Number(months) >= 1 && Number(months) <= 36) &&
    (!isLegacy || endLegacy);

  return (
    <ConfirmActionDialog
      title={t("dialogs.activate.title")}
      description={t("dialogs.activate.body", { name: d.tenant_name })}
      submitLabel={t("tenant.actions.activate")}
      path={`${BASE}/tenants/${d.tenant_id}/activate`}
      valid={valid}
      warning={warning}
      requireAck={shortens}
      buildBody={(_reason, extras) => ({
        plan_code: plan,
        ...(byDate ? { until } : { months: Number(months) }),
        category,
        end_legacy_access: endLegacy,
        ...notify,
        ...extras,
      })}
      onClose={onClose}
      onDone={onDone}
    >
      <FormField label={t("dialogs.activate.plan")}>
        <PlanSelect plans={plans} value={plan} onChange={setPlan} />
      </FormField>
      <FormField label={t("dialogs.activate.length")}>
        <select
          className={fieldClass}
          value={byDate ? "date" : "months"}
          onChange={(e) => setByDate(e.target.value === "date")}
        >
          <option value="months">{t("dialogs.activate.byMonths")}</option>
          <option value="date">{t("dialogs.activate.byDate")}</option>
        </select>
      </FormField>
      {byDate ? (
        <FormField label={t("dialogs.activate.until")}>
          <input
            type="date"
            className={fieldClass}
            value={until}
            onChange={(e) => setUntil(e.target.value)}
          />
        </FormField>
      ) : (
        <FormField label={t("dialogs.activate.months")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={months}
            onChange={(e) => setMonths(digits(e.target.value))}
          />
        </FormField>
      )}
      <FormField label={t("dialogs.activate.category")}>
        <select
          className={fieldClass}
          value={category}
          onChange={(e) => setCategory(e.target.value as typeof category)}
        >
          {(["PROMOTION", "SUPPORT_CORRECTION", "COMPLIMENTARY", "TEST"] as const).map((c) => (
            <option key={c} value={c}>
              {t(`dialogs.activate.categories.${c}`)}
            </option>
          ))}
        </select>
      </FormField>
      {isLegacy && (
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={endLegacy}
            onChange={(e) => setEndLegacy(e.target.checked)}
            className="mt-0.5"
          />
          {t("dialogs.activate.endLegacy")}
        </label>
      )}
      <NotifyFields value={notify} onChange={setNotify} />
    </ConfirmActionDialog>
  );
}

function SetExpiryDialog({ d, onClose, onDone }: DialogProps) {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const [expiry, setExpiry] = useState(currentEnd(d));
  const [notify, setNotify] = useState(NO_NOTIFY);
  const { shortens, warning } = useShortening(d, expiry);

  return (
    <ConfirmActionDialog
      title={t("dialogs.setExpiry.title")}
      description={
        <>
          <p>{t("dialogs.setExpiry.body", { name: d.tenant_name })}</p>
          <p className="mt-1">
            {t("dialogs.setExpiry.current", {
              date: formatSubscriptionDate(d.current_period_end ?? d.trial_ends_at, locale) || "—",
            })}
          </p>
        </>
      }
      submitLabel={t("tenant.actions.setExpiry")}
      path={`${BASE}/tenants/${d.tenant_id}/set-expiry`}
      valid={!!expiry && expiry !== currentEnd(d)}
      warning={warning}
      requireAck={shortens}
      buildBody={(_reason, extras) => ({ expiry, ...notify, ...extras })}
      onClose={onClose}
      onDone={onDone}
    >
      <FormField label={t("dialogs.setExpiry.date")}>
        <input
          type="date"
          className={fieldClass}
          value={expiry}
          onChange={(e) => setExpiry(e.target.value)}
        />
      </FormField>
      <NotifyFields value={notify} onChange={setNotify} />
    </ConfirmActionDialog>
  );
}

function CustomPlanDialog({ d, onClose, onDone }: DialogProps) {
  const t = useTranslations("subscriptionAdmin");
  const [label, setLabel] = useState("");
  const [months, setMonths] = useState("12");
  const [price, setPrice] = useState("");
  const [note, setNote] = useState("");
  const [activateUntil, setActivateUntil] = useState("");
  const [notify, setNotify] = useState(NO_NOTIFY);
  const { shortens, warning } = useShortening(d, activateUntil);
  const valid =
    label.trim().length > 0 && Number(months) >= 1 && Number(months) <= 36 && Number(price) > 0;

  return (
    <ConfirmActionDialog
      title={t("dialogs.customPlan.title")}
      description={t("dialogs.customPlan.body", { name: d.tenant_name })}
      submitLabel={t("tenant.actions.customPlan")}
      path={`${BASE}/tenants/${d.tenant_id}/custom-plan`}
      valid={valid}
      warning={warning}
      requireAck={shortens}
      buildBody={(_reason, extras) => ({
        label: label.trim(),
        duration_months: Number(months),
        price_tzs: price,
        ...(note.trim() ? { internal_note: note.trim() } : {}),
        ...(activateUntil ? { activate_until: activateUntil } : {}),
        ...notify,
        ...extras,
      })}
      onClose={onClose}
      onDone={onDone}
    >
      <FormField label={t("dialogs.customPlan.label")}>
        <input
          className={fieldClass}
          maxLength={40}
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
      </FormField>
      <div className="grid grid-cols-2 gap-2">
        <FormField label={t("dialogs.customPlan.duration")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={months}
            onChange={(e) => setMonths(digits(e.target.value))}
          />
        </FormField>
        <FormField label={t("dialogs.customPlan.price")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={price}
            onChange={(e) => setPrice(digits(e.target.value))}
          />
        </FormField>
      </div>
      <FormField label={t("dialogs.customPlan.note")}>
        <textarea
          className={fieldClass}
          rows={2}
          maxLength={1000}
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
      </FormField>
      <FormField
        label={t("dialogs.customPlan.activateUntil")}
        hint={t("dialogs.customPlan.activateHint")}
      >
        <input
          type="date"
          className={fieldClass}
          value={activateUntil}
          onChange={(e) => setActivateUntil(e.target.value)}
        />
      </FormField>
      <NotifyFields value={notify} onChange={setNotify} />
    </ConfirmActionDialog>
  );
}

/** Suspend / reactivate the business, behind the same reason + confirmation dialog. */
export function TenantSuspensionDialog({
  tenantId,
  tenantName,
  kind,
  onClose,
  onDone,
}: {
  tenantId: string;
  tenantName: string;
  kind: "suspend" | "reactivate";
  onClose: () => void;
  onDone: () => void;
}) {
  const t = useTranslations("subscriptionAdmin.suspension");
  const tr = useTranslations("admin.review");
  return (
    <ConfirmActionDialog
      title={t(`${kind}Title`)}
      description={t(`${kind}Body`, { name: tenantName })}
      submitLabel={tr(kind)}
      path={`/api/v1/admin/tenants/${tenantId}/${kind}`}
      buildBody={() => ({})}
      onClose={onClose}
      onDone={onDone}
    />
  );
}
