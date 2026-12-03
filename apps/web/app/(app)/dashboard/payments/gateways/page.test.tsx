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

const BASE = {
  category: "regional_processor",
  requires_webhook: false,
  countries: ["TZ"],
  currencies: ["TZS"],
  website: null,
  documentation_url: null,
};

const INFINITYPAY: ProviderDef = {
  ...BASE,
  key: "INFINITYPAY",
  name: "InfinityPay",
  monogram: "IP",
  description: "api text",
  availability: "beta",
  capabilities: ["mobile_money", "status_check", "webhooks"],
  environments: ["sandbox", "production"],
  webhook_support: "signed",
  sort_order: 30,
  status_note: "api note",
  website: "https://infinitypay.me",
  credential_fields: [
    { key: "secret_key", label: "Secret key", secret: true, required: true, help_text: null, input_type: "password", max_length: 512 },
    {
      key: "webhook_signing_secret",
      label: "Webhook signing secret",
      secret: true,
      required: false,
      help_text: null,
      input_type: "password",
      max_length: 512,
    },
  ],
};
const CLICKPESA: ProviderDef = {
  ...BASE,
  key: "CLICKPESA",
  name: "ClickPesa",
  monogram: "CP",
  description: "api text",
  availability: "beta",
  capabilities: ["mobile_money", "status_check"],
  environments: ["production"],
  webhook_support: "unverifiable",
  sort_order: 60,
  status_note: "api note",
  documentation_url: "https://docs.clickpesa.com",
  credential_fields: [
    { key: "client_id", label: "Client ID", secret: false, required: true, help_text: null, input_type: "text", max_length: 200 },
    { key: "api_key", label: "API key", secret: true, required: true, help_text: null, input_type: "password", max_length: 512 },
  ],
};
const AZAMPAY: ProviderDef = {
  ...BASE,
  key: "AZAMPAY",
  name: "AzamPay",
  monogram: "AZ",
  description: "api text",
  availability: "coming_soon",
  capabilities: [],
  environments: ["sandbox", "production"],
  webhook_support: "none",
  sort_order: 20,
  status_note: "api note",
  credential_fields: [],
};
const CATALOG = [AZAMPAY, INFINITYPAY, CLICKPESA];

const WEBHOOK = "https://api.example.test/api/v1/webhooks/payment-gateways/infinitypay/gw_abc";

function gateway(overrides: Partial<TenantGateway> = {}): TenantGateway {
  return {
    id: "g1",
    provider: "INFINITYPAY",
    provider_name: "InfinityPay",
    display_name: "My InfinityPay",
    environment: "sandbox",
    status: "connected",
    is_enabled: true,
    is_default: false,
    can_collect: false,
    capabilities: ["mobile_money", "status_check", "webhooks"],
    credential_fields: INFINITYPAY.credential_fields,
    credential_hints: { secret_key: "••••7Y3K", webhook_signing_secret: "••••Q9Z1" },
    provider_availability: "beta",
    webhook_support: "signed",
    webhook_url: WEBHOOK,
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
    Promise.resolve(path.endsWith("/providers") ? { success: true, data: CATALOG } : { success: true, data }),
  );
}

