import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import WithdrawalsPage from "./page";

function serve(withdrawals: "available" | "not_enabled" | "paused") {
  fetchMock.mockImplementation((path: string) => {
    if (path === "/api/v1/payment-gateways") {
      return Promise.resolve({
        data: {
          credential_storage_available: true,
          can_manage: true,
          choice: { collection_gateway: "infinity_billing", gateway_id: null, explicit: false },
          infinity_billing: {
            collections_enabled: true,
            settlement_mode: withdrawals === "not_enabled" ? "direct_merchant_settlement" : "platform_managed_wallet",
            withdrawals,
            is_default: true,
          },
          gateways: [],
        },
      });
    }
    if (path === "/api/v1/payouts/destinations") {
      return Promise.resolve({
        data: [{ id: "d1", label: "CRDB Main", channel: "bank", destination_code: "CRDB", account_number: "0150", account_name: "ABC", is_default: true }],
      });
    }
    return Promise.resolve({
      data: [
        {
          id: "w1",
          destination_id: "d1",
          amount: "50000.00",
          currency: "TZS",
          status: "PENDING_APPROVAL",
          provider_reference: null,
          provider_charge: null,
          failure_reason: null,
          approval_required: true,
          created_at: "2026-11-29T09:00:00Z",
          completed_at: null,
        },
      ],
    });
  });
}

describe("WithdrawalsPage", () => {
  beforeEach(() => fetchMock.mockReset());

  it("explains direct settlement and does not offer a withdrawal the server would refuse", async () => {
    serve("not_enabled");
    renderWithProviders(<WithdrawalsPage />);

    expect(await screen.findByText(/managed directly through your payment provider/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /request withdrawal/i })).toBeDisabled();
  });

  it("offers withdrawals when available and shows history with destination and status", async () => {
    serve("available");
    renderWithProviders(<WithdrawalsPage />);

    expect(await screen.findByText("Awaiting approval")).toBeInTheDocument();
    expect(await screen.findByText("CRDB Main")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /request withdrawal/i })).toBeEnabled();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("pauses requests while platform payouts are switched off", async () => {
    serve("paused");
    renderWithProviders(<WithdrawalsPage />);

    expect(await screen.findByText(/temporarily paused/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /request withdrawal/i })).toBeDisabled();
  });

  it("renders in Kiswahili with localized statuses and no raw translation keys", async () => {
    serve("not_enabled");
    renderWithProviders(<WithdrawalsPage />, { locale: "sw" });

    expect(await screen.findByRole("heading", { name: "Utoaji wa Fedha" })).toBeInTheDocument();
    expect(await screen.findByText(/moja kwa moja na mtoa huduma wako wa malipo/)).toBeInTheDocument();
    expect(await screen.findByText("Inasubiri idhini")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/payments\.(withdrawals|columns)\./);
  });
});
