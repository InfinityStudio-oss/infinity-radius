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

import SmsPage from "@/app/(app)/dashboard/communications/sms/page";
import { smsProviderName, smsProviderState } from "@/lib/sms";
import { SmsGatewaysPanel, testMessagePreview, type SmsCatalogItem, type SmsGateway } from "./sms-gateways-panel";

const SWALA: SmsCatalogItem = {
  code: "swalasms",
  name: "SwalaSMS",
  availability: "beta",
  website: "https://swalasms.com",
  docs_url: "https://swalasms.com/developers",
  note: "",
  country: "TZ",
  capabilities: ["send", "delivery_status", "signed_webhooks", "sender_id_check", "balance", "test_mode"],
  connectable: true,
  supports_test_environment: true,
  supports_delivery_webhook: true,
  credential_fields: [
    { key: "api_key", secret: true, required: true },
    { key: "webhook_secret", secret: true, required: false },
  ],
};

const GATEWAY: SmsGateway = {
  id: "g9",
  provider: "swalasms",
  display_name: "SwalaSMS",
  sender_id: "MWANGA",
  environment: "live",
  status: "pending_test",
  is_default: false,
  credential_hints: { api_key: "••••abcd", webhook_secret: null },
  credentials_updated_at: "2026-12-06T08:00:00Z",
  last_verified_at: "2026-12-06T08:00:00Z",
  last_test_at: null,
  last_error: null,
  created_at: "2026-12-06T08:00:00Z",
  webhook_url: "https://api.example/api/v1/webhooks/sms/swalasms/g9",
  stats: { sent_30d: 4, delivered_30d: 3, failed_30d: 1, last_message_at: "2026-12-06T09:00:00Z" },
};

function serve(gateways: SmsGateway[], canManage = true) {
  fetchMock.mockResolvedValue({
    success: true,
    data: { catalog: [SWALA], gateways, credential_storage_available: true, sms_enabled: true, can_manage: canManage },
  });
}

