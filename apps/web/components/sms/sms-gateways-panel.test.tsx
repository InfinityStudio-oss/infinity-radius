import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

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

import { SmsGatewaysPanel, type SmsCatalogItem, type SmsGateway } from "./sms-gateways-panel";

const CATALOG: SmsCatalogItem[] = [
  {
    code: "nextsms",
    name: "NextSMS",
    availability: "beta",
    website: "https://nextsms.co.tz",
    docs_url: "https://nextsms.co.tz/api-docs",
    note: "",
    connectable: true,
    supports_test_environment: true,
    supports_delivery_webhook: true,
    credential_fields: [
      { key: "api_token", secret: true, required: true },
      { key: "callback_token", secret: true, required: false },
    ],
  },
  ...["africastalking", "swalasms", "blessedtexts", "kilakona"].map((code) => ({
    code,
    name: code,
    availability: "coming_soon" as const,
    website: null,
    docs_url: null,
    note: "",
    connectable: false,
    supports_test_environment: false,
    supports_delivery_webhook: false,
    credential_fields: [],
  })),
];

const GATEWAY: SmsGateway = {
  id: "g1",
  provider: "nextsms",
  display_name: "NextSMS",
  sender_id: "MWANGA",
  environment: "live",
  status: "pending_test",
  is_default: false,
  credential_hints: { api_token: "••••1234", callback_token: null },
  credentials_updated_at: "2026-12-05T08:00:00Z",
  last_verified_at: "2026-12-05T08:00:00Z",
  last_test_at: null,
  last_error: null,
  created_at: "2026-12-05T08:00:00Z",
  webhook_url: "https://api.example/api/v1/webhooks/sms/nextsms/g1",
};

function serve(gateways: SmsGateway[], canManage = true) {
  fetchMock.mockResolvedValue({
    success: true,
    data: { catalog: CATALOG, gateways, credential_storage_available: true, sms_enabled: true, can_manage: canManage },
  });
}

describe("SmsGatewaysPanel", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("lists every candidate provider honestly and only lets documented ones connect", async () => {
    serve([]);
    renderWithProviders(<SmsGatewaysPanel />);
    const cards = await screen.findAllByTestId("sms-provider");
    expect(cards).toHaveLength(5);
    const next = cards.find((c) => c.dataset.availability === "beta")!;
    expect(within(next).getByRole("button")).toBeEnabled();
    for (const card of cards.filter((c) => c.dataset.availability === "coming_soon")) {
      expect(within(card).getByRole("button")).toBeDisabled();
      expect(within(card).getAllByText("Coming soon").length).toBeGreaterThan(0);
    }
    expect(screen.getByText(/No provider connected yet/)).toBeInTheDocument();
  });

  it("connects with write-only secrets, then asks for an explicit test SMS", async () => {
    serve([]);
    mutateMock.mockResolvedValueOnce({ success: true, data: GATEWAY });
    const user = userEvent.setup();
    renderWithProviders(<SmsGatewaysPanel />);
    await user.click(await screen.findByRole("button", { name: "Connect NextSMS" }));

    const dialog = screen.getByRole("dialog", { name: "Connect NextSMS" });
    const submit = within(dialog).getByRole("button", { name: "Connect and verify" });
    expect(submit).toBeDisabled();
    const token = within(dialog).getByLabelText(/^API token/);
    expect(token).toHaveAttribute("type", "password");
    await user.type(within(dialog).getByLabelText(/Sender ID/), "MWANGA");
    await user.type(token, "secret-token-1234");
    await user.click(submit);

    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/sms/gateways", {
        accessToken: "tok",
        body: {
          provider: "nextsms",
          display_name: null,
          sender_id: "MWANGA",
          environment: "live",
          credentials: { api_token: "secret-token-1234" },
        },
      }),
    );
    // Connecting never sends: the test SMS dialog opens and waits for a number.
    expect(await screen.findByRole("dialog", { name: "Send a test SMS through NextSMS" })).toBeInTheDocument();
    expect(mutateMock).toHaveBeenCalledTimes(1);
  });

  it("shows masked hints only and offers manage actions", async () => {
    serve([{ ...GATEWAY, status: "active", is_default: true }]);
    renderWithProviders(<SmsGatewaysPanel />);
    const card = await screen.findByTestId("sms-gateway");
    expect(within(card).getByText(/••••1234/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/secret-token/);
    for (const name of ["Send test SMS", "Verify again", "Change sender ID", "Replace API key", "Check balance", "Disable", "Disconnect"]) {
      expect(within(card).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(within(card).queryByRole("button", { name: "Set as default" })).not.toBeInTheDocument();
    expect(within(card).getByText("Default")).toBeInTheDocument();
  });

  it("sends the test SMS only to the number entered", async () => {
    serve([GATEWAY]);
    mutateMock.mockResolvedValueOnce({
      success: true,
      data: { gateway: { ...GATEWAY, status: "active" }, message: { status: "sent", error_code: null } },
    });
    const user = userEvent.setup();
    renderWithProviders(<SmsGatewaysPanel />);
    await user.click(await screen.findByRole("button", { name: "Send test SMS" }));
    const dialog = screen.getByRole("dialog");
    const send = within(dialog).getByRole("button", { name: "Send test" });
    expect(send).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/Phone number/), "0712345678");
    // The sender must confirm the number is their own.
    expect(send).toBeDisabled();
    await user.click(within(dialog).getByLabelText(/my own phone number/));
    await user.click(send);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/sms/gateways/g1/test", {
        accessToken: "tok",
        body: { phone: "0712345678", language: "en" },
      }),
    );
    expect(await screen.findByText(/Test accepted by the provider/)).toBeInTheDocument();
  });

  it("read-only roles see providers without any action", async () => {
    serve([{ ...GATEWAY, status: "active" }], false);
    renderWithProviders(<SmsGatewaysPanel />);
    const card = await screen.findByTestId("sms-gateway");
    expect(within(card).queryByRole("button")).not.toBeInTheDocument();
    const next = (await screen.findAllByTestId("sms-provider"))[0]!;
    expect(within(next).getByRole("button")).toBeDisabled();
  });

  it("renders in Kiswahili", async () => {
    serve([]);
    renderWithProviders(<SmsGatewaysPanel />, { locale: "sw" });
    expect(await screen.findByText("Watoa huduma wako wa SMS")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/sms\.gateways\./);
  });
});
