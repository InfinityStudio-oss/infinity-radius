import { fireEvent, screen, waitFor, within } from "@testing-library/react";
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
  availability: "beta",
  capabilities: ["mobile_money"],
  environments: ["sandbox"],
  webhook_support: "none",
  sort_order: 20,
  status_note: "api note",
  credential_fields: [
    { key: "client_secret", label: "Client secret", secret: true, required: true, help_text: null, input_type: "password", max_length: 4096 },
  ],
};
const SELCOM: ProviderDef = {
  ...BASE,
  key: "SELCOM_BYO",
  name: "Selcom",
  monogram: "SC",
  description: "api text",
  availability: "beta",
  capabilities: ["collections", "mobile_money", "status_check", "card", "bank"],
  environments: ["production"],
  webhook_support: "unverifiable",
  sort_order: 10,
  status_note: "api note",
  website: "https://www.selcom.net",
  credential_fields: [
    { key: "api_key", label: "API key", secret: true, required: true, help_text: null, input_type: "password", max_length: 512 },
  ],
};
const beta = (key: string, name: string, monogram: string, sort_order: number, extra: Partial<ProviderDef> = {}): ProviderDef => ({
  ...AZAMPAY,
  environments: ["production"],
  key,
  name,
  monogram,
  sort_order,
  ...extra,
});
const DALIPAY = beta("DALIPAY", "DaliPay", "DP", 40, { environments: ["sandbox", "production"] });
const SONICPESA = beta("SONICPESA", "SonicPesa", "SP", 50);
const SNIPPE = beta("SNIPPE", "Snippe", "SN", 70, {
  capabilities: ["balance", "mobile_money", "status_check", "webhooks"],
  webhook_support: "signed",
});
const CATALOG = [SELCOM, AZAMPAY, INFINITYPAY, DALIPAY, SONICPESA, CLICKPESA, SNIPPE];
const SEVEN = ["Selcom", "AzamPay", "InfinityPay", "DaliPay", "SonicPesa", "ClickPesa", "Snippe"];
// The real catalog has no Coming soon entry today; the UI must still handle
// one generically, so these tests mark one provider coming soon locally.
const WITH_COMING_SOON = CATALOG.map((p) =>
  p.key === "SONICPESA" ? { ...p, availability: "coming_soon" as const, capabilities: [], credential_fields: [] } : p,
);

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

function serve(data: PaymentGatewaysOverview, catalog: ProviderDef[] = CATALOG) {
  fetchMock.mockImplementation((path: string) =>
    Promise.resolve(path.endsWith("/providers") ? { success: true, data: catalog } : { success: true, data }),
  );
}