describe("SwalaSMS provider", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("shows a Beta Tanzania card with its documented capabilities and state", async () => {
    serve([]);
    renderWithProviders(<SmsGatewaysPanel />);
    const card = await screen.findByTestId("sms-provider");
    expect(within(card).getByText("SwalaSMS")).toBeInTheDocument();
    expect(within(card).getByText("Beta")).toBeInTheDocument();
    const caps = within(card).getByTestId("sms-capabilities");
    for (const label of ["Tanzania", "Send", "Delivery status", "Signed webhooks", "Sender ID check"]) {
      expect(within(caps).getByText(label)).toBeInTheDocument();
    }
    expect(within(card).getByTestId("sms-provider-state")).toHaveTextContent("Not configured");
  });

  it("derives Configured and Connected honestly", () => {
    expect(smsProviderState([])).toBe("not_configured");
    expect(smsProviderState(["pending_test"])).toBe("configured");
    expect(smsProviderState(["failed", "active"])).toBe("connected");
    expect(smsProviderName("swalasms")).toBe("SwalaSMS");
  });

  it("connects with a write-only API key and an optional webhook secret", async () => {
    serve([]);
    mutateMock.mockResolvedValueOnce({ success: true, data: GATEWAY });
    const user = userEvent.setup();
    renderWithProviders(<SmsGatewaysPanel />);
    await user.click(await screen.findByRole("button", { name: "Connect SwalaSMS" }));
    const dialog = screen.getByRole("dialog", { name: "Connect SwalaSMS" });
    const key = within(dialog).getByLabelText(/^API key/);
    expect(key).toHaveAttribute("type", "password");
    expect(within(dialog).getByLabelText(/Webhook signing secret \(optional\)/)).toHaveAttribute("type", "password");
    expect(within(dialog).getByText(/Live keys start swl_live_/)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: /Provider API documentation/ })).toHaveAttribute(
      "href",
      "https://swalasms.com/developers",
    );
    await user.type(within(dialog).getByLabelText(/Sender ID/), "MWANGA");
    await user.type(key, "swl_live_secretKEY0000abcd");
    await user.click(within(dialog).getByRole("button", { name: "Connect and verify" }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/sms/gateways", {
        accessToken: "tok",
        body: {
          provider: "swalasms",
          display_name: null,
          sender_id: "MWANGA",
          environment: "live",
          credentials: { api_key: "swl_live_secretKEY0000abcd" },
        },
      }),
    );
    // Connecting sends nothing; the test SMS waits for the user.
    expect(await screen.findByRole("dialog", { name: "Send a test SMS through SwalaSMS" })).toBeInTheDocument();
    expect(mutateMock).toHaveBeenCalledTimes(1);
  });

  it("shows only a masked key, delivery health, webhook state and translated errors", async () => {
    serve([{ ...GATEWAY, status: "failed", last_error: "sender_id_pending" }]);
    renderWithProviders(<SmsGatewaysPanel />);
    const card = await screen.findByTestId("sms-gateway");
    expect(within(card).getByText(/API key: Configured ••••abcd/)).toBeInTheDocument();
    expect(within(card).getByText(/Webhook signing secret: not set/)).toBeInTheDocument();
    expect(within(card).getByTestId("sms-gateway-stats")).toHaveTextContent("4 sent · 3 delivered · 1 failed · 75% delivered");
    expect(within(card).getByText(/Signing secret not set/)).toBeInTheDocument();
    expect(within(card).getByText(/open SMS Webhooks/)).toBeInTheDocument();
    expect(within(card).getByText("This sender ID is still waiting for approval")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/swl_live_/);
  });

  it("previews the test SMS with the sender and requires the user's own number", async () => {
    serve([GATEWAY]);
    mutateMock.mockResolvedValueOnce({
      success: true,
      data: { gateway: { ...GATEWAY, status: "active" }, message: { status: "rejected", error_code: "insufficient_balance" } },
    });
    const user = userEvent.setup();
    renderWithProviders(<SmsGatewaysPanel />);
    await user.click(await screen.findByRole("button", { name: "Send test SMS" }));
    const dialog = screen.getByRole("dialog");
    const preview = within(dialog).getByTestId("sms-test-preview");
    expect(preview).toHaveTextContent("From: MWANGA");
    expect(preview).toHaveTextContent("Infinity Billing SMS test. Your SwalaSMS integration is working.");
    await user.selectOptions(within(dialog).getByLabelText("Message language"), "sw");
    expect(preview).toHaveTextContent("Jaribio la SMS la Infinity Billing. Muunganisho wa SwalaSMS unafanya kazi.");

    const send = within(dialog).getByRole("button", { name: "Send test" });
    await user.type(within(dialog).getByLabelText(/Phone number/), "0712345678");
    expect(send).toBeDisabled();
    await user.click(within(dialog).getByLabelText(/my own phone number/));
    await user.click(send);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/sms/gateways/g9/test", {
        accessToken: "tok",
        body: { phone: "0712345678", language: "sw" },
      }),
    );
    expect(await screen.findByText(/Insufficient SMS credits/)).toBeInTheDocument();
  });

  it("changes the sender ID and re-verifies without sending", async () => {
    serve([{ ...GATEWAY, status: "active" }]);
    mutateMock
      .mockResolvedValueOnce({ success: true, data: { ...GATEWAY, sender_id: "MWANGA NET" } })
      .mockResolvedValueOnce({ success: true, data: { ...GATEWAY, last_error: null } });
    const user = userEvent.setup();
    renderWithProviders(<SmsGatewaysPanel />);
    await user.click(await screen.findByRole("button", { name: "Change sender ID" }));
    const dialog = screen.getByRole("dialog");
    const input = within(dialog).getByLabelText(/Sender ID/);
    await user.clear(input);
    await user.type(input, "MWANGA NET");
    await user.click(within(dialog).getByRole("button", { name: "Save sender ID" }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/sms/gateways/g9/sender", {
        accessToken: "tok",
        method: "PUT",
        body: { sender_id: "MWANGA NET" },
      }),
    );
    expect(await screen.findByText(/Sender ID changed to MWANGA NET/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Verify again" }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenLastCalledWith("/api/v1/sms/gateways/g9/verify", { accessToken: "tok" }),
    );
    expect(await screen.findByText(/Nothing was sent/)).toBeInTheDocument();
  });

  it("adds a webhook secret without re-typing the API key", async () => {
    serve([{ ...GATEWAY, status: "active" }]);
    mutateMock.mockResolvedValueOnce({ success: true, data: GATEWAY });
    const user = userEvent.setup();
    renderWithProviders(<SmsGatewaysPanel />);
    await user.click(await screen.findByRole("button", { name: "Replace API key" }));
    const dialog = screen.getByRole("dialog", { name: "Update credentials for SwalaSMS" });
    expect(within(dialog).getByText(/Leave a field blank/)).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(/Webhook signing secret/), "whsec-123");
    await user.click(within(dialog).getByRole("button", { name: "Save and verify" }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/sms/gateways/g9/credentials", {
        accessToken: "tok",
        method: "PUT",
        body: { credentials: { webhook_secret: "whsec-123" }, sender_id: "MWANGA" },
      }),
    );
  });

  it("renders in Kiswahili", async () => {
    serve([{ ...GATEWAY, status: "active" }]);
    renderWithProviders(<SmsGatewaysPanel />, { locale: "sw" });
    const card = await screen.findByTestId("sms-provider");
    expect(within(card).getByText("Imeunganishwa")).toBeInTheDocument();
    expect(within(card).getByText("Webhooks zilizosainiwa")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Thibitisha tena" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/sms\.gateways\./);
  });

  it("keeps the test message text in step with the server", () => {
    expect(testMessagePreview("SwalaSMS", "en")).toBe("Infinity Billing SMS test. Your SwalaSMS integration is working.");
    expect(testMessagePreview("SwalaSMS", "sw")).toBe("Jaribio la SMS la Infinity Billing. Muunganisho wa SwalaSMS unafanya kazi.");
  });
});

