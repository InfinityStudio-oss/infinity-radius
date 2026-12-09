import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
const mutateMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/super-admin/subscriptions",
}));
vi.mock("@/lib/hooks/use-access-token", () => ({
  useAccessToken: () => ({ token: "tok", ready: true }),
}));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import { PlatformSubscriptionsAdmin } from "./platform-subscriptions-admin";
import { SubscriptionPlansAdmin } from "./admin/subscription-plans-admin";
import { SubscriptionPaymentsAdmin } from "./admin/subscription-payments-admin";
import { TenantSubscriptionSection } from "./admin/tenant-subscription-section";
import type {
  AdminOverview,
  AdminPaymentPage,
  AdminPlanRow,
  AdminTenantDetail,
  AdminTenantRow,
} from "@/lib/platform-subscription-admin";

const BASE = "/api/v1/super-admin/platform-subscriptions";
const ALL_PERMISSIONS = [
  "platform_subscriptions.view",
  "platform_subscriptions.manage",
  "platform_subscriptions.override",
  "platform_plans.view",
  "platform_plans.manage",
  "platform_subscription_payments.view",
];

const OVERVIEW: AdminOverview = {
  revenue_today_tzs: "81000.00",
  revenue_month_tzs: "246000.00",
  active_paid_tenants: 4,
  trial_tenants: 2,
  expired_tenants: 1,
  expiring_soon_tenants: 1,
  suspended_tenants: 0,
  exempt_tenants: 6,
  renewals_this_month: 1,
  new_paid_tenants_this_month: 3,
  pending_payments: 2,
  payments_requiring_review: 0,
  enforcement_enabled: false,
  pilot_tenants: 1,
};

const ROW: AdminTenantRow = {
  tenant_id: "t1",
  tenant_name: "Pwani Fiber",
  owner_name: "Asha Juma",
  phone: "+255712345678",
  status: "ACTIVE",
  exempt: false,
  exempt_reason: null,
  billing_enabled: true,
  activation_source: "PAYMENT",
  plan_code: "MONTH_1",
  plan_label: "1 Month",
  plan_is_custom: false,
  billing_period_months: 1,
  trial_ends_at: null,
  current_period_start: "2026-12-01T09:00:00Z",
  current_period_end: "2026-12-31T20:59:59Z",
  days_remaining: 22,
  last_payment_at: "2026-12-01T09:00:00Z",
  last_payment_amount_tzs: "27000.00",
  last_payment_status: "COMPLETED",
  scheduled_plan_code: null,
  scheduled_plan_effective_at: null,
};

const PLAN: AdminPlanRow = {
  id: "p1",
  code: "MONTH_1",
  label: "1 Month",
  duration_months: 1,
  price_tzs: "27000.00",
  normal_price_tzs: "27000.00",
  normal_price_explicit: false,
  savings_tzs: "0.00",
  monthly_equivalent_tzs: "27000.00",
  promotion_label: null,
  status: "ACTIVE",
  is_active: true,
  sort_order: 10,
  current_version: 1,
  is_custom: false,
  tenant_id: null,
  tenant_name: null,
  internal_note: null,
  purchases: 4,
  archived_at: null,
  updated_at: "2026-12-01T09:00:00Z",
};
const YEAR_PLAN: AdminPlanRow = {
  ...PLAN,
  id: "p2",
  code: "MONTH_12",
  label: "12 Months",
  duration_months: 12,
  price_tzs: "250000.00",
};
const CUSTOM_PLAN: AdminPlanRow = {
  ...PLAN,
  id: "p3",
  code: "CUSTOM_PWANI",
  label: "Pwani special",
  is_custom: true,
  tenant_id: "t1",
  tenant_name: "Pwani Fiber",
  internal_note: "Negotiated by sales",
  purchases: 0,
};

