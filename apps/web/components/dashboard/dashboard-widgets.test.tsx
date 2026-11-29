import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import { DashboardSummaryCards } from "./dashboard-summary-cards";
import { RecentTransactionsTable } from "./recent-transactions-table";

describe("dashboard widgets in Kiswahili", () => {
  beforeEach(() => fetchMock.mockReset());

  it("summary cards use Swahili labels and captions", async () => {
    fetchMock.mockResolvedValue({
      data: {
        online_users: 0,
        today_collections_tzs: "0.00",
        active_vouchers: 0,
        routers_online: 0,
        routers_total: 0,
        failed_transactions: 0,
        available_wallet_balance_tzs: "0.00",
      },
    });
    renderWithProviders(<DashboardSummaryCards />, { locale: "sw" });

    expect(await screen.findByText("Watumiaji Mtandaoni")).toBeInTheDocument();
    expect(screen.getByText("Makusanyo ya Leo")).toBeInTheDocument();
    expect(screen.getByText("Salio Linalopatikana kwenye Pochi")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/dashboard\.(cards|widgets)\./);
  });

  it("recent transactions show localized status labels, not raw codes", async () => {
    fetchMock.mockResolvedValue({
      data: [
        {
          id: "t1",
          reference: "col-abc",
          channel: null,
          amount: "1500.00",
          currency: "TZS",
          status: "COMPLETED",
          created_at: "2026-11-29T09:00:00Z",
        },
      ],
      meta: { page: 1, page_size: 5, total: 1, total_pages: 1 },
    });
    renderWithProviders(<RecentTransactionsTable />, { locale: "sw" });

    expect(await screen.findByText("Imekamilika")).toBeInTheDocument();
    expect(screen.queryByText("COMPLETED")).not.toBeInTheDocument();
    expect(screen.getByText("Kumbukumbu")).toBeInTheDocument();
  });
});
