import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const queryMock = vi.fn();
vi.mock("@/lib/hooks/use-api-query", () => ({ useApiQuery: (path: string) => queryMock(path) }));
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: false }) }));

import TenantsQueuePage from "@/app/(app)/super-admin/tenants/page";
import AddRouterWizardPage from "@/app/(app)/dashboard/network/routers/add/page";
import { TenantGatewayCard } from "@/components/dashboard/payment-gateways/gateway-cards";
import { PendingPayoutsPanel } from "./pending-payouts-panel";

const RAW_KEY = /\b(admin|lists|gateways|status)\.[a-zA-Z]+\.[a-zA-Z]/;

describe("remaining pages in Kiswahili", () => {
  it("tenants queue localizes headers, filters and stored statuses", () => {
    queryMock.mockReturnValue({
      state: "success",
      data: {
        success: true,
        data: [
          {
            id: "t1",
            business_name: "Kariakoo Net",
            owner_name: "Owner",
            owner_email: null,
            owner_missing: false,
            business_type: null,
            region: null,
            email_verified: true,
            submitted_at: null,
            status: "PENDING_VERIFICATION",
          },
        ],
      },
      error: null,
      refetch: vi.fn(),
    });
    renderWithProviders(<TenantsQueuePage />, { locale: "sw" });

    expect(screen.getByRole("heading", { name: "Wateja wa Jukwaa" })).toBeInTheDocument();
    expect(screen.getByText("Inasubiri uthibitisho")).toBeInTheDocument();
    expect(screen.getByText("Kagua")).toBeInTheDocument();
    expect(screen.queryByText("PENDING VERIFICATION")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(RAW_KEY);
  });

  it("pending payouts panel shows a localized withdrawal status", () => {
    queryMock.mockReturnValue({
      state: "success",
      data: {
        success: true,
        data: [
          {
            withdrawal_id: "w1",
            tenant_name: "Kariakoo Net",
            amount_tzs: "5000.00",
            status: "PENDING_APPROVAL",
            requested_at: "2026-11-29T09:00:00Z",
          },
        ],
      },
      error: null,
      refetch: vi.fn(),
    });
    renderWithProviders(<PendingPayoutsPanel />, { locale: "sw" });

    expect(screen.getByText("Kiasi")).toBeInTheDocument();
    expect(screen.queryByText("PENDING APPROVAL")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(RAW_KEY);
  });

  it("add-router wizard first step is in Swahili", () => {
    renderWithProviders(<AddRouterWizardPage />, { locale: "sw" });

    expect(screen.getByRole("heading", { name: "Ongeza Ruta" })).toBeInTheDocument();
    expect(screen.getByText("1. Utambulisho wa ruta")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Endelea/ })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(RAW_KEY);
  });

  it("tenant gateway card actions and rows are in Swahili", () => {
    renderWithProviders(
      <TenantGatewayCard
        gateway={{
          id: "g1",
          provider: "selcom",
          provider_name: "Selcom",
          display_name: "My Selcom",
          environment: "sandbox",
          status: "connected",
          is_enabled: true,
          is_default: false,
          can_collect: true,
          capabilities: ["collections", "mobile_money"],
          credential_fields: [],
          credential_hints: {},
          webhook_url: null,
          last_verified_at: null,
          last_webhook_at: null,
          credentials_rotated_at: null,
          created_at: "2026-11-29T09:00:00Z",
        }}
        canManage
        busyAction={null}
        actions={{
          onTest: vi.fn(),
          onSetDefault: vi.fn(),
          onRotate: vi.fn(),
          onToggleEnabled: vi.fn(),
          onRemove: vi.fn(),
        }}
      />,
      { locale: "sw" },
    );

    expect(screen.getByRole("button", { name: /Jaribu muunganisho/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Badilisha vitambulisho/ })).toBeInTheDocument();
    expect(screen.getByText("Pesa za simu")).toBeInTheDocument();
    expect(screen.getByText(/Majaribio \(Sandbox\)/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(RAW_KEY);
  });
});