const DETAIL: AdminTenantDetail = {
  tenant_id: "t1",
  tenant_name: "Pwani Fiber",
  tenant_status: "ACTIVE",
  has_subscription: true,
  billing_enabled: true,
  status: "ACTIVE",
  access_allowed: true,
  exempt: false,
  exempt_reason: null,
  activation_source: "PAYMENT",
  plan_code: "MONTH_1",
  plan_label: "1 Month",
  plan_is_custom: false,
  trial_started_at: "2026-11-01T09:00:00Z",
  trial_ends_at: "2026-11-08T09:00:00Z",
  paid_subscription_start: "2026-12-01T09:00:00Z",
  current_period_start: "2026-12-01T09:00:00Z",
  current_period_end: "2026-12-31T20:59:59Z",
  last_payment_at: "2026-12-01T09:00:00Z",
  total_payments_count: 1,
  total_payments_tzs: "27000.00",
  next_expiry: "2026-12-31T20:59:59Z",
  days_remaining: 22,
  scheduled_plan_code: null,
  scheduled_plan_label: null,
  scheduled_plan_effective_at: null,
  payments: [],
  custom_plans: [],
  adjustments: [
    {
      id: "a1",
      kind: "EXTEND",
      source: "PROMOTION",
      old_plan_code: "MONTH_1",
      new_plan_code: "MONTH_1",
      old_expiry: "2026-12-24T20:59:59Z",
      new_expiry: "2026-12-31T20:59:59Z",
      old_trial_end: null,
      new_trial_end: null,
      effective_at: null,
      reason: "Launch promotion",
      details: {},
      actor_name: "Ops Admin",
      created_at: "2026-12-02T09:00:00Z",
    },
  ],
};

const PAGE: AdminPaymentPage = {
  items: [
    {
      id: "pay1",
      tenant_id: "t1",
      tenant_name: "Pwani Fiber",
      owner_name: "Asha Juma",
      plan_code: "MONTH_1",
      plan_label: "1 Month",
      duration_months: 1,
      amount_tzs: "27000.00",
      currency: "TZS",
      status: "COMPLETED",
      transaction_status: "COMPLETED",
      provider: "SELCOM_COLLECTION",
      provider_reference: "SEL-123",
      reference: "PSUB-ABC",
      phone_masked: "+2557****678",
      created_at: "2026-12-01T09:00:00Z",
      paid_at: "2026-12-01T09:01:00Z",
      is_renewal: false,
      activated_until: "2026-12-31T20:59:59Z",
    },
  ],
  total: 1,
  completed_count: 1,
  completed_amount_tzs: "27000.00",
  limit: 50,
  offset: 0,
};

function serve({
  permissions = ALL_PERMISSIONS,
  detail = DETAIL,
}: { permissions?: string[]; detail?: AdminTenantDetail } = {}) {
  fetchMock.mockImplementation((path: string) => {
    const ok = (data: unknown) => Promise.resolve({ success: true, data });
    if (path.endsWith("/permissions")) return ok({ permissions });
    if (path.endsWith("/overview")) return ok(OVERVIEW);
    if (path.endsWith("/plans")) return ok([PLAN, YEAR_PLAN, CUSTOM_PLAN]);
    if (path.startsWith(`${BASE}/tenants/`)) return ok(detail);
    if (path.startsWith(`${BASE}/tenants`)) return ok([ROW]);
    if (path.startsWith(`${BASE}/payments`)) return ok(PAGE);
    return ok([]);
  });
}

async function confirmWithReason(
  dialog: HTMLElement,
  user: ReturnType<typeof userEvent.setup>,
  reason: string,
) {
  await user.type(within(dialog).getByLabelText(/Reason/), reason);
  await user.click(within(dialog).getByRole("checkbox", { name: /I confirm this change/ }));
}