describe("PaymentGatewaysPage", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
    // jsdom has no layout, so no scrollIntoView.
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("Connect a gateway scrolls to the marketplace, highlights connectable cards and focuses the first", async () => {
    serve(overview(), WITH_COMING_SOON);
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });

    await user.click(screen.getByRole("button", { name: /connect a gateway/i }));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    const selcom = within(list).getByRole("button", { name: "Connect Selcom payment gateway" });
    expect(selcom).toHaveFocus();
    expect(selcom.className).toContain("ring-2");
    // Coming soon is never highlighted.
    expect(within(list).getByRole("group", { name: /SonicPesa/ }).className).not.toContain("ring-2");
    await user.keyboard("{Enter}");
    expect(screen.getByRole("dialog", { name: "Connect Selcom" })).toBeInTheDocument();
  });

  it("explains, instead of doing nothing, when connecting is switched off on the platform", async () => {
    serve(overview({ credential_storage_available: false }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    const banner = screen.getByText("Connecting your own gateway is switched off").closest("[role=status]") as HTMLElement;
    expect(banner).toHaveTextContent(/Infinity Billing Gateway keeps taking payments/);
    expect(banner.className).not.toContain("ring-2");

    await user.click(screen.getByRole("button", { name: /connect a gateway/i }));
    expect(banner.className).toContain("ring-2");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    const card = within(list).getByRole("button", { name: /ClickPesa payment gateway, not available/ });
    expect(card).toHaveAttribute("aria-disabled", "true");
    await user.click(card);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(banner.className).toContain("ring-2");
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

  it("shows exactly the seven catalog providers as compact cards without copy, buttons or links", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);

    const list = await screen.findByRole("list", { name: "Payment providers" });
    const items = within(list).getAllByRole("listitem");
    expect(items.map((li) => li.getAttribute("aria-label"))).toEqual(SEVEN);
    // No description paragraphs, notes, Connect/Docs/Website controls on the cards.
    expect(within(list).queryByText(/merchant account/i)).not.toBeInTheDocument();
    expect(within(list).queryByText("api text")).not.toBeInTheDocument();
    expect(within(list).queryByText("api note")).not.toBeInTheDocument();
    expect(within(list).queryAllByRole("link")).toHaveLength(0);
    expect(within(list).queryByRole("button", { name: /^connect$/i })).not.toBeInTheDocument();
    expect(within(list).queryByText(/^(docs|documentation|website)$/i)).not.toBeInTheDocument();
    // Meta line and badge.
    const clickpesa = within(list).getByRole("listitem", { name: "ClickPesa" });
    expect(within(clickpesa).getByText("TZ · TZS · Production")).toBeInTheDocument();
    expect(within(clickpesa).getByText("Beta")).toBeInTheDocument();
    for (const name of SEVEN) {
      expect(within(within(list).getByRole("listitem", { name })).getByText("Beta")).toBeInTheDocument();
    }
    expect(within(list).queryByText("Coming soon")).not.toBeInTheDocument();
    // AzamPay and Snippe have no mark: initials fallback.
    expect(within(within(list).getByRole("listitem", { name: "Snippe" })).getByTestId("provider-logo-fallback")).toHaveTextContent("SN");
    expect(within(list).getByRole("button", { name: "Connect Snippe payment gateway" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/flutterwave|pesapal|paystack|dpo|pawapay|zenopay/i);
  });

  it("caps capability chips at three and summarises the rest", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);
    const selcom = within(await screen.findByRole("list", { name: "Payment providers" })).getByRole("listitem", {
      name: "Selcom",
    });
    expect(within(selcom).getByText("Collections")).toBeInTheDocument();
    expect(within(selcom).getByText("Mobile money")).toBeInTheDocument();
    expect(within(selcom).getByText("Payment status")).toBeInTheDocument();
    expect(within(selcom).queryByText("Cards")).not.toBeInTheDocument();
    expect(within(selcom).getByText("+2")).toBeInTheDocument();
  });

  it("renders official logos from local assets and falls back to initials", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    const logo = (name: string) => within(list).getByRole("listitem", { name }).querySelector("img");
    expect(logo("Selcom")).toHaveAttribute("src", "/providers/selcom.png");
    expect(logo("InfinityPay")).toHaveAttribute("src", "/providers/infinitypay.png");
    expect(logo("ClickPesa")).toHaveAttribute("src", "/providers/clickpesa.png");
    expect(logo("DaliPay")).toHaveAttribute("src", "/providers/dalipay.png");
    expect(logo("SonicPesa")).toHaveAttribute("src", "/providers/sonicpesa.png");
    for (const name of SEVEN) expect(logo(name)?.getAttribute("src") ?? "").not.toMatch(/^https?:/);
    // AzamPay has no safe official asset: initials badge.
    const azampay = within(list).getByRole("listitem", { name: "AzamPay" });
    expect(logo("AzamPay")).toBeNull();
    expect(logo("Snippe")).toBeNull();
    expect(within(azampay).getByTestId("provider-logo-fallback")).toHaveTextContent("AZ");
    // A broken image also falls back.
    fireEvent.error(logo("Selcom") as HTMLImageElement);
    expect(within(within(list).getByRole("listitem", { name: "Selcom" })).getByTestId("provider-logo-fallback")).toHaveTextContent("SC");
  });

  it("opens Connect from the whole card, and Manage from a connected card", async () => {
    serve(overview({ gateways: [gateway()] }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });

    await user.click(within(list).getByRole("button", { name: "Connect ClickPesa payment gateway" }));
    const connect = screen.getByRole("dialog", { name: "Connect ClickPesa" });
    // Detail lives in the drawer.
    expect(within(connect).getByRole("link", { name: /documentation/i })).toHaveAttribute("href", "https://docs.clickpesa.com");
    expect(within(connect).getByText(/Client ID and API key/)).toBeInTheDocument();
    expect(within(connect).getByText("Status confirmed through the provider's API")).toBeInTheDocument();
    await user.click(within(connect).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    expect(within(list).queryByRole("button", { name: "Connect InfinityPay payment gateway" })).not.toBeInTheDocument();
    await user.click(within(list).getByRole("button", { name: "Manage InfinityPay payment gateway" }));
    const manage = screen.getByRole("dialog", { name: "Manage InfinityPay" });
    const integration = within(manage).getByRole("article", { name: "My InfinityPay" });
    expect(within(integration).getByText("••••7Y3K")).toBeInTheDocument();
    expect(within(integration).getByText(WEBHOOK)).toBeInTheDocument();
    for (const action of [/test connection/i, /replace credentials/i, /disable/i, /disconnect/i]) {
      expect(within(integration).getByRole("button", { name: action })).toBeInTheDocument();
    }
    expect(within(manage).getByRole("link", { name: /view payments/i })).toHaveAttribute("href", "/dashboard/finance/payments");
  });

  it("shows Test connection results inside the Manage drawer", async () => {
    serve(overview({ gateways: [gateway()] }));
    mutateMock.mockResolvedValue({
      success: true,
      data: { outcome: "connected", message: "InfinityPay accepted your secret key.", gateway: gateway() },
    });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    await user.click(await screen.findByRole("button", { name: "Manage InfinityPay payment gateway" }));
    const manage = screen.getByRole("dialog", { name: "Manage InfinityPay" });
    await user.click(within(manage).getByRole("button", { name: /test connection/i }));
    expect(await within(manage).findByRole("status")).toHaveTextContent("My InfinityPay: InfinityPay accepted your secret key.");
  });

  it("closes the drawer before asking to disconnect", async () => {
    serve(overview({ gateways: [gateway()] }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    await user.click(await screen.findByRole("button", { name: "Manage InfinityPay payment gateway" }));
    const manage = screen.getByRole("dialog", { name: "Manage InfinityPay" });
    await user.click(within(manage).getByRole("button", { name: /disconnect/i }));
    expect(screen.queryByRole("dialog", { name: "Manage InfinityPay" })).not.toBeInTheDocument();
    expect(await screen.findByRole("alertdialog")).toBeInTheDocument();
  });

  it("never opens setup from a Coming soon card", async () => {
    serve(overview(), WITH_COMING_SOON);
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    const item = within(list).getByRole("listitem", { name: "SonicPesa" });
    expect(within(item).queryByRole("button")).not.toBeInTheDocument();
    const card = within(item).getByRole("group", { name: "SonicPesa payment gateway, coming soon" });
    expect(card).toHaveAttribute("aria-disabled", "true");
    expect(card.className).toContain("cursor-not-allowed");
    await user.click(card);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens a card from the keyboard with Enter and Space and shows a focus ring", async () => {
    serve(overview({ gateways: [gateway()] }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });

    const selcom = within(list).getByRole("button", { name: "Connect Selcom payment gateway" });
    expect(selcom.className).toContain("focus-visible:ring-2");
    selcom.focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("dialog", { name: "Connect Selcom" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    within(list).getByRole("button", { name: "Manage InfinityPay payment gateway" }).focus();
    await user.keyboard(" ");
    expect(screen.getByRole("dialog", { name: "Manage InfinityPay" })).toBeInTheDocument();
  });

  it("lays the cards out 1 / 2 / 3 columns with consistent heights for both densities", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    expect(list.className).toContain("grid-cols-1");
    expect(list.className).toContain("md:grid-cols-2");
    expect(list.className).toContain("lg:grid-cols-3");
    expect(list.className).not.toMatch(/grid-cols-[4-9]/);
    const card = within(list).getByRole("button", { name: "Connect ClickPesa payment gateway" });
    expect(card.className).toContain("min-h-[148px]");
    expect(card.className).toContain("compact:min-h-[116px]");
    expect(card.className).toContain("h-full");
  });

  it("filters and searches the catalog", async () => {
    serve(overview({ gateways: [gateway()] }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    const names = () =>
      within(screen.getByRole("list", { name: "Payment providers" }))
        .getAllByRole("listitem")
        .map((li) => li.getAttribute("aria-label"));

    await user.click(screen.getByRole("radio", { name: "Coming soon" }));
    expect(screen.getByRole("status")).toHaveTextContent("No providers in this view.");
    await user.click(screen.getByRole("radio", { name: "Connected" }));
    expect(names()).toEqual(["InfinityPay"]);
    await user.click(screen.getByRole("radio", { name: "Beta" }));
    expect(names()).toEqual(SEVEN);
    await user.click(screen.getByRole("radio", { name: "Available" }));
    expect(names()).toEqual(SEVEN);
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
    await user.click(within(list).getByRole("button", { name: "Connect InfinityPay payment gateway" }));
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
    await user.click(within(list).getByRole("button", { name: "Connect InfinityPay payment gateway" }));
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
    expect(screen.queryByRole("button", { name: /^connect/i })).not.toBeInTheDocument();
    // Unconnected providers are locked; the connected one opens read-only.
    const list = screen.getByRole("list", { name: "Payment providers" });
    expect(within(list).getByRole("group", { name: /ClickPesa payment gateway, not available/ })).toHaveAttribute("aria-disabled", "true");
    expect(within(list).getByRole("button", { name: "View InfinityPay payment gateway" })).toBeInTheDocument();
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

  it("opens the Snippe connect drawer with its own fields and the docs link inside", async () => {
    serve(overview(), CATALOG.map((p) => (p.key === "SNIPPE" ? { ...p, documentation_url: "https://docs.snippe.sh/docs/2026-01-25" } : p)));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    expect(within(list).queryAllByRole("link")).toHaveLength(0);
    await user.click(within(list).getByRole("button", { name: "Connect Snippe payment gateway" }));
    const drawer = screen.getByRole("dialog", { name: "Connect Snippe" });
    expect(within(drawer).getByRole("link", { name: /documentation/i })).toHaveAttribute(
      "href",
      "https://docs.snippe.sh/docs/2026-01-25",
    );
  });

  it("shows the Snippe provider balance on request, labelled as outside the wallet", async () => {
    const snippe = gateway({
      id: "g7",
      provider: "SNIPPE",
      provider_name: "Snippe",
      display_name: "My Snippe",
      environment: "production",
      capabilities: ["balance", "mobile_money", "status_check", "webhooks"],
      credential_fields: [],
      credential_hints: {},
    });
    const data = overview({ gateways: [snippe] });
    fetchMock.mockImplementation((path: string) => {
      if (path.endsWith("/providers")) return Promise.resolve({ success: true, data: CATALOG });
      if (path === "/api/v1/payment-gateways/g7/balance") {
        return Promise.resolve({
          success: true,
          data: { gateway_id: "g7", available: "1234567.5", total: null, currency: "TZS", checked_at: "2026-12-06T10:00:00Z" },
        });
      }
      return Promise.resolve({ success: true, data });
    });
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    await user.click(within(list).getByRole("button", { name: "Manage Snippe payment gateway" }));
    const drawer = screen.getByRole("dialog", { name: "Manage Snippe" });
    const panel = within(drawer).getByRole("region", { name: "Provider balance" });
    expect(panel).toHaveTextContent(/never added to your Infinity Billing wallet/);
    expect(fetchMock).not.toHaveBeenCalledWith("/api/v1/payment-gateways/g7/balance", expect.anything());
    await user.click(within(panel).getByRole("button", { name: "Check balance" }));
    expect(await within(panel).findByTestId("provider-balance")).toHaveTextContent("TZS 1,234,567.5");
  });

  it("offers no balance for providers that don't report one", async () => {
    serve(overview({ gateways: [gateway()] }));
    const user = userEvent.setup();
    renderWithProviders(<PaymentGatewaysPage />);
    const list = await screen.findByRole("list", { name: "Payment providers" });
    await user.click(within(list).getByRole("button", { name: "Manage InfinityPay payment gateway" }));
    const drawer = screen.getByRole("dialog", { name: "Manage InfinityPay" });
    expect(within(drawer).queryByRole("region", { name: "Provider balance" })).not.toBeInTheDocument();
  });

  it("renders the marketplace in Kiswahili", async () => {
    serve(overview());
    renderWithProviders(<PaymentGatewaysPage />, { locale: "sw" });
    expect(await screen.findByText("Hakuna Payment Gateway iliyounganishwa")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Wanakuja hivi karibuni" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Beta" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unganisha Payment Gateway ya ClickPesa" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/gateways\.(catalog|wizard|card|mode)\./);
  });
});
