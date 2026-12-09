/**
 * Platform Admin views of Infinity Billing's own subscriptions (what
 * businesses pay Infinity Billing). Never tenant customer money.
 *
 * Every action is enforced by the API with explicit platform permissions;
 * the UI only hides what the signed-in user cannot do.
 */
import { useApiQuery } from "@/lib/hooks/use-api-query";
import type { ApiEnvelope } from "@/lib/api-types";
import { clientEnv } from "@/lib/env";
import { formatTzs } from "@/lib/platform-subscription";

export const ADMIN_SUBSCRIPTIONS_BASE = "/api/v1/super-admin/platform-subscriptions";

export type PlatformPermission =
  | "platform_subscriptions.view"
  | "platform_subscriptions.manage"
  | "platform_subscriptions.override"
  | "platform_plans.view"
  | "platform_plans.manage"
  | "platform_subscription_payments.view";

export interface AdminOverview {
  revenue_today_tzs: string;
  revenue_month_tzs: string;
  active_paid_tenants: number;
  trial_tenants: number;
  expired_tenants: number;
  expiring_soon_tenants: number;
  suspended_tenants: number;
  exempt_tenants: number;
  renewals_this_month: number;
  new_paid_tenants_this_month: number;
  pending_payments: number;
  payments_requiring_review: number;
  enforcement_enabled: boolean;
  pilot_tenants: number;
}

export interface AdminTenantRow {
  tenant_id: string;
  tenant_name: string;
  owner_name: string | null;
  phone: string | null;
  status: string;
  exempt: boolean;
  exempt_reason: string | null;
  billing_enabled: boolean;
  activation_source: string | null;
  plan_code: string | null;
  plan_label: string | null;
  plan_is_custom: boolean;
  billing_period_months: number | null;
  trial_ends_at: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  days_remaining: number | null;
  last_payment_at: string | null;
  last_payment_amount_tzs: string | null;
  last_payment_status: string | null;
  scheduled_plan_code: string | null;
  scheduled_plan_effective_at: string | null;
}

export type AdminPaymentStatus =
  "PENDING" | "COMPLETED" | "FAILED" | "CANCELLED" | "EXPIRED" | "REQUIRES_REVIEW";
export const ADMIN_PAYMENT_STATUSES: AdminPaymentStatus[] = [
  "COMPLETED",
  "PENDING",
  "FAILED",
  "CANCELLED",
  "EXPIRED",
  "REQUIRES_REVIEW",
];

export interface AdminPaymentRow {
  id: string;
  tenant_id: string;
  tenant_name: string;
  owner_name: string | null;
  plan_code: string;
  plan_label: string;
  duration_months: number;
  amount_tzs: string;
  currency: string;
  status: AdminPaymentStatus;
  transaction_status: string;
  provider: string | null;
  provider_reference: string | null;
  reference: string;
  phone_masked: string | null;
  created_at: string;
  paid_at: string | null;
  is_renewal: boolean;
  activated_until: string | null;
}

export interface AdminPaymentDetail extends AdminPaymentRow {
  plan_version: number | null;
  channel: string | null;
  stk_requested_at: string | null;
  completed_at: string | null;
  failed_at: string | null;
  provider_message: string | null;
  applied_at: string | null;
  subscription_before: string | null;
  subscription_after: string | null;
  period_start: string | null;
}

export interface AdminPaymentPage {
  items: AdminPaymentRow[];
  total: number;
  completed_count: number;
  completed_amount_tzs: string;
  limit: number;
  offset: number;
}

export interface AdminPlanRow {
  id: string;
  code: string;
  label: string;
  duration_months: number;
  price_tzs: string;
  normal_price_tzs: string;
  normal_price_explicit: boolean;
  savings_tzs: string;
  monthly_equivalent_tzs: string;
  promotion_label: string | null;
  status: "ACTIVE" | "INACTIVE" | "ARCHIVED";
  is_active: boolean;
  sort_order: number;
  current_version: number;
  is_custom: boolean;
  tenant_id: string | null;
  tenant_name: string | null;
  internal_note: string | null;
  purchases: number;
  archived_at: string | null;
  updated_at: string;
}

export interface PlanVersion {
  version: number;
  label: string;
  duration_months: number;
  price_tzs: string;
  normal_price_tzs: string | null;
  promotion_label: string | null;
  effective_from: string;
  effective_to: string | null;
  change_reason: string | null;
  purchases: number;
}

export interface Adjustment {
  id: string;
  kind: string;
  source: string;
  old_plan_code: string | null;
  new_plan_code: string | null;
  old_expiry: string | null;
  new_expiry: string | null;
  old_trial_end: string | null;
  new_trial_end: string | null;
  effective_at: string | null;
  reason: string;
  details: Record<string, unknown>;
  actor_name: string | null;
  created_at: string;
}

export interface AdminTenantDetail {
  tenant_id: string;
  tenant_name: string;
  tenant_status: string;
  has_subscription: boolean;
  billing_enabled: boolean;
  status: string | null;
  access_allowed: boolean;
  exempt: boolean;
  exempt_reason: string | null;
  activation_source: string | null;
  plan_code: string | null;
  plan_label: string | null;
  plan_is_custom: boolean;
  trial_started_at: string | null;
  trial_ends_at: string | null;
  paid_subscription_start: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  last_payment_at: string | null;
  total_payments_count: number;
  total_payments_tzs: string;
  next_expiry: string | null;
  days_remaining: number | null;
  scheduled_plan_code: string | null;
  scheduled_plan_label: string | null;
  scheduled_plan_effective_at: string | null;
  payments: AdminPaymentRow[];
  custom_plans: AdminPlanRow[];
  adjustments: Adjustment[];
}

export interface RevenueReport {
  date_from: string;
  date_to: string;
  gross_revenue_tzs: string;
  payments_count: number;
  new_paid_tenants: number;
  renewals: number;
  average_paid_duration_months: string | null;
  by_plan: { plan_code: string; plan_label: string; payments: number; revenue_tzs: string }[];
  by_month: { month: string; payments: number; revenue_tzs: string }[];
}

/** The signed-in user's platform permissions (empty while loading or on error). */
export function usePlatformPermissions(): {
  ready: boolean;
  can: (p: PlatformPermission) => boolean;
} {
  const q = useApiQuery<ApiEnvelope<{ permissions: string[] }>>(
    `${ADMIN_SUBSCRIPTIONS_BASE}/permissions`,
  );
  const granted = new Set(q.data?.data.permissions ?? []);
  return { ready: q.state !== "loading", can: (p) => granted.has(p) };
}

export const money = (value: string | number | null | undefined): string =>
  value === null || value === undefined || value === "" ? "—" : `TZS ${formatTzs(value)}`;

/** yyyy-mm-dd for <input type="date">, in Dar es Salaam. */
export function isoDate(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Dar_es_Salaam" }).format(
    new Date(iso),
  );
}

export function todayIsoDate(): string {
  return isoDate(new Date().toISOString());
}

export function queryString(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

/** Authenticated fetch, then a local blob: the export never goes through a URL with a token. */
export async function downloadCsv(
  path: string,
  token: string | null,
  filename: string,
): Promise<void> {
  const response = await fetch(`${clientEnv.NEXT_PUBLIC_API_BASE_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) throw new Error(`Export failed with ${response.status}`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}