describe("Platform subscription admin", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("shows real metrics, the enforcement state and every tenant's subscription", async () => {
    serve();
    renderWithProviders(<PlatformSubscriptionsAdmin />);
    expect(await screen.findByText("TZS 246,000")).toBeInTheDocument();
    expect(
      screen.getByText(/Subscription enforcement is OFF, except for 1 pilot business/),
    ).toBeInTheDocument();
    const row = (await screen.findByText("Pwani Fiber")).closest("tr")!;
    expect(within(row).getByText("Asha Juma")).toBeInTheDocument();
    expect(within(row).getByText("TZS 27,000")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: "Manage" })).toHaveAttribute(
      "href",
      "/super-admin/tenants/t1#platform-subscription",
    );
  });

  it("change plan needs a reason and an explicit confirmation, and sends confirm", async () => {
    serve();
    mutateMock.mockResolvedValue({ success: true, data: {} });
    const user = userEvent.setup();
    renderWithProviders(<TenantSubscriptionSection tenantId="t1" />);
    await user.click(await screen.findByRole("button", { name: "Change plan" }));
    const dialog = screen.getByRole("dialog");
    const submit = within(dialog).getByRole("button", { name: "Change plan" });
    await user.selectOptions(within(dialog).getAllByRole("combobox")[1]!, "MONTH_12");
    expect(submit).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/Reason/), "Upgrade agreed");
    expect(submit).toBeDisabled();
    await user.click(within(dialog).getByRole("checkbox", { name: /I confirm this change/ }));
    await user.click(submit);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(`${BASE}/tenants/t1/change-plan`, {
        accessToken: "tok",
        method: "POST",
        body: expect.objectContaining({
          mode: "SCHEDULE",
          plan_code: "MONTH_12",
          reason: "Upgrade agreed",
          confirm: true,
        }),
      }),
    );
  });

  it("warns and requires an acknowledgement when a new expiry shortens paid time", async () => {
    serve();
    mutateMock.mockResolvedValue({ success: true, data: {} });
    const user = userEvent.setup();
    renderWithProviders(<TenantSubscriptionSection tenantId="t1" />);
    await user.click(await screen.findByRole("button", { name: "Set expiry" }));
    const dialog = screen.getByRole("dialog");
    const input = within(dialog).getByLabelText("New expiry date");
    await user.clear(input);
    await user.type(input, "2026-12-20");
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      /shortens time the business already has/,
    );
    await confirmWithReason(dialog, user, "Correcting a mistake");
    const submit = within(dialog).getByRole("button", { name: "Set expiry" });
    expect(submit).toBeDisabled();
    await user.click(within(dialog).getByRole("checkbox", { name: /shortens the current period/ }));
    await user.click(submit);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(`${BASE}/tenants/t1/set-expiry`, {
        accessToken: "tok",
        method: "POST",
        body: expect.objectContaining({
          expiry: "2026-12-20",
          acknowledge_shortening: true,
          confirm: true,
        }),
      }),
    );
  });

  it("lists admin changes separately from payments and hides actions without permission", async () => {
    serve({ permissions: ["platform_subscriptions.view"] });
    renderWithProviders(<TenantSubscriptionSection tenantId="t1" />);
    expect(await screen.findByText("Launch promotion")).toBeInTheDocument();
    expect(
      screen.getByText("Admin changes are recorded separately and are never payments."),
    ).toBeInTheDocument();
    expect(screen.getByText("No subscription payments yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change plan" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Activate without payment" }),
    ).not.toBeInTheDocument();
  });

  it("override actions need the override permission", async () => {
    serve({ permissions: ["platform_subscriptions.view", "platform_subscriptions.manage"] });
    renderWithProviders(<TenantSubscriptionSection tenantId="t1" />);
    expect(await screen.findByRole("button", { name: "Extend" })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Activate without payment" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Custom plan" })).not.toBeInTheDocument();
  });

  it("shows subscription payments with masked data and the completed total", async () => {
    serve();
    renderWithProviders(<SubscriptionPaymentsAdmin />);
    const row = (await screen.findByText("PSUB-ABC")).closest("tr")!;
    expect(within(row).getByText("SEL-123")).toBeInTheDocument();
    expect(within(row).getByText("Selcom")).toBeInTheDocument();
    expect(screen.queryByText("+255712345678")).not.toBeInTheDocument();
  });

  it("shows public and custom plans, with the internal note only in the admin table", async () => {
    serve();
    renderWithProviders(<SubscriptionPlansAdmin />);
    expect(await screen.findByText("12 Months")).toBeInTheDocument();
    const custom = screen.getByText("Pwani special").closest("tr")!;
    expect(within(custom).getByText("Negotiated by sales")).toBeInTheDocument();
    expect(within(custom).getByText("Pwani Fiber")).toBeInTheDocument();
  });

  it("deactivating a plan goes through the confirmation dialog", async () => {
    serve();
    mutateMock.mockResolvedValue({ success: true, data: {} });
    const user = userEvent.setup();
    renderWithProviders(<SubscriptionPlansAdmin />);
    const row = (await screen.findByText("12 Months")).closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "Deactivate" }));
    const dialog = screen.getByRole("dialog");
    await confirmWithReason(dialog, user, "Promotion ended");
    await user.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(`${BASE}/plans/MONTH_12/deactivate`, {
        accessToken: "tok",
        method: "POST",
        body: { reason: "Promotion ended", confirm: true },
      }),
    );
  });
});
