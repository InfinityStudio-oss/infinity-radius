import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";
import type { PlatformPayment, PlatformPlan, PlatformSubscription } from "@/lib/platform-subscription";

const fetchMock = vi.fn();
const mutateMock = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn(), replace: vi.fn() }) }));
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import { SubscriptionCenter } from "./subscription-center";
import { PlatformTrialBanner } from "./platform-trial-banner";

const PLANS: PlatformPlan[] = [
  { code: "MONTHLY", label: "1 Month", duration_months: 1, price_tzs: "15000.00", normal_price_tzs: "15000.00", savings_tzs: "0", monthly_equivalent_tzs: "15000", promotion_label: "Flexible", is_active: true, sort_order: 10 },
  { code: "QUARTERLY", label: "3 Months", duration_months: 3, price_tzs: "42000.00", normal_price_tzs: "45000.00", savings_tzs: "3000.00", monthly_equivalent_tzs: "14000", promotion_label: null, is_active: true, sort_order: 20 },
  { code: "SEMIANNUAL", label: "6 Months", duration_months: 6, price_tzs: "81000.00", normal_price_tzs: "90000.00", savings_tzs: "9000.00", monthly_equivalent_tzs: "13500", promotion_label: null, is_active: true, sort_order: 30 },
  { code: "ANNUAL", label: "12 Months", duration_months: 12, price_tzs: "150000.00", normal_price_tzs: "180000.00", savings_tzs: "30000.00", monthly_equivalent_tzs: "12500", promotion_label: "Best Value", is_active: true, sort_order: 40 },
];

const TRIAL: PlatformSubscription = {
  billing_enabled: true,
  status: "TRIAL",
  access_allowed: true,
  exempt: false,
  plan_code: null,
  plan_label: null,
  trial_started_at: "2026-12-08T09:00:00Z",
  trial_ends_at: "2026-12-15T09:00:00Z",
  current_period_start: null,
  current_period_end: null,
  days_remaining: 3,
  last_payment_at: null,
  scheduled_plan_label: null,
  scheduled_plan_effective_at: null,
  pending_payment_id: null,
  payments_available: true,
};

const EXPIRED: PlatformSubscription = { ...TRIAL, status: "TRIAL_EXPIRED", access_allowed: false, days_remaining: 0 };

function payment(state: PlatformPayment["state"]): PlatformPayment {
  return {
    id: "p1",
    plan_code: "SEMIANNUAL",
    plan_label: "6 Months",
    duration_months: 6,
    amount_tzs: "81000.00",
    currency: "TZS",
    state,
    transaction_status: state === "success" ? "COMPLETED" : "STK_SENT",
    phone_masked: "2557*****678",
    provider_reference: state === "success" ? "MPX123ABC" : null,
    reference: "pls-abc",
    created_at: "2026-12-12T08:00:00Z",
    paid_at: state === "success" ? "2026-12-12T08:01:00Z" : null,
    period_start: state === "success" ? "2026-12-15T09:00:00Z" : null,
    period_end: state === "success" ? "2027-06-15T09:00:00Z" : null,
    created: true,
  };
}

function serve(sub: PlatformSubscription, history: PlatformPayment[] = [], pollResult?: PlatformPayment) {
  fetchMock.mockImplementation((path: string) => {
    if (path.endsWith("/plans")) return Promise.resolve({ success: true, data: PLANS });
    if (path.endsWith("/history")) return Promise.resolve({ success: true, data: history });
    if (path.includes("/payments/")) return Promise.resolve({ success: true, data: pollResult ?? payment("pending") });
    return Promise.resolve({ success: true, data: sub });
  });
}

