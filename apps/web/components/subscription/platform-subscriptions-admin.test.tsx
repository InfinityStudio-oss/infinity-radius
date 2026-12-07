import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
const mutateMock = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import { PlatformSubscriptionsAdmin, type AdminOverview, type AdminTenantRow } from "./platform-subscriptions-admin";

const OVERVIEW: AdminOverview = {
  revenue_today_tzs: "81000.00",
  revenue_month_tzs: "246000.00",
  active_paid_tenants: 4,
  trial_tenants: 2,
  expired_tenants: 1,
  suspended_tenants: 0,
  exempt_tenants: 6,
  renewals_this_month: 1,
  enforcement_enabled: false,
  pilot_tenants: 1,
};

const ROWS: AdminTenantRow[] = [
  { tenant_id: "t1", tenant_name: "Pwani Fiber", status: "TRIAL", exempt: false, exempt_reason: null, billing_enabled: true, trial_ends_at: "2026-12-15T09:00:00Z", plan_code: null, current_period_end: null, last_payment_at: null, last_payment_amount_tzs: null },
  { tenant_id: "t2", tenant_name: "Mwanga WiFi", status: "ACTIVE", exempt: true, exempt_reason: "existing_tenant_backfill", billing_enabled: false, trial_ends_at: null, plan_code: null, current_period_end: null, last_payment_at: null, last_payment_amount_tzs: null },
];

function serve() {
  fetchMock.mockImplementation((path: string) => {
    if (path.endsWith("/overview")) return Promise.resolve({ success: true, data: OVERVIEW });
    if (path.endsWith("/plans")) return Promise.resolve({ success: true, data: [] });
    return Promise.resolve({ success: true, data: ROWS });
  });
}

describe("PlatformSubscriptionsAdmin", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("shows real revenue, the enforcement state and tenant statuses", async () => {
    serve();
    renderWithProviders(<PlatformSubscriptionsAdmin />);
    expect(await screen.findByText("TZS 246,000")).toBeInTheDocument();
    expect(screen.getByText(/Subscription enforcement is OFF, except for 1 pilot tenant/)).toBeInTheDocument();
    expect(await screen.findByText("Pwani Fiber")).toBeInTheDocument();
    const legacyRow = screen.getByText("Mwanga WiFi").closest("tr")!;
    expect(within(legacyRow).getByText("Full Access")).toBeInTheDocument();
  });

  it("requires a reason before starting a legacy tenant's trial and records it", async () => {
    serve();
    mutateMock.mockResolvedValue({ success: true, data: ROWS[1] });
    const user = userEvent.setup();
    renderWithProviders(<PlatformSubscriptionsAdmin />);
    const row = (await screen.findByText("Mwanga WiFi")).closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "Start trial" }));
    const dialog = screen.getByRole("dialog");
    const submit = within(dialog).getByRole("button", { name: "Start trial" });
    expect(submit).toBeDisabled();
    await user.type(within(dialog).getByRole("textbox"), "Moving onto billing");
    await user.click(submit);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/super-admin/platform-subscriptions/tenants/t2/start-trial", {
        accessToken: "tok",
        method: "POST",
        body: { reason: "Moving onto billing" },
      }),
    );
  });
});
