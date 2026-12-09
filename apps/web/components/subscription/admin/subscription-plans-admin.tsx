"use client";

import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ErrorState, PageHeader, StatusBadge, cn } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { FormField, Modal, NoticeBar } from "@/components/network/network-ui";
import { formatSubscriptionDate, formatTzs } from "@/lib/platform-subscription";
import {
  ADMIN_SUBSCRIPTIONS_BASE as BASE,
  money,
  usePlatformPermissions,
  type AdminPlanRow,
  type PlanVersion,
} from "@/lib/platform-subscription-admin";
import {
  ConfirmActionDialog,
  SubscriptionAdminTabs,
  Table,
  fieldClass,
  td,
  type Notice,
} from "@/components/subscription/admin/admin-ui";

type Dialog =
  | { kind: "edit"; plan: AdminPlanRow }
  | { kind: "create" }
  | { kind: "activate" | "deactivate" | "archive"; plan: AdminPlanRow }
  | { kind: "history"; plan: AdminPlanRow }
  | null;

const STATUS_VARIANT = { ACTIVE: "success", INACTIVE: "warning", ARCHIVED: "neutral" } as const;
const digits = (v: string) => v.replace(/[^\d]/g, "");

/** Platform Admin → Subscription Plans. */
export function SubscriptionPlansAdmin() {
  const t = useTranslations("subscriptionAdmin");
  const { can } = usePlatformPermissions();
  const plans = useApiQuery<ApiEnvelope<AdminPlanRow[]>>(`${BASE}/plans`);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const rows = plans.data?.data ?? [];
  const canManage = can("platform_plans.manage");
  const canOverride = can("platform_subscriptions.override");
  const done = (text: string) => {
    setDialog(null);
    setNotice({ tone: "success", text });
    plans.refetch();
  };

  function actions(p: AdminPlanRow) {
    const allowed = p.is_custom ? canOverride : canManage;
    const btn = "text-primary text-xs font-semibold";
    return (
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={btn}
          onClick={() => setDialog({ kind: "history", plan: p })}
        >
          {t("plans.history")}
        </button>
        {allowed && p.status !== "ARCHIVED" && (
          <>
            <button
              type="button"
              className={btn}
              onClick={() => setDialog({ kind: "edit", plan: p })}
            >
              {t("plans.edit")}
            </button>
            <button
              type="button"
              className={btn}
              onClick={() => setDialog({ kind: p.is_active ? "deactivate" : "activate", plan: p })}
            >
              {p.is_active ? t("plans.deactivate") : t("plans.activate")}
            </button>
            <button
              type="button"
              className="text-xs font-semibold text-red-600"
              onClick={() => setDialog({ kind: "archive", plan: p })}
            >
              {t("plans.archive")}
            </button>
          </>
        )}
      </div>
    );
  }

  const head = [
    t("plans.col.name"),
    t("plans.col.duration"),
    t("plans.col.normal"),
    t("plans.col.offer"),
    t("plans.col.savings"),
    t("plans.col.monthly"),
    t("plans.col.status"),
    t("plans.col.order"),
    t("plans.col.promotion"),
    t("plans.col.version"),
    t("plans.col.purchases"),
    t("plans.col.actions"),
  ];

  const row = (p: AdminPlanRow, custom: boolean) => (
    <tr key={p.code}>
      <td className={cn(td, "font-semibold")}>
        {p.label}
        <span className="text-on-surface-variant block text-xs font-normal">{p.code}</span>
      </td>
      {custom && <td className={td}>{p.tenant_name ?? "—"}</td>}
      <td className={td}>{t("common.months", { count: p.duration_months })}</td>
      <td className={cn(td, "tabular-nums")}>
        {money(p.normal_price_tzs)}
        {!p.normal_price_explicit && (
          <span className="text-on-surface-variant block text-xs">{t("plans.derived")}</span>
        )}
      </td>
      <td className={cn(td, "font-semibold tabular-nums")}>{money(p.price_tzs)}</td>
      <td className={cn(td, "tabular-nums")}>
        {Number(p.savings_tzs) > 0 ? money(p.savings_tzs) : "—"}
      </td>
      <td className={cn(td, "tabular-nums")}>{money(p.monthly_equivalent_tzs)}</td>
      <td className={td}>
        <StatusBadge variant={STATUS_VARIANT[p.status]} label={t(`plans.status.${p.status}`)} />
      </td>
      <td className={cn(td, "tabular-nums")}>{p.sort_order}</td>
      <td className={td}>{p.promotion_label ?? "—"}</td>
      <td className={td}>v{p.current_version}</td>
      <td className={cn(td, "tabular-nums")}>{p.purchases}</td>
      {custom && <td className={cn(td, "max-w-[16rem] text-xs")}>{p.internal_note ?? "—"}</td>}
      <td className={td}>{actions(p)}</td>
    </tr>
  );

  const publicPlans = rows.filter((p) => !p.is_custom);
  const customPlans = rows.filter((p) => p.is_custom);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("plans.title")} description={t("plans.description")} />
      <SubscriptionAdminTabs />
      <NoticeBar notice={notice} />
      <p className="text-on-surface-variant text-sm">{t("plans.priceNote")}</p>
      {plans.state === "error" ? (
        <ErrorState
          title={plans.error?.status === 403 ? t("common.noAccess") : t("common.loadError")}
          onRetry={plans.refetch}
        />
      ) : (
        <>
          <section className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <h2 className="text-on-surface text-base font-bold">{t("plans.publicTitle")}</h2>
              {canManage && (
                <button
                  type="button"
                  onClick={() => setDialog({ kind: "create" })}
                  className="bg-primary text-on-primary rounded-lg px-3 py-1.5 text-sm font-semibold"
                >
                  {t("plans.create")}
                </button>
              )}
            </div>
            <Table head={head} minWidth={1300}>
              {publicPlans.map((p) => row(p, false))}
            </Table>
          </section>
          <section className="flex flex-col gap-3">
            <h2 className="text-on-surface text-base font-bold">{t("plans.customTitle")}</h2>
            <p className="text-on-surface-variant text-sm">{t("plans.customNote")}</p>
            {customPlans.length === 0 ? (
              <p className="text-on-surface-variant text-sm">{t("plans.empty")}</p>
            ) : (
              <Table
                head={[
                  t("plans.col.name"),
                  t("plans.col.business"),
                  ...head.slice(1, -1),
                  t("plans.col.note"),
                  t("plans.col.actions"),
                ]}
                minWidth={1500}
              >
                {customPlans.map((p) => row(p, true))}
              </Table>
            )}
          </section>
        </>
      )}

      {dialog?.kind === "edit" && (
        <EditPlanDialog
          plan={dialog.plan}
          onClose={() => setDialog(null)}
          onDone={() => done(t("plans.saved", { plan: dialog.plan.label }))}
        />
      )}
      {dialog?.kind === "create" && (
        <CreatePlanDialog
          onClose={() => setDialog(null)}
          onDone={(label) => done(t("plans.created", { plan: label }))}
        />
      )}
      {(dialog?.kind === "activate" ||
        dialog?.kind === "deactivate" ||
        dialog?.kind === "archive") && (
        <ConfirmActionDialog
          title={t(`plans.${dialog.kind}Title`, { plan: dialog.plan.label })}
          description={t(`plans.${dialog.kind}Body`, { plan: dialog.plan.label })}
          submitLabel={t(`plans.${dialog.kind}`)}
          path={`${BASE}/plans/${dialog.plan.code}/${dialog.kind}`}
          buildBody={() => ({})}
          onClose={() => setDialog(null)}
          onDone={() => done(t("plans.saved", { plan: dialog.plan.label }))}
        />
      )}
      {dialog?.kind === "history" && (
        <PlanHistoryDialog plan={dialog.plan} onClose={() => setDialog(null)} />
      )}
    </div>
  );
}

