import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import { DashboardSummaryCards, dayOverDayPercent } from "./dashboard-summary-cards";
import { NeedsAttentionPanel } from "./needs-attention-panel";

const SUMMARY = {
  online_users: 3,
  today_collections_tzs: "125000.00",
  active_vouchers: 4,
  routers_online: 0,
  routers_total: 0,
  failed_transactions: 0,
  available_wallet_balance_tzs: "90000.00",
  today_payment_count: 12,
  yesterday_collections_tzs: "0.00",
  active_subscriptions: 7,
  pending_withdrawals: 1,
  pending_withdrawals_tzs: "50000.00",
  network_monitoring_configured: false,
};

describe("dayOverDayPercent", () => {
  it("never derives a percentage without a non-zero baseline", () => {
    expect(dayOverDayPercent("100", "0")).toBeNull();
    expect(dayOverDayPercent("100", undefined)).toBeNull();
    expect(dayOverDayPercent("100", "abc")).toBeNull();
  });
  it("rounds a real day-over-day change", () => {
    expect(dayOverDayPercent("114", "100")).toBe(14);
    expect(dayOverDayPercent("50", "100")).toBe(-50);
  });
});

describe("Operations Overview KPIs", () => {
  beforeEach(() => fetchMock.mockReset());

  it("renders all eight real KPIs and no comparison when yesterday is zero", async () => {
    fetchMock.mockResolvedValue({ data: SUMMARY });
    renderWithProviders(<DashboardSummaryCards />);

    expect(await screen.findByText("Today's Collections")).toBeInTheDocument();
    for (const label of [
      "Online Users",
      "Active Subscriptions",
      "Routers Online",
      "Available Wallet Balance",
      "Failed Transactions",
      "Active Vouchers",
      "Pending Withdrawals",
    ]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByText("12 successful payments")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/vs yesterday/);
    expect(screen.getByText("No routers added yet")).toBeInTheDocument();
  });

  it("shows a comparison only when yesterday had collections", async () => {
    fetchMock.mockResolvedValue({ data: { ...SUMMARY, yesterday_collections_tzs: "100000.00" } });
    renderWithProviders(<DashboardSummaryCards />);
    expect(await screen.findByText("+25% vs yesterday")).toBeInTheDocument();
  });
});

describe("Needs Attention", () => {
  beforeEach(() => fetchMock.mockReset());

  it("says everything looks good when the API reports nothing", async () => {
    fetchMock.mockResolvedValue({ data: [] });
    renderWithProviders(<NeedsAttentionPanel />);
    expect(await screen.findByText("Everything looks good.")).toBeInTheDocument();
  });

  it("says it in Kiswahili too", async () => {
    fetchMock.mockResolvedValue({ data: [] });
    renderWithProviders(<NeedsAttentionPanel />, { locale: "sw" });
    expect(await screen.findByText("Kila kitu kiko sawa.")).toBeInTheDocument();
  });

  it("lists real conditions with links and a text severity, skipping unknown codes", async () => {
    fetchMock.mockResolvedValue({
      data: [
        { code: "routers_offline", severity: "warning", count: 2, href: "/dashboard/network/routers" },
        { code: "collections_requires_review", severity: "critical", count: 1, href: "/dashboard/finance/collections" },
        { code: "something_new", severity: "info", count: 9, href: "/x" },
      ],
    });
    renderWithProviders(<NeedsAttentionPanel />);

    const routers = await screen.findByText("2 routers are offline");
    expect(routers.closest("a")).toHaveAttribute("href", "/dashboard/network/routers");
    expect(screen.getByText("1 payment needs review")).toBeInTheDocument();
    expect(screen.getByText("Action required")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/something_new|dashboard\.attention/);
  });
});