describe("SubscriptionCenter", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the four server-priced plans with real savings and Best Value", async () => {
    serve(TRIAL);
    renderWithProviders(<SubscriptionCenter />);
    const annual = await screen.findByTestId("plan-ANNUAL");
    expect(within(annual).getByText("TZS 150,000")).toBeInTheDocument();
    expect(within(annual).getByText("Best Value")).toBeInTheDocument();
    expect(within(annual).getByText("Save TZS 30,000")).toBeInTheDocument();
    expect(within(annual).getByText("≈ TZS 12,500 / month")).toBeInTheDocument();
    const quarterly = screen.getByTestId("plan-QUARTERLY");
    expect(within(quarterly).getByText("TZS 42,000")).toBeInTheDocument();
    expect(within(quarterly).getByText("Save TZS 3,000")).toBeInTheDocument();
    const monthly = screen.getByTestId("plan-MONTHLY");
    expect(within(monthly).getByText("Flexible")).toBeInTheDocument();
    expect(within(monthly).queryByText(/Save/)).toBeNull();
    expect(screen.getByText("3 days remaining")).toBeInTheDocument();
  });

  it("sends only the plan code and phone, confirms the amount, and shows success", async () => {
    serve(TRIAL);
    mutateMock.mockResolvedValue({ success: true, data: payment("success") });
    const user = userEvent.setup();
    renderWithProviders(<SubscriptionCenter />);
    await user.click(within(await screen.findByTestId("plan-SEMIANNUAL")).getByRole("button", { name: "Choose" }));
    const dialog = screen.getByRole("dialog", { name: "Confirm payment" });
    expect(within(dialog).getByText("TZS 81,000")).toBeInTheDocument();
    const pay = within(dialog).getByRole("button", { name: "Pay TZS 81,000" });
    expect(pay).toBeDisabled();
    await user.type(within(dialog).getByRole("textbox"), "0712345678");
    expect(within(dialog).getByTestId("confirm-phone")).toHaveTextContent("+255 712 345 678");
    await user.click(pay);
    expect(mutateMock).toHaveBeenCalledWith("/api/v1/platform-subscription/payments", {
      accessToken: "tok",
      method: "POST",
      body: { plan_code: "SEMIANNUAL", phone: "0712345678" },
    });
    expect(await screen.findByText("Your Infinity Billing subscription is active until 15 Jun 2027.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Continue to Dashboard" })).toHaveAttribute("href", "/dashboard");
  });

  it("polls the backend while pending and shows a failed payment with an explicit retry", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    serve(TRIAL, [], payment("failed"));
    mutateMock.mockResolvedValue({ success: true, data: payment("pending") });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderWithProviders(<SubscriptionCenter />);
    await user.click(within(await screen.findByTestId("plan-SEMIANNUAL")).getByRole("button", { name: "Choose" }));
    await user.type(screen.getByRole("textbox"), "+255712345678");
    await user.click(screen.getByRole("button", { name: "Pay TZS 81,000" }));
    expect(await screen.findByText("Payment request sent")).toBeInTheDocument();
    expect(screen.getByText("Check your phone and approve the payment.")).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(4500);
    });
    await waitFor(() => expect(screen.getAllByText("Payment Failed").length).toBeGreaterThan(0));
    expect(fetchMock).toHaveBeenCalledWith("/api/v1/platform-subscription/payments/p1", { accessToken: "tok" });
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("explains a payment conflict from the server instead of sending a second request", async () => {
    serve(TRIAL);
    const { ApiClientError } = await import("@/lib/api-client");
    mutateMock.mockRejectedValue(new ApiClientError("A subscription payment is already waiting for approval on your phone.", 409));
    const user = userEvent.setup();
    renderWithProviders(<SubscriptionCenter />);
    await user.click(within(await screen.findByTestId("plan-MONTHLY")).getByRole("button", { name: "Choose" }));
    await user.type(screen.getByRole("textbox"), "0712345678");
    await user.click(screen.getByRole("button", { name: "Pay TZS 15,000" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already waiting for approval");
    expect(mutateMock).toHaveBeenCalledTimes(1);
  });

  it("renders the full-page gate when the trial has ended", async () => {
    serve(EXPIRED);
    renderWithProviders(<SubscriptionCenter mode="paywall" />);
    expect(await screen.findByRole("heading", { name: "Your free trial has ended" })).toBeInTheDocument();
    expect(screen.getByText("Choose a subscription to continue using Infinity Billing.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Choose a subscription" })).toBeInTheDocument();
  });

  it("shows payment history with provider reference and coverage", async () => {
    serve({ ...TRIAL, status: "ACTIVE", plan_code: "SEMIANNUAL", plan_label: "6 Months" }, [payment("success")]);
    renderWithProviders(<SubscriptionCenter />);
    expect(await screen.findByText("Payment History")).toBeInTheDocument();
    expect(screen.getByText("MPX123ABC")).toBeInTheDocument();
    expect(screen.getByText("Paid")).toBeInTheDocument();
  });

  it("renders in Kiswahili", async () => {
    serve(EXPIRED);
    renderWithProviders(<SubscriptionCenter mode="paywall" />, { locale: "sw" });
    expect(await screen.findByText("Jaribio lako la bure limeisha")).toBeInTheDocument();
    expect(screen.getByText("Thamani Bora")).toBeInTheDocument();
    expect(screen.getByText("Okoa TZS 30,000")).toBeInTheDocument();
    expect(screen.getByText("Miezi 12")).toBeInTheDocument();
  });

  it.each(["standard", "light", "dark"] as const)("renders under the %s theme", async (theme) => {
    serve(TRIAL);
    renderWithProviders(<SubscriptionCenter />, { theme });
    expect(await screen.findByTestId("plan-MONTHLY")).toBeInTheDocument();
  });
});

describe("PlatformTrialBanner", () => {
  it("shows days remaining and the trial end date with a CTA", () => {
    renderWithProviders(<PlatformTrialBanner subscription={TRIAL} />);
    expect(screen.getByRole("status")).toHaveTextContent("3 days remaining. Your free trial ends on 15 Dec 2026.");
    expect(screen.getByRole("link", { name: "Choose Subscription" })).toHaveAttribute("href", "/dashboard/account/subscription");
  });

  it("is hidden for legacy tenants and while billing is off", () => {
    const { container, rerender } = renderWithProviders(<PlatformTrialBanner subscription={{ ...TRIAL, exempt: true }} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<PlatformTrialBanner subscription={{ ...TRIAL, billing_enabled: false }} />);
    expect(container).toBeEmptyDOMElement();
  });
});
