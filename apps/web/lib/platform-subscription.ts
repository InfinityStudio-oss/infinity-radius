/**
 * Infinity Billing platform subscription: what a business pays Infinity
 * Billing for the software. Never a customer package. Prices come only from
 * the API (`/api/v1/platform-subscription/plans`); the browser sends a plan
 * code and a phone number, never an amount.
 */

export const PLATFORM_SUBSCRIPTION_BASE = "/api/v1/platform-subscription";
export const PAYWALL_PATH = "/account/subscription";
export const SUBSCRIPTION_PAGE_PATH = "/dashboard/account/subscription";

export type SubscriptionStatus =
  | "TRIAL"
  | "TRIAL_EXPIRED"
  | "PAYMENT_PENDING"
  | "ACTIVE"
  | "EXPIRING"
  | "EXPIRED"
  | "SUSPENDED";

export interface PlatformSubscription {
  billing_enabled: boolean;
  status: SubscriptionStatus | null;
  access_allowed: boolean;
  exempt: boolean;
  plan_code: string | null;
  plan_label: string | null;
  trial_started_at: string | null;
  trial_ends_at: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  days_remaining: number | null;
  last_payment_at: string | null;
  scheduled_plan_label: string | null;
  scheduled_plan_effective_at: string | null;
  pending_payment_id: string | null;
  payments_available: boolean;
}

export interface PlatformPlan {
  code: string;
  label: string;
  duration_months: number;
  price_tzs: string;
  normal_price_tzs: string;
  savings_tzs: string;
  monthly_equivalent_tzs: string;
  promotion_label: string | null;
  is_active: boolean;
  sort_order: number;
  /** Negotiated plan only this business can see. */
  is_custom?: boolean;
}

export type PaymentState = "pending" | "success" | "failed" | "cancelled" | "review";

export interface PlatformPayment {
  id: string;
  plan_code: string;
  plan_label: string;
  duration_months: number;
  amount_tzs: string;
  currency: string;
  state: PaymentState;
  transaction_status: string;
  phone_masked: string | null;
  provider_reference: string | null;
  reference: string;
  created_at: string;
  paid_at: string | null;
  period_start: string | null;
  period_end: string | null;
  created: boolean;
  /** "not_sent": the provider refused to start the payment; no prompt reached the phone. */
  failure_kind?: "not_sent" | null;
}

/** Whole shillings with thousands separators, e.g. "81,000". */
export function formatTzs(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const n = Math.round(Number(value));
  if (!Number.isFinite(n)) return "";
  return n.toLocaleString("en-US");
}

/** Local-date display in Dar es Salaam, e.g. "15 Dec 2026". */
export function formatSubscriptionDate(iso: string | null | undefined, locale = "en"): string {
  if (!iso) return "";
  return new Intl.DateTimeFormat(locale === "sw" ? "sw-TZ" : "en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "Africa/Dar_es_Salaam",
  }).format(new Date(iso));
}

/** Mirrors the server's phone rule for instant feedback; the server decides. */
export function looksLikeTzPhone(raw: string): boolean {
  const digits = raw.replace(/[\s-]/g, "");
  return /^(?:\+?255|0)[67]\d{8}$/.test(digits);
}

/** "+255 7XX XXX XXX"-style display of what the user typed. */
export function displayPhone(raw: string): string {
  const digits = raw.replace(/\D/g, "");
  const local = digits.startsWith("255") ? digits.slice(3) : digits.replace(/^0/, "");
  if (local.length !== 9) return raw;
  return `+255 ${local.slice(0, 3)} ${local.slice(3, 6)} ${local.slice(6)}`;
}

export const BLOCKED_STATUSES: SubscriptionStatus[] = ["TRIAL_EXPIRED", "EXPIRED", "PAYMENT_PENDING", "SUSPENDED"];
