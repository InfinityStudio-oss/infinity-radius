import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";
import type { PaymentGatewaysOverview, ProviderDef, TenantGateway } from "@/lib/payment-gateways";

const fetchMock = vi.fn();
const mutateMock = vi.fn();

vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import PaymentGatewaysPage from "./page";

const FAKEPAY: ProviderDef = {
  key: "fakepay",
  name: "FakePay",
  category: "mobile_money",
  description: "Test provider",
  availability: "available",
  capabilities: ["collections", "webhooks"],
  environments: ["sandbox", "production"],
  requires_webhook: true,
  credential_fields: [
    { key: "merchant_id", label: "Merchant ID", secret: false, required: true, help_text: null, input_type: "text", max_length: 512 },
    { key: "api_key", label: "API Key", secret: true, required: true, help_text: null, input_type: "password", max_length: 512 },
  ],
};
const CARD: ProviderDef = {
  ...FAKEPAY,
  key: "card_gateway",
  name: "Card Gateway",
  availability: "coming_soon",
  capabilities: [],
  credential_fields: [],
};

function gateway(overrides: Partial<TenantGateway> = {}): TenantGateway {
  return {
    id: "g1",
    provider: "fakepay",
    provider_name: "FakePay",
    display_name: "My FakePay",
    environment: "production",
    status: "connected",
    is_enabled: true,
    is_default: false,
    can_collect: true,
    capabilities: ["collections", "webhooks"],
    credential_fields: FAKEPAY.credential_fields,
    credential_hints: { merchant_id: "MERCH-001", api_key: "••••7Y3K" },
    webhook_url: "https://api.example.test/api/v1/webhooks/gateways/gw_abc",
    last_verified_at: "2026-11-29T10:00:00Z",
    last_webhook_at: null,
    credentials_rotated_at: null,
    created_at: "2026-11-29T09:00:00Z",
    ...overrides,
  };
}

function overview(overrides: Partial<PaymentGatewaysOverview> = {}): PaymentGatewaysOverview {
  return {
    credential_storage_available: true,
    can_manage: true,
    choice: { collection_gateway: "infinity_billing", gateway_id: null, explicit: false },
    infinity_billing: {
      collections_enabled: true,
      settlement_mode: "direct_merchant_settlement",
      withdrawals: "not_enabled",
      is_default: true,
    },
    gateways: [],
    ...overrides,
  };
}

function serve(data: PaymentGatewaysOverview) {
  fetchMock.mockImplementation((path: string) =>
    Promise.resolve(
      path.endsWith("/providers") ? { success: true, data: [FAKEPAY, CARD] } : { success: true, data },
    ),
  );
}

describe("PaymentGatewaysPage", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("shows the Infinity Billing Gateway as default with an honest settlement disclosure", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);

    const card = await screen.findByRole("region", { name: /infinity billing gateway/i });
    expect(within(card).getByText("Default")).toBeInTheDocument();
    expect(within(card).getByText("Settled directly")).toBeInTheDocument();
    expect(within(card).getByText(/withdrawals through Infinity Billing don't apply/i)).toBeInTheDocument();
    expect(screen.getByText("No payment gateway connected")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /how would you like to collect payments/i })).toBeInTheDocument();
  });

  it("shows only masked hints and the callback URL for a connected gateway", async () => {
    serve(overview({ gateways: [gateway()] }));
    renderWithProviders(<PaymentGatewaysPage />);

    const card = await screen.findByRole("article", { name: "My FakePay" });
    expect(within(card).getByText("••••7Y3K")).toBeInTheDocument();
    expect(within(card).getByText("MERCH-001")).toBeInTheDocument();
    expect(within(card).getByText(/webhooks\/gateways\/gw_abc/)).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: /set default/i })).toBeInTheDocument();
  });

  it("does not offer Set default for a gateway that cannot collect", async () => {
    serve(overview({ gateways: [gateway({ status: "unverified", can_collect: false })] }));
    renderWithProviders(<PaymentGatewaysPage />);

    const card = await screen.findByRole("article", { name: "My FakePay" });
    expect(within(card).queryByRole("button", { name: /set default/i })).not.toBeInTheDocument();
    expect(within(card).getByText("Not verified")).toBeInTheDocument();
  });

  it("lists coming-soon providers without a Connect action", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);

    await screen.findByText("Card Gateway");
    const connectButtons = screen.getAllByRole("button", { name: /^connect$/i });
    expect(connectButtons).toHaveLength(1);
    expect(screen.getByText("Coming soon")).toBeInTheDocument();
  });

  it("renders the provider's own fields with secrets masked and submits them once", async () => {
    serve(overview());
    mutateMock.mockResolvedValue({ success: true, data: gateway({ status: "unverified" }) });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);

    await user.click(await screen.findByRole("button", { name: /^connect$/i }));
    const dialog = screen.getByRole("dialog", { name: /connect fakepay/i });
    const apiKey = within(dialog).getByLabelText(/^api key$/i);
    expect(apiKey).toHaveAttribute("type", "password");
    expect(apiKey).toHaveAttribute("autocomplete", "new-password");
    expect(within(dialog).getByLabelText(/merchant id/i)).toHaveAttribute("type", "text");

    await user.type(within(dialog).getByLabelText(/merchant id/i), "MERCH-001");
    await user.type(apiKey, "fake_live_secret_value_7Y3K");
    await user.click(within(dialog).getByRole("button", { name: /save & connect/i }));

    await waitFor(() => expect(mutateMock).toHaveBeenCalledTimes(1));
    const [path, options] = mutateMock.mock.calls[0] as [string, { body: Record<string, unknown> }];
    expect(path).toBe("/api/v1/payment-gateways");
    expect(options.body).toMatchObject({
      provider: "fakepay",
      environment: "production",
      credentials: { merchant_id: "MERCH-001", api_key: "fake_live_secret_value_7Y3K" },
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.queryByDisplayValue("fake_live_secret_value_7Y3K")).not.toBeInTheDocument();
  });

  it("is read-only for staff who cannot manage gateways", async () => {
    serve(overview({ can_manage: false, gateways: [gateway()] }));
    renderWithProviders(<PaymentGatewaysPage />);

    const card = await screen.findByRole("article", { name: "My FakePay" });
    expect(within(card).queryByRole("button", { name: /test connection/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^connect$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /how would you like/i })).not.toBeInTheDocument();
  });

  it("reports the verification result from Test connection", async () => {
    serve(overview({ gateways: [gateway({ status: "unverified", can_collect: false })] }));
    mutateMock.mockResolvedValue({
      success: true,
      data: { outcome: "invalid_credentials", message: "Invalid API key", gateway: gateway() },
    });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);

    await user.click(await screen.findByRole("button", { name: /test connection/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("My FakePay: Invalid API key");
  });
});