describe("PaymentGatewaysPage", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("states the payment mode and offers both paths when nothing is connected", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);

    const mode = await screen.findByRole("region", { name: /payment mode/i });
    expect(within(mode).getByText("Infinity Billing Gateway")).toBeInTheDocument();
    expect(screen.getByText("No payment gateway connected")).toBeInTheDocument();
    expect(
      screen.getByText("Connect your own payment provider, or continue using Infinity Billing Gateway."),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Use Infinity Billing Gateway" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /connect a gateway/i })).toBeInTheDocument();
    const card = screen.getByRole("region", { name: /infinity billing gateway/i });
    expect(within(card).getByText(/withdrawals through Infinity Billing don't apply/i)).toBeInTheDocument();
  });

  it("names the tenant's own provider when it is the default", async () => {
    serve(
      overview({
        choice: { collection_gateway: "tenant_gateway", gateway_id: "g1", explicit: true },
        gateways: [gateway({ is_default: true, can_collect: true })],
        infinity_billing: { ...overview().infinity_billing, is_default: false },
      }),
    );
    renderWithProviders(<PaymentGatewaysPage />);
    expect(await screen.findByText("My own gateway — InfinityPay")).toBeInTheDocument();
  });

  it("lists only the API's providers, localized, with Connect only where connectable", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);

    const list = await screen.findByRole("list", { name: "Payment providers" });
    const items = within(list).getAllByRole("listitem", { name: /pay|pesa/i });
    expect(items.map((li) => li.getAttribute("aria-label"))).toEqual(["AzamPay", "InfinityPay", "ClickPesa"]);
    expect(within(list).getAllByRole("button", { name: /^connect$/i })).toHaveLength(2);
    const azampay = within(list).getByRole("listitem", { name: "AzamPay" });
    expect(within(azampay).getByText("Coming soon")).toBeInTheDocument();
    expect(within(azampay).queryByRole("button", { name: /^connect$/i })).not.toBeInTheDocument();
    // Localized copy, not the API's fallback text.
    expect(within(azampay).queryByText("api text")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/flutterwave|pesapal|paystack|dpo|pawapay|zenopay/i);
  });

  it("filters and searches the catalog", async () => {
    serve(overview({ gateways: [gateway()] }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    const names = () =>
      within(screen.getByRole("list", { name: "Payment providers" }))
        .getAllByRole("listitem", { name: /pay|pesa/i })
        .map((li) => li.getAttribute("aria-label"));

    await user.click(screen.getByRole("radio", { name: "Coming soon" }));
    expect(names()).toEqual(["AzamPay"]);
    await user.click(screen.getByRole("radio", { name: "Connected" }));
    expect(names()).toEqual(["InfinityPay"]);
    await user.click(screen.getByRole("radio", { name: "Available" }));
    expect(names()).toEqual(["InfinityPay", "ClickPesa"]);
    await user.click(screen.getByRole("radio", { name: "All" }));
    await user.type(screen.getByRole("searchbox", { name: /search providers/i }), "click");
    expect(names()).toEqual(["ClickPesa"]);
    expect(list).toBeTruthy();
  });

  it("walks through provider, environment, credentials, webhook, verify and default", async () => {
    serve(overview());
    const saved = gateway({ status: "unverified" });
    mutateMock.mockImplementation((path: string) => {
      if (path === "/api/v1/payment-gateways") return Promise.resolve({ success: true, data: saved });
      if (path.endsWith("/verify"))
        return Promise.resolve({
          success: true,
          data: { outcome: "connected", message: "InfinityPay accepted your secret key.", gateway: gateway() },
        });
      return Promise.reject(new Error("unexpected"));
    });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);

    const list = await screen.findByRole("list", { name: "Payment providers" });
    await user.click(within(within(list).getByRole("listitem", { name: "InfinityPay" })).getByRole("button", { name: /^connect$/i }));
    const dialog = screen.getByRole("dialog", { name: /connect infinitypay/i });

    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.click(within(dialog).getByRole("radio", { name: /sandbox/i }));
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));

    const secret = within(dialog).getByLabelText(/^secret key$/i);
    expect(secret).toHaveAttribute("type", "password");
    expect(secret).toHaveAttribute("autocomplete", "new-password");
    await user.type(secret, "sk_test_secret_value_7Y3K");
    await user.click(within(dialog).getByRole("button", { name: /save credentials/i }));

    await waitFor(() => expect(mutateMock).toHaveBeenCalledTimes(1));
    const [, options] = mutateMock.mock.calls[0] as [string, { body: Record<string, unknown> }];
    expect(options.body).toMatchObject({
      provider: "INFINITYPAY",
      environment: "sandbox",
      credentials: { secret_key: "sk_test_secret_value_7Y3K" },
    });

    expect(await within(dialog).findByText(WEBHOOK)).toBeInTheDocument();
    expect(within(dialog).getByText("Register this webhook URL in your provider dashboard.")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("sk_test_secret_value_7Y3K")).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.click(within(dialog).getByRole("button", { name: /verify connection/i }));
    expect(await within(dialog).findByText("InfinityPay accepted your secret key.")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    // Beta: can't collect yet, so no Set as default.
    expect(within(dialog).queryByRole("button", { name: /set as default/i })).not.toBeInTheDocument();
    expect(within(dialog).getByText(/can't take payments in Infinity Billing yet/i)).toBeInTheDocument();
  });

  it("offers Set as default once the verified gateway can collect, covering hotspot purchases", async () => {
    serve(overview());
    const collecting = gateway({ can_collect: true });
    mutateMock.mockImplementation((path: string) => {
      if (path === "/api/v1/payment-gateways") return Promise.resolve({ success: true, data: gateway({ status: "unverified" }) });
      if (path.endsWith("/verify"))
        return Promise.resolve({ success: true, data: { outcome: "connected", message: "ok", gateway: collecting } });
      if (path.endsWith("/default")) return Promise.resolve({ success: true, data: {} });
      return Promise.reject(new Error("unexpected " + path));
    });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);

    const list = await screen.findByRole("list", { name: "Payment providers" });
    await user.click(within(within(list).getByRole("listitem", { name: "InfinityPay" })).getByRole("button", { name: /^connect$/i }));
    const dialog = screen.getByRole("dialog", { name: /connect infinitypay/i });
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));
    await user.type(within(dialog).getByLabelText(/^secret key$/i), "sk_test_secret_value_7Y3K");
    await user.click(within(dialog).getByRole("button", { name: /save credentials/i }));
    await user.click(await within(dialog).findByRole("button", { name: "Continue" }));
    await user.click(within(dialog).getByRole("button", { name: /verify connection/i }));
    await within(dialog).findByText("ok");
    await user.click(within(dialog).getByRole("button", { name: "Continue" }));

    expect(within(dialog).getByText(/hotspot purchases/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: /set as default/i }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(
        "/api/v1/payment-gateways/default",
        expect.objectContaining({
          method: "PUT",
          body: { collection_gateway: "tenant_gateway", gateway_id: "g1" },
        }),
      ),
    );
    expect(await within(dialog).findByText(/is now your default gateway/)).toBeInTheDocument();
  });

  it("shows the webhook panel, masked hints and Disconnect on a connected integration", async () => {
    serve(overview({ gateways: [gateway()] }));
    renderWithProviders(<PaymentGatewaysPage />);

    const card = await screen.findByRole("article", { name: "My InfinityPay" });
    expect(within(card).getByText("••••7Y3K")).toBeInTheDocument();
    expect(within(card).getByText(WEBHOOK)).toBeInTheDocument();
    expect(within(card).getByText("Register this webhook URL in your provider dashboard.")).toBeInTheDocument();
    expect(within(card).getByText("Nothing received yet")).toBeInTheDocument();
    expect(within(card).getByText("Beta")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: /disconnect/i })).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: /set default/i })).not.toBeInTheDocument();
  });

  it("explains why an unverifiable provider has no webhook URL", async () => {
    serve(
      overview({
        gateways: [
          gateway({
            provider: "CLICKPESA",
            provider_name: "ClickPesa",
            display_name: "My ClickPesa",
            webhook_url: null,
            webhook_support: "unverifiable",
          }),
        ],
      }),
    );
    renderWithProviders(<PaymentGatewaysPage />);
    const card = await screen.findByRole("article", { name: "My ClickPesa" });
    expect(within(card).getByText(/can't be authenticated/i)).toBeInTheDocument();
  });

  it("is read-only for staff who cannot manage gateways", async () => {
    serve(overview({ can_manage: false, gateways: [gateway()] }));
    renderWithProviders(<PaymentGatewaysPage />);

    const card = await screen.findByRole("article", { name: "My InfinityPay" });
    expect(within(card).queryByRole("button", { name: /test connection/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^connect$/i })).not.toBeInTheDocument();
  });

  it("reports the verification result from Test connection", async () => {
    serve(overview({ gateways: [gateway({ status: "unverified" })] }));
    mutateMock.mockResolvedValue({
      success: true,
      data: { outcome: "invalid_credentials", message: "InfinityPay rejected this secret key.", gateway: gateway() },
    });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);

    await user.click(await screen.findByRole("button", { name: /test connection/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("My InfinityPay: InfinityPay rejected this secret key.");
  });

  it("renders the marketplace in Kiswahili", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />, { locale: "sw" });
    expect(await screen.findByText("Hakuna Payment Gateway iliyounganishwa")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Wanakuja hivi karibuni" })).toBeInTheDocument();
    expect(screen.getAllByText("Inakuja hivi karibuni").length).toBeGreaterThan(0);
    expect(screen.getByText(/Production pekee/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/gateways\.(catalog|wizard|card|mode)\./);
  });
});
