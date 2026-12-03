import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiFetch: (...args: unknown[]) => fetchMock(...args) };
});

import PaymentInfrastructurePage from "./page";

describe("Super Admin Payment Infrastructure", () => {
  it("shows tenant payment setup and gateway state without credentials", async () => {
    fetchMock.mockResolvedValue({
      success: true,
      data: {
        tenants: 1,
        tenants_on_own_gateway: 0,
        gateways_connected: 1,
        gateways_needing_attention: 0,
        open_withdrawals: 2,
        rows: [
          {
            tenant_id: "t1",
            tenant_name: "ABC ISP",
            tenant_status: "ACTIVE",
            settlement_mode: "direct_merchant_settlement",
            collection_gateway: "infinity_billing",
            collection_gateway_explicit: false,
            gateways: [
              {
                id: "g1",
                provider_name: "ExamplePay",
                display_name: "ABC ExamplePay",
                environment: "production",
                status: "connected",
                is_enabled: true,
                is_default: false,
                credential_state: "configured",
                last_verified_at: "2026-11-29T10:00:00Z",
                last_webhook_at: null,
              },
            ],
            completed_payments_30d: 3,
            completed_volume_30d_tzs: "4500.00",
            failed_payments_30d: 1,
            open_withdrawals: 2,
          },
        ],
      },
    });

    renderWithProviders(<PaymentInfrastructurePage />);

    expect(await screen.findByText("ABC ISP")).toBeInTheDocument();
    expect(screen.getByText("Infinity Billing Gateway")).toBeInTheDocument();
    expect(screen.getByText("(not chosen)")).toBeInTheDocument();
    expect(screen.getByText("Direct settlement")).toBeInTheDocument();
    expect(screen.getByText("ABC ExamplePay")).toBeInTheDocument();
    expect(screen.getByText(/Credentials configured/)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("••••");
  });

  it("monitors the managed gateway plus exactly the six catalog providers", async () => {
    const providers = [
      ["SELCOM_BYO", "Selcom", "beta"],
      ["AZAMPAY", "AzamPay", "coming_soon"],
      ["INFINITYPAY", "InfinityPay", "beta"],
      ["DALIPAY", "DaliPay", "coming_soon"],
      ["SONICPESA", "SonicPesa", "coming_soon"],
      ["CLICKPESA", "ClickPesa", "beta"],
    ].map(([key, name, availability]) => ({
      key,
      name,
      availability,
      integrations: key === "INFINITYPAY" ? 2 : 0,
      verified: key === "INFINITYPAY" ? 1 : 0,
      needing_attention: key === "INFINITYPAY" ? 1 : 0,
      last_webhook_at: null,
    }));
    fetchMock.mockResolvedValue({
      success: true,
      data: {
        tenants: 0,
        tenants_on_own_gateway: 0,
        gateways_connected: 1,
        gateways_needing_attention: 1,
        open_withdrawals: 0,
        rows: [],
        providers,
      },
    });
    renderWithProviders(<PaymentInfrastructurePage />);

    const monitor = await screen.findByRole("region", { name: "Payment providers" });
    const rows = within(monitor).getAllByRole("row").slice(1);
    expect(rows.map((r) => r.querySelector("td")?.textContent)).toEqual([
      "Infinity Billing Gateway (managed)",
      "Selcom",
      "AzamPay",
      "InfinityPay",
      "DaliPay",
      "SonicPesa",
      "ClickPesa",
    ]);
    expect(monitor.textContent).not.toMatch(/flutterwave|pesapal|paystack|pawapay|zenopay|mtn|airtel/i);
  });
});