const OVERVIEW = {
  provider: { state: "ready", provider_code: "swalasms", provider_name: "SwalaSMS", sender_id: "MWANGA" },
  settings: { enabled: true, requested_sender_id: null, default_language: "sw" },
  events: [],
  usage: { month_start: "2026-12-01T00:00:00Z", sent: 1, delivered: 1, failed: 0, not_sent: 0, segments: 1 },
  can_manage: true,
};

const LOG_ROW = {
  id: "m1",
  event: "payment_successful",
  language: "sw",
  recipient_masked: "25571****678",
  status: "delivered",
  provider: "swalasms",
  provider_reference: "9f2c1e3a-4b7d-4e2b-9c3e-2f6a7d8b1c4e",
  provider_status: "delivered",
  error_code: null,
  segments: 1,
  attempts: 1,
  created_at: "2026-12-06T09:00:00Z",
  sent_at: "2026-12-06T09:00:01Z",
  delivered_at: "2026-12-06T09:00:07Z",
  sender_id: "MWANGA",
};

describe("SMS page with SwalaSMS", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
    fetchMock.mockImplementation((path: string) => {
      if (path.startsWith("/api/v1/sms/messages")) {
        return Promise.resolve({ success: true, data: [LOG_ROW], meta: { page: 1, page_size: 50, total: 1 } });
      }
      return Promise.resolve({ success: true, data: OVERVIEW });
    });
  });

  it("logs the provider, sender ID, reference and delivery time with a masked number", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SmsPage />);
    await user.click(await screen.findByRole("tab", { name: "Delivery log" }));
    const row = (await screen.findByText("25571****678")).closest("tr") as HTMLElement;
    expect(within(row).getByText("SwalaSMS")).toBeInTheDocument();
    expect(within(row).getByText("MWANGA")).toBeInTheDocument();
    expect(within(row).getByText("9f2c1e3a…1c4e")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Delivered" })).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/255712345678/);
  });

  it("requires consent before a manual send", async () => {
    mutateMock.mockResolvedValue({ success: true, data: { queued: 1, sent: 1, failed: 0 } });
    const user = userEvent.setup();
    renderWithProviders(<SmsPage />);
    await user.click(await screen.findByRole("tab", { name: "Send" }));
    await user.type(screen.getByRole("textbox", { name: /^Message/ }), "Maintenance tonight.");
    await user.type(screen.getByRole("textbox", { name: /^Recipients/ }), "0712345678");
    const submit = screen.getByRole("button", { name: "Send" });
    expect(submit).toBeDisabled();
    await user.click(screen.getByLabelText(/agreed to receive SMS/));
    expect(submit).toBeEnabled();
    await user.click(submit);
    await user.click(screen.getAllByRole("button", { name: "Send" }).at(-1) as HTMLElement);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(
        "/api/v1/sms/send",
        expect.objectContaining({ body: expect.objectContaining({ consent_confirmed: true, recipients: ["0712345678"] }) }),
      ),
    );
  });
});
