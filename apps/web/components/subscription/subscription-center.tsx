"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { CheckCircle2, Clock3, Crown, Loader2, Lock, Smartphone, XCircle } from "lucide-react";
import { ErrorState, LoadingSkeletonCard, StatusBadge, cn } from "@infinity-radius/ui";
import { ApiClientError, apiFetch, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { FormField, Modal, fieldClass } from "@/components/network/network-ui";
import {
  PLATFORM_SUBSCRIPTION_BASE as BASE,
  displayPhone,
  formatSubscriptionDate,
  formatTzs,
  looksLikeTzPhone,
  type PaymentState,
  type PlatformPayment,
  type PlatformPlan,
  type PlatformSubscription,
  type SubscriptionStatus,
} from "@/lib/platform-subscription";

const POLL_MS = 4000;
const POLL_PATIENCE_MS = 3 * 60 * 1000;

const STATUS_VARIANT: Record<SubscriptionStatus, "success" | "warning" | "danger" | "neutral" | "pending"> = {
  TRIAL: "pending",
  ACTIVE: "success",
  EXPIRING: "warning",
  PAYMENT_PENDING: "warning",
  TRIAL_EXPIRED: "danger",
  EXPIRED: "danger",
  SUSPENDED: "danger",
};

const PAYMENT_VARIANT: Record<PaymentState, "success" | "warning" | "danger" | "neutral"> = {
  success: "success",
  pending: "warning",
  review: "warning",
  failed: "danger",
  cancelled: "neutral",
};

type Phase =
  | { kind: "idle" }
  | { kind: "confirm"; plan: PlatformPlan }
  | { kind: "waiting"; payment: PlatformPayment; since: number }
  | { kind: "done"; payment: PlatformPayment };

/**
 * Account → Subscription, and (mode="paywall") the full-page gate shown
 * when a trial or subscription has ended. The backend is authoritative for
 * everything here: prices, status, and whether a payment succeeded.
 */
export function SubscriptionCenter({ mode = "page" }: { mode?: "page" | "paywall" }) {
  const t = useTranslations("subscription");
  const locale = useLocale();
  const { token } = useAccessToken();
  const status = useApiQuery<ApiEnvelope<PlatformSubscription>>(BASE);
  const plans = useApiQuery<ApiEnvelope<PlatformPlan[]>>(`${BASE}/plans`);
  const history = useApiQuery<ApiEnvelope<PlatformPayment[]>>(`${BASE}/history`);
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const resumed = useRef(false);

  // Keep showing the last loaded state while refreshing, so an open payment
  // dialog never disappears behind a loading skeleton.
  const sub = useKept(status.data?.data ?? null);
  const planList = useKept(plans.data?.data ?? null);
  const refetchAll = useCallback(() => {
    status.refetch();
    history.refetch();
  }, [status, history]);

  // A payment still in flight (page refresh, another tab): resume waiting
  // on it instead of offering a second STK push.
  useEffect(() => {
    if (resumed.current || !sub?.pending_payment_id || !token) return;
    resumed.current = true;
    apiFetch<ApiEnvelope<PlatformPayment>>(`${BASE}/payments/${sub.pending_payment_id}`, { accessToken: token })
      .then((r) => setPhase({ kind: "waiting", payment: r.data, since: Date.now() }))
      .catch(() => undefined);
  }, [sub?.pending_payment_id, token]);

  if (!sub || !planList) {
    if (status.state === "error" || plans.state === "error") {
      return <ErrorState title={t("loadError")} onRetry={refetchAll} />;
    }
    return <LoadingSkeletonCard />;
  }
  if (status.state === "error" && plans.state === "error") {
    return <ErrorState title={t("loadError")} onRetry={refetchAll} />;
  }

  const blocked = sub.billing_enabled && !sub.access_allowed;
  const available = planList;
  const canPay = sub.payments_available && sub.status !== "SUSPENDED";

  return (
    <div className={cn("flex flex-col gap-6", mode === "paywall" && "pb-28 sm:pb-0")}>
      {mode === "paywall" ? (
        <PaywallHeader sub={sub} />
      ) : (
        <StatusCard sub={sub} locale={locale} />
      )}

      {sub.status === "SUSPENDED" && (
        <p className="text-on-surface-variant rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm">
          {t("suspendedNote")}
        </p>
      )}
      {!sub.billing_enabled && mode === "page" && (
        <p className="text-on-surface-variant bg-surface-container-low rounded-xl px-4 py-3 text-sm">
          {t("notYetAvailable")}
        </p>
      )}

      <section aria-labelledby="plans-heading" className="flex flex-col gap-3">
        <div className="flex items-end justify-between gap-2">
          <h2 id="plans-heading" className="text-on-surface text-base font-bold">
            {blocked ? t("choosePlan") : t("availablePlans")}
          </h2>
          {!sub.payments_available && sub.billing_enabled && (
            <span className="text-on-surface-variant text-xs">{t("paymentsUnavailable")}</span>
          )}
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {available.map((plan) => (
            <PlanCard
              key={plan.code}
              plan={plan}
              current={sub.plan_code === plan.code && !blocked}
              disabled={!canPay || phase.kind === "waiting"}
              onChoose={() => setPhase({ kind: "confirm", plan })}
            />
          ))}
        </div>
      </section>

      {mode === "page" && <PaymentHistory rows={history.data?.data ?? []} locale={locale} />}

      {mode === "paywall" && (
        <p className="text-on-surface-variant text-center text-xs">
          {t("paywallFooter")}{" "}
          <Link href="/support" className="text-primary font-semibold">
            {t("contactSupport")}
          </Link>
        </p>
      )}

      {phase.kind === "confirm" && (
        <CheckoutDialog
          plan={phase.plan}
          token={token}
          onClose={() => setPhase({ kind: "idle" })}
          onStarted={(payment) => {
            if (payment.state === "pending") {
              setPhase({ kind: "waiting", payment, since: Date.now() });
            } else {
              setPhase({ kind: "done", payment });
            }
            refetchAll();
          }}
        />
      )}
      {phase.kind === "waiting" && (
        <WaitingDialog
          payment={phase.payment}
          since={phase.since}
          token={token}
          onSettled={(payment) => {
            setPhase({ kind: "done", payment });
            refetchAll();
          }}
          onClose={() => setPhase({ kind: "idle" })}
        />
      )}
      {phase.kind === "done" && (
        <ResultDialog
          payment={phase.payment}
          locale={locale}
          paywall={mode === "paywall"}
          onRetry={() => {
            const plan = available.find((p) => p.code === phase.payment.plan_code);
            setPhase(plan ? { kind: "confirm", plan } : { kind: "idle" });
          }}
          onClose={() => setPhase({ kind: "idle" })}
        />
      )}
    </div>
  );
}

/** The latest non-null value seen (React's "adjust state on change" pattern). */
function useKept<T>(value: T | null): T | null {
  const [kept, setKept] = useState<T | null>(value);
  if (value !== null && value !== kept) setKept(value);
  return value ?? kept;
}

function PaywallHeader({ sub }: { sub: PlatformSubscription }) {
  const t = useTranslations("subscription");
  const title =
    sub.status === "EXPIRED"
      ? t("paywall.expiredTitle")
      : sub.status === "SUSPENDED"
        ? t("paywall.suspendedTitle")
        : sub.status === "PAYMENT_PENDING"
          ? t("paywall.pendingTitle")
          : t("paywall.trialTitle");
  return (
    <header className="flex flex-col items-center gap-3 pt-2 text-center">
      <span className="bg-primary/12 text-primary flex h-12 w-12 items-center justify-center rounded-full">
        <Lock size={22} aria-hidden="true" />
      </span>
      <h1 className="text-on-surface text-xl font-bold sm:text-2xl">{title}</h1>
      <p className="text-on-surface-variant max-w-md text-sm">{t("paywall.body")}</p>
      <p className="text-on-surface-variant text-xs">{t("paywall.dataSafe")}</p>
    </header>
  );
}

function StatusCard({ sub, locale }: { sub: PlatformSubscription; locale: string }) {
  const t = useTranslations("subscription");
  const statusLabel = sub.exempt ? t("status.LEGACY") : sub.status ? t(`status.${sub.status}`) : t("status.NONE");
  const variant = sub.exempt ? "success" : sub.status ? STATUS_VARIANT[sub.status] : "neutral";
  const inTrial = sub.status === "TRIAL";
  const end = inTrial ? sub.trial_ends_at : sub.current_period_end;
  const rows: { label: string; value: string }[] = [
    { label: t("currentPlan"), value: sub.plan_label ?? (inTrial ? t("freeTrial") : "—") },
    {
      label: inTrial ? t("trialEnds") : t("subscriptionEnds"),
      value: end ? formatSubscriptionDate(end, locale) : "—",
    },
    {
      label: t("nextRenewal"),
      value: sub.current_period_end ? formatSubscriptionDate(sub.current_period_end, locale) : "—",
    },
    {
      label: t("lastPayment"),
      value: sub.last_payment_at ? formatSubscriptionDate(sub.last_payment_at, locale) : "—",
    },
  ];
  return (
    <section className="bg-surface-container-lowest border-outline-variant/30 rounded-2xl border p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className="bg-primary/12 text-primary flex h-10 w-10 items-center justify-center rounded-xl">
            <Crown size={20} aria-hidden="true" />
          </span>
          <div>
            <p className="text-on-surface-variant text-xs font-semibold">{t("title")}</p>
            <p className="text-on-surface text-base font-bold">{t("currentStatus")}</p>
          </div>
        </div>
        <StatusBadge variant={variant} label={statusLabel} />
      </div>
      {sub.days_remaining !== null && (inTrial || sub.status === "ACTIVE" || sub.status === "EXPIRING") && (
        <p className="text-on-surface mt-3 text-sm">{t("daysRemaining", { count: sub.days_remaining })}</p>
      )}
      {sub.exempt && <p className="text-on-surface-variant mt-3 text-sm">{t("legacyNote")}</p>}
      {sub.scheduled_plan_label && sub.scheduled_plan_effective_at && (
        <p className="text-on-surface mt-3 text-sm">
          {t("scheduledChange", {
            plan: sub.scheduled_plan_label,
            date: formatSubscriptionDate(sub.scheduled_plan_effective_at, locale),
          })}
        </p>
      )}
      <dl className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {rows.map((row) => (
          <div key={row.label} className="bg-surface-container-low rounded-xl px-3 py-2">
            <dt className="text-on-surface-variant text-xs">{row.label}</dt>
            <dd className="text-on-surface text-sm font-semibold">{row.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function PlanCard({
  plan,
  current,
  disabled,
  onChoose,
}: {
  plan: PlatformPlan;
  current: boolean;
  disabled: boolean;
  onChoose: () => void;
}) {
  const t = useTranslations("subscription");
  const best = plan.duration_months === 12;
  const saves = Number(plan.savings_tzs) > 0;
  return (
    <article
      className={cn(
        "bg-surface-container-lowest relative flex flex-col gap-3 rounded-2xl border p-4",
        best ? "border-primary shadow-sm" : "border-outline-variant/40",
      )}
      data-testid={`plan-${plan.code}`}
    >
      {best && (
        <span className="bg-primary text-on-primary absolute -top-2.5 left-4 rounded-full px-2.5 py-0.5 text-[11px] font-bold tracking-wide uppercase">
          {t("bestValue")}
        </span>
      )}
      <div>
        <p className="text-on-surface text-sm font-semibold">{t("duration", { count: plan.duration_months })}</p>
        <p className="text-on-surface mt-1 text-2xl font-bold tabular-nums">TZS {formatTzs(plan.price_tzs)}</p>
        {plan.duration_months > 1 && (
          <p className="text-on-surface-variant text-xs">
            {t("perMonth", { amount: formatTzs(plan.monthly_equivalent_tzs) })}
          </p>
        )}
      </div>
      <div className="flex min-h-6 flex-wrap gap-1.5">
        {saves ? (
          <span className="rounded-full bg-emerald-500/12 px-2 py-0.5 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
            {t("save", { amount: formatTzs(plan.savings_tzs) })}
          </span>
        ) : (
          <span className="bg-surface-container-low text-on-surface-variant rounded-full px-2 py-0.5 text-xs font-semibold">
            {t("flexible")}
          </span>
        )}
        {saves && (
          <span className="text-on-surface-variant text-xs line-through">TZS {formatTzs(plan.normal_price_tzs)}</span>
        )}
      </div>
      <button
        type="button"
        onClick={onChoose}
        disabled={disabled}
        className={cn(
          "mt-auto rounded-xl px-4 py-2.5 text-sm font-semibold disabled:opacity-50",
          best ? "bg-primary text-on-primary" : "bg-surface-container-high text-on-surface",
        )}
      >
        {current ? t("renew") : t("choose")}
      </button>
    </article>
  );
}

function CheckoutDialog({
  plan,
  token,
  onClose,
  onStarted,
}: {
  plan: PlatformPlan;
  token: string | null;
  onClose: () => void;
  onStarted: (payment: PlatformPayment) => void;
}) {
  const t = useTranslations("subscription");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = looksLikeTzPhone(phone);
  const amount = formatTzs(plan.price_tzs);

  async function pay() {
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<PlatformPayment>>(`${BASE}/payments`, {
        accessToken: token,
        method: "POST",
        // Plan code and phone ONLY: the server decides the price.
        body: { plan_code: plan.code, phone },
      });
      onStarted(res.data);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("checkout.error"));
      setBusy(false);
    }
  }

  return (
    <Modal open title={t("checkout.title")} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col gap-4">
        <dl className="bg-surface-container-low grid grid-cols-2 gap-3 rounded-xl p-3 text-sm">
          <div>
            <dt className="text-on-surface-variant text-xs">{t("checkout.subscription")}</dt>
            <dd className="text-on-surface font-semibold">{t("duration", { count: plan.duration_months })}</dd>
          </div>
          <div>
            <dt className="text-on-surface-variant text-xs">{t("checkout.amount")}</dt>
            <dd className="text-on-surface font-semibold tabular-nums">TZS {amount}</dd>
          </div>
        </dl>
        <FormField label={t("checkout.phone")} hint={t("checkout.phoneHint")}>
          <input
            className={fieldClass}
            inputMode="tel"
            autoComplete="tel"
            placeholder="07XX XXX XXX"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            disabled={busy}
          />
        </FormField>
        {valid && (
          <p className="text-on-surface-variant text-xs" data-testid="confirm-phone">
            {t("checkout.confirmPhone", { phone: displayPhone(phone) })}
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <button
          type="button"
          onClick={pay}
          disabled={!valid || busy}
          className="bg-primary text-on-primary sticky bottom-0 flex items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-semibold disabled:opacity-50"
        >
          {busy ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Smartphone size={16} aria-hidden="true" />}
          {t("checkout.pay", { amount })}
        </button>
      </div>
    </Modal>
  );
}

function WaitingDialog({
  payment,
  since,
  token,
  onSettled,
  onClose,
}: {
  payment: PlatformPayment;
  since: number;
  token: string | null;
  onSettled: (payment: PlatformPayment) => void;
  onClose: () => void;
}) {
  const t = useTranslations("subscription");
  const [current, setCurrent] = useState(payment);
  const [slow, setSlow] = useState(false);

  const check = useCallback(async () => {
    try {
      const res = await apiFetch<ApiEnvelope<PlatformPayment>>(`${BASE}/payments/${payment.id}`, {
        accessToken: token,
      });
      setCurrent(res.data);
      if (res.data.state !== "pending") onSettled(res.data);
    } catch {
      // Transient: the next tick tries again. Never treated as a result.
    }
  }, [payment.id, token, onSettled]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (Date.now() - since > POLL_PATIENCE_MS) setSlow(true);
      void check();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [check, since]);

  return (
    <Modal open title={t("waiting.title")} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col items-center gap-3 py-2 text-center" aria-live="polite">
        <span className="bg-primary/12 text-primary flex h-12 w-12 items-center justify-center rounded-full">
          <Loader2 size={22} className="animate-spin" aria-hidden="true" />
        </span>
        <p className="text-on-surface text-base font-semibold">{t("waiting.sent")}</p>
        <p className="text-on-surface-variant text-sm">{t("waiting.approve")}</p>
        <dl className="bg-surface-container-low mt-2 grid w-full grid-cols-3 gap-2 rounded-xl p-3 text-left text-xs">
          <div>
            <dt className="text-on-surface-variant">{t("checkout.subscription")}</dt>
            <dd className="text-on-surface font-semibold">{t("duration", { count: current.duration_months })}</dd>
          </div>
          <div>
            <dt className="text-on-surface-variant">{t("checkout.amount")}</dt>
            <dd className="text-on-surface font-semibold">TZS {formatTzs(current.amount_tzs)}</dd>
          </div>
          <div>
            <dt className="text-on-surface-variant">{t("checkout.phone")}</dt>
            <dd className="text-on-surface font-semibold">{current.phone_masked ?? "—"}</dd>
          </div>
        </dl>
        {slow && <p className="text-on-surface-variant text-xs">{t("waiting.slow")}</p>}
        <button type="button" onClick={() => void check()} className="text-primary text-sm font-semibold">
          {t("waiting.checkNow")}
        </button>
      </div>
    </Modal>
  );
}

function ResultDialog({
  payment,
  locale,
  paywall,
  onRetry,
  onClose,
}: {
  payment: PlatformPayment;
  locale: string;
  paywall: boolean;
  onRetry: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("subscription");
  const state = payment.state;
  const icon =
    state === "success" ? (
      <CheckCircle2 size={26} className="text-emerald-600" aria-hidden="true" />
    ) : state === "review" || state === "pending" ? (
      <Clock3 size={26} className="text-amber-600" aria-hidden="true" />
    ) : (
      <XCircle size={26} className="text-red-600" aria-hidden="true" />
    );
  return (
    <Modal open title={t(`result.${state}.title`)} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col items-center gap-3 py-2 text-center" role="status">
        {icon}
        <p className="text-on-surface text-base font-semibold">{t(`result.${state}.title`)}</p>
        <p className="text-on-surface-variant text-sm">
          {state === "failed" && payment.failure_kind === "not_sent"
            ? t("result.failed.notSent")
            : t(`result.${state}.body`, {
                date: formatSubscriptionDate(payment.period_end, locale),
              })}
        </p>
        {state === "success" ? (
          <Link
            href="/dashboard"
            className="bg-primary text-on-primary mt-2 w-full rounded-xl px-4 py-3 text-sm font-semibold"
            // The dashboard layout re-checks the subscription on the server.
            prefetch={!paywall}
          >
            {t("result.continue")}
          </Link>
        ) : state === "failed" || state === "cancelled" ? (
          <button
            type="button"
            onClick={onRetry}
            className="bg-primary text-on-primary mt-2 w-full rounded-xl px-4 py-3 text-sm font-semibold"
          >
            {t("result.tryAgain")}
          </button>
        ) : null}
      </div>
    </Modal>
  );
}

function PaymentHistory({ rows, locale }: { rows: PlatformPayment[]; locale: string }) {
  const t = useTranslations("subscription");
  return (
    <section aria-labelledby="history-heading" className="flex flex-col gap-3">
      <h2 id="history-heading" className="text-on-surface text-base font-bold">
        {t("history.title")}
      </h2>
      {rows.length === 0 ? (
        <p className="text-on-surface-variant bg-surface-container-low rounded-xl px-4 py-3 text-sm">{t("history.empty")}</p>
      ) : (
        <div className="border-outline-variant/30 overflow-x-auto rounded-xl border">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="bg-surface-container-low text-on-surface-variant text-xs">
              <tr>
                <th className="px-3 py-2 font-semibold">{t("history.date")}</th>
                <th className="px-3 py-2 font-semibold">{t("history.plan")}</th>
                <th className="px-3 py-2 font-semibold">{t("history.period")}</th>
                <th className="px-3 py-2 font-semibold">{t("history.amount")}</th>
                <th className="px-3 py-2 font-semibold">{t("history.status")}</th>
                <th className="px-3 py-2 font-semibold">{t("history.reference")}</th>
                <th className="px-3 py-2 font-semibold">{t("history.until")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-outline-variant/20 border-t">
                  <td className="px-3 py-2">{formatSubscriptionDate(row.created_at, locale)}</td>
                  <td className="px-3 py-2">{t("duration", { count: row.duration_months })}</td>
                  <td className="px-3 py-2">
                    {row.period_start
                      ? `${formatSubscriptionDate(row.period_start, locale)} – ${formatSubscriptionDate(row.period_end, locale)}`
                      : "—"}
                  </td>
                  <td className="px-3 py-2 tabular-nums">TZS {formatTzs(row.amount_tzs)}</td>
                  <td className="px-3 py-2">
                    <StatusBadge variant={PAYMENT_VARIANT[row.state]} label={t(`paymentState.${row.state}`)} />
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{row.provider_reference ?? row.reference.slice(0, 12)}</td>
                  <td className="px-3 py-2">{row.period_end ? formatSubscriptionDate(row.period_end, locale) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