function EditPlanDialog({
  plan,
  onClose,
  onDone,
}: {
  plan: AdminPlanRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const t = useTranslations("subscriptionAdmin");
  const [label, setLabel] = useState(plan.label);
  const [price, setPrice] = useState(String(Math.round(Number(plan.price_tzs))));
  const [normal, setNormal] = useState(
    plan.normal_price_explicit ? String(Math.round(Number(plan.normal_price_tzs))) : "",
  );
  const [promo, setPromo] = useState(plan.promotion_label ?? "");
  const [order, setOrder] = useState(String(plan.sort_order));
  const [note, setNote] = useState(plan.internal_note ?? "");
  const valid =
    Number(price) > 0 && label.trim().length > 0 && (!normal || Number(normal) >= Number(price));

  return (
    <ConfirmActionDialog
      title={t("plans.editTitle", { plan: plan.label })}
      description={
        <>
          <p>
            {t("plans.fields.durationFixed", {
              months: t("common.months", { count: plan.duration_months }),
            })}
          </p>
          <p className="mt-1">{t("plans.priceNote")}</p>
        </>
      }
      submitLabel={t("plans.edit")}
      path={`${BASE}/plans/${plan.code}`}
      method="PUT"
      valid={valid}
      buildBody={() => ({
        label: label.trim(),
        price_tzs: price,
        ...(normal ? { normal_price_tzs: normal } : { clear_normal_price: true }),
        ...(promo.trim() ? { promotion_label: promo.trim() } : { clear_promotion: true }),
        sort_order: Number(order || 0),
        ...(plan.is_custom ? { internal_note: note } : {}),
      })}
      onClose={onClose}
      onDone={onDone}
    >
      <FormField label={t("plans.fields.label")}>
        <input
          className={fieldClass}
          maxLength={40}
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
      </FormField>
      <div className="grid grid-cols-2 gap-2">
        <FormField label={t("plans.fields.price")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={price}
            onChange={(e) => setPrice(digits(e.target.value))}
          />
        </FormField>
        <FormField label={t("plans.fields.normal")} hint={t("plans.fields.normalHint")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={normal}
            onChange={(e) => setNormal(digits(e.target.value))}
          />
        </FormField>
        <FormField label={t("plans.fields.promotion")}>
          <input
            className={fieldClass}
            maxLength={40}
            value={promo}
            onChange={(e) => setPromo(e.target.value)}
          />
        </FormField>
        <FormField label={t("plans.fields.order")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={order}
            onChange={(e) => setOrder(digits(e.target.value))}
          />
        </FormField>
      </div>
      {plan.is_custom && (
        <FormField label={t("plans.fields.internalNote")}>
          <textarea
            className={fieldClass}
            rows={2}
            maxLength={1000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </FormField>
      )}
    </ConfirmActionDialog>
  );
}

function CreatePlanDialog({
  onClose,
  onDone,
}: {
  onClose: () => void;
  onDone: (label: string) => void;
}) {
  const t = useTranslations("subscriptionAdmin");
  const [code, setCode] = useState("");
  const [label, setLabel] = useState("");
  const [months, setMonths] = useState("1");
  const [price, setPrice] = useState("");
  const [normal, setNormal] = useState("");
  const [promo, setPromo] = useState("");
  const [order, setOrder] = useState("100");
  const [active, setActive] = useState(false);
  const valid =
    /^[A-Za-z0-9_-]{3,32}$/.test(code) &&
    label.trim().length > 0 &&
    Number(months) >= 1 &&
    Number(months) <= 36 &&
    Number(price) > 0 &&
    (!normal || Number(normal) >= Number(price));

  return (
    <ConfirmActionDialog
      title={t("plans.createTitle")}
      submitLabel={t("plans.create")}
      path={`${BASE}/plans`}
      valid={valid}
      buildBody={() => ({
        code: code.toUpperCase(),
        label: label.trim(),
        duration_months: Number(months),
        price_tzs: price,
        ...(normal ? { normal_price_tzs: normal } : {}),
        ...(promo.trim() ? { promotion_label: promo.trim() } : {}),
        sort_order: Number(order || 0),
        is_active: active,
      })}
      onClose={onClose}
      onDone={() => onDone(label.trim())}
    >
      <div className="grid grid-cols-2 gap-2">
        <FormField label={t("plans.fields.code")} hint={t("plans.fields.codeHint")}>
          <input
            className={fieldClass}
            maxLength={32}
            value={code}
            onChange={(e) => setCode(e.target.value.toUpperCase())}
          />
        </FormField>
        <FormField label={t("plans.fields.label")}>
          <input
            className={fieldClass}
            maxLength={40}
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </FormField>
        <FormField label={t("plans.fields.duration")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={months}
            onChange={(e) => setMonths(digits(e.target.value))}
          />
        </FormField>
        <FormField label={t("plans.fields.price")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={price}
            onChange={(e) => setPrice(digits(e.target.value))}
          />
        </FormField>
        <FormField label={t("plans.fields.normal")} hint={t("plans.fields.normalHint")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={normal}
            onChange={(e) => setNormal(digits(e.target.value))}
          />
        </FormField>
        <FormField label={t("plans.fields.promotion")}>
          <input
            className={fieldClass}
            maxLength={40}
            value={promo}
            onChange={(e) => setPromo(e.target.value)}
          />
        </FormField>
        <FormField label={t("plans.fields.order")}>
          <input
            className={fieldClass}
            inputMode="numeric"
            value={order}
            onChange={(e) => setOrder(digits(e.target.value))}
          />
        </FormField>
      </div>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        {t("plans.fields.startActive")}
      </label>
    </ConfirmActionDialog>
  );
}

function PlanHistoryDialog({ plan, onClose }: { plan: AdminPlanRow; onClose: () => void }) {
  const t = useTranslations("subscriptionAdmin");
  const locale = useLocale();
  const q = useApiQuery<ApiEnvelope<PlanVersion[]>>(`${BASE}/plans/${plan.code}/history`);
  return (
    <Modal
      open
      title={t("plans.historyTitle", { plan: plan.label })}
      onClose={onClose}
      closeLabel={t("common.close")}
    >
      {q.state === "error" ? (
        <ErrorState title={t("common.loadError")} onRetry={q.refetch} />
      ) : (
        <ol className="flex flex-col gap-3">
          {(q.data?.data ?? []).map((v) => (
            <li key={v.version} className="border-outline-variant/30 rounded-xl border p-3 text-sm">
              <p className="font-semibold">
                v{v.version} · {v.label} · TZS {formatTzs(v.price_tzs)}
                {!v.effective_to && (
                  <span className="text-success ml-2 text-xs">{t("plans.current")}</span>
                )}
              </p>
              <p className="text-on-surface-variant text-xs">
                {t("plans.historyCol.from")}: {formatSubscriptionDate(v.effective_from, locale)} ·{" "}
                {t("plans.historyCol.to")}:{" "}
                {v.effective_to ? formatSubscriptionDate(v.effective_to, locale) : "—"}
              </p>
              <p className="text-on-surface-variant text-xs">
                {t("plans.historyCol.normal")}:{" "}
                {v.normal_price_tzs ? `TZS ${formatTzs(v.normal_price_tzs)}` : t("plans.derived")} ·{" "}
                {t("plans.historyCol.promotion")}: {v.promotion_label ?? "—"} ·{" "}
                {t("plans.historyCol.purchases")}: {v.purchases}
              </p>
              {v.change_reason && (
                <p className="text-on-surface-variant text-xs">
                  {t("plans.historyCol.reason")}: {v.change_reason}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
    </Modal>
  );
}
