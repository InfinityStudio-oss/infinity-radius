"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTranslations } from "next-intl";
import { StatusBadge, cn } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { FormField, Modal, fieldClass } from "@/components/network/network-ui";

export type Notice = { tone: "success" | "error"; text: string } | null;

const SUB_VARIANT: Record<string, "success" | "warning" | "danger" | "neutral" | "pending"> = {
  TRIAL: "pending",
  ACTIVE: "success",
  EXPIRING: "warning",
  TRIAL_EXPIRED: "danger",
  EXPIRED: "danger",
  SUSPENDED: "danger",
  PAYMENT_PENDING: "warning",
};

const PAY_VARIANT: Record<string, "success" | "warning" | "danger" | "neutral" | "pending"> = {
  COMPLETED: "success",
  PENDING: "pending",
  FAILED: "danger",
  CANCELLED: "neutral",
  EXPIRED: "neutral",
  REQUIRES_REVIEW: "warning",
};

export function SubscriptionStatusBadge({
  status,
  exempt,
}: {
  status: string | null;
  exempt?: boolean;
}) {
  const t = useTranslations("subscription.status");
  if (exempt) return <StatusBadge variant="neutral" label={t("LEGACY")} />;
  const key = status ?? "NONE";
  return <StatusBadge variant={SUB_VARIANT[key] ?? "neutral"} label={t.has(key) ? t(key) : key} />;
}

export function PaymentStatusBadge({ status }: { status: string | null }) {
  const t = useTranslations("subscriptionAdmin.paymentStatus");
  if (!status) return <span>—</span>;
  return (
    <StatusBadge
      variant={PAY_VARIANT[status] ?? "neutral"}
      label={t.has(status) ? t(status) : status}
    />
  );
}

const TABS = [
  { key: "overview", href: "/super-admin/subscriptions" },
  { key: "payments", href: "/super-admin/subscriptions/payments" },
  { key: "plans", href: "/super-admin/subscriptions/plans" },
  { key: "revenue", href: "/super-admin/reports/subscription-revenue" },
] as const;

/** Links between the four Platform Admin subscription pages. */
export function SubscriptionAdminTabs() {
  const t = useTranslations("subscriptionAdmin.tabs");
  const pathname = usePathname();
  return (
    <nav className="flex flex-wrap gap-2" aria-label={t("overview")}>
      {TABS.map((tab) => (
        <Link
          key={tab.key}
          href={tab.href}
          aria-current={pathname === tab.href ? "page" : undefined}
          className={cn(
            "rounded-lg px-3 py-1.5 text-sm font-semibold",
            pathname === tab.href
              ? "bg-primary text-on-primary"
              : "bg-surface-container-high text-on-surface",
          )}
        >
          {t(tab.key)}
        </Link>
      ))}
    </nav>
  );
}

export function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-1">
      <span className="text-on-surface-variant text-sm">{label}</span>
      <span className="text-on-surface text-right text-sm font-medium">{value ?? "—"}</span>
    </div>
  );
}

export interface NotifyState {
  notify_email: boolean;
  notify_sms: boolean;
}

export function NotifyFields({
  value,
  onChange,
}: {
  value: NotifyState;
  onChange: (v: NotifyState) => void;
}) {
  const t = useTranslations("subscriptionAdmin.common");
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="text-on-surface mb-1 text-sm font-semibold">{t("notifyTitle")}</legend>
      <p className="text-on-surface-variant text-xs">{t("notifyInApp")}</p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={value.notify_email}
          onChange={(e) => onChange({ ...value, notify_email: e.target.checked })}
        />
        {t("notifyEmail")}
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={value.notify_sms}
          onChange={(e) => onChange({ ...value, notify_sms: e.target.checked })}
        />
        {t("notifySms")}
      </label>
    </fieldset>
  );
}

/**
 * Every high-impact action goes through this dialog: a reason (>= 5
 * characters) and an explicit "I confirm" tick are required before the
 * submit button enables, and the request carries `confirm: true`, which the
 * API also requires. A 409 `shortens_paid_time` from the API reveals the
 * shortening acknowledgement instead of failing silently.
 */
export function ConfirmActionDialog({
  title,
  description,
  submitLabel,
  path,
  method = "POST",
  buildBody,
  valid = true,
  children,
  warning,
  requireAck = false,
  onClose,
  onDone,
}: {
  title: string;
  description?: ReactNode;
  submitLabel: string;
  path: string;
  method?: "POST" | "PUT";
  buildBody: (
    reason: string,
    extras: { acknowledge_shortening: boolean },
  ) => Record<string, unknown>;
  valid?: boolean;
  children?: ReactNode;
  warning?: ReactNode;
  /** Shortening already detected client-side: the acknowledgement is required. */
  requireAck?: boolean;
  onClose: () => void;
  onDone: () => void;
}) {
  const t = useTranslations("subscriptionAdmin.common");
  const { token } = useAccessToken();
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [ack, setAck] = useState(false);
  const [serverAsksAck, setServerAsksAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const needsAck = requireAck || serverAsksAck;

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await apiMutate(path, {
        accessToken: token,
        method,
        body: {
          ...buildBody(reason.trim(), { acknowledge_shortening: ack }),
          reason: reason.trim(),
          confirm: true,
        },
      });
      onDone();
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 409 && !ack) {
        setServerAsksAck(true);
        setError(t("shortenServer"));
      } else {
        setError(err instanceof ApiClientError ? err.message : t("actionFailed"));
      }
      setBusy(false);
    }
  }

  const ready = valid && confirmed && reason.trim().length >= 5 && (!needsAck || ack) && !busy;

  return (
    <Modal open title={title} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col gap-4">
        {description && <div className="text-on-surface-variant text-sm">{description}</div>}
        {children}
        {warning && (
          <div
            role="alert"
            className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm"
          >
            {warning}
          </div>
        )}
        {needsAck && (
          <label className="flex items-start gap-2 text-sm font-semibold">
            <input
              type="checkbox"
              checked={ack}
              onChange={(e) => setAck(e.target.checked)}
              className="mt-0.5"
            />
            {t("shortenAck")}
          </label>
        )}
        <FormField label={t("reason")} hint={t("reasonHint")}>
          <textarea
            className={fieldClass}
            rows={3}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </FormField>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
            className="mt-0.5"
          />
          {t("confirmCheck")}
        </label>
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="text-on-surface-variant rounded-xl px-4 py-2.5 text-sm font-semibold"
          >
            {t("cancel")}
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={!ready}
            className="bg-primary text-on-primary rounded-xl px-4 py-2.5 text-sm font-semibold disabled:opacity-50"
          >
            {busy ? t("saving") : submitLabel}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export function Table({
  head,
  children,
  minWidth = 900,
}: {
  head: string[];
  children: ReactNode;
  minWidth?: number;
}) {
  return (
    <div className="border-outline-variant/30 overflow-x-auto rounded-xl border">
      <table className="w-full text-left text-sm" style={{ minWidth }}>
        <thead className="bg-surface-container-low text-on-surface-variant text-xs">
          <tr>
            {head.map((h) => (
              <th key={h} className="whitespace-nowrap px-3 py-2 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export const td = "border-outline-variant/20 border-t px-3 py-2 align-top";
export { fieldClass };
