import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "@/test/render";

const fetchMock = vi.fn();
const mutateMock = vi.fn();

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
vi.mock("@/lib/hooks/use-access-token", () => ({ useAccessToken: () => ({ token: "tok", ready: true }) }));
vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return {
    ...actual,
    apiFetch: (...args: unknown[]) => fetchMock(...args),
    apiMutate: (...args: unknown[]) => mutateMock(...args),
  };
});

import {
  PlatformSmsAlerts,
  type PlatformSmsNotification,
  type PlatformSmsOverview,
  type PlatformSmsTemplate,
} from "./platform-sms-alerts";

const ME = "11111111-1111-1111-1111-111111111111";
const OTHER = "22222222-2222-2222-2222-222222222222";
const NO_PHONE = "33333333-3333-3333-3333-333333333333";

const OVERVIEW: PlatformSmsOverview = {
  sms_kill_switch_on: true,
  credential_storage_available: true,
  enabled: false,
  default_language: "en",
  sender: {
    provider: "swalasms",
    provider_name: "SwalaSMS",
    sender_id: "INFINITY",
    environment: "live",
    status: "active",
    credential_hints: { api_key: "••••0123", webhook_secret: null },
    last_verified_at: "2026-12-07T08:00:00Z",
    last_test_at: "2026-12-07T08:01:00Z",
    last_error: null,
    webhook_url: "https://api.infinitybilling.co.tz/api/v1/webhooks/sms/platform/swalasms",
  },
  events: [
    { code: "tenant_signup_admin_alert", audience: "platform_admin", enabled: true, placeholders: ["business_name", "contact_name"], recipients: [ME] },
    { code: "withdrawal_approval_admin_alert", audience: "platform_admin", enabled: true, placeholders: ["business_name", "amount", "reference"], recipients: [] },
    { code: "tenant_approved_welcome", audience: "tenant", enabled: true, placeholders: [], recipients: [] },
    { code: "withdrawal_approved", audience: "tenant", enabled: true, placeholders: [], recipients: [] },
    { code: "withdrawal_completed", audience: "tenant", enabled: true, placeholders: [], recipients: [] },
    { code: "withdrawal_rejected", audience: "tenant", enabled: true, placeholders: [], recipients: [] },
    { code: "withdrawal_failed", audience: "tenant", enabled: true, placeholders: [], recipients: [] },
  ],
  admins: [
    { profile_id: ME, name: "Paul Admin", phone_masked: "+255 7** *** 101", has_valid_phone: true, is_me: true },
    { profile_id: OTHER, name: "Finance Approver", phone_masked: "+255 6** *** 202", has_valid_phone: true, is_me: false },
    { profile_id: NO_PHONE, name: "No Phone Admin", phone_masked: null, has_valid_phone: false, is_me: false },
  ],
  indicators: { pending_client_approvals: 2, pending_withdrawal_approvals: 1, sms_failures_7d: 3 },
};

const TEMPLATES: PlatformSmsTemplate[] = [
  {
    event: "withdrawal_approved",
    audience: "tenant",
    language: "en",
    body: "Infinity Billing: Your withdrawal request of TZS {amount} has been approved and is being processed. Ref: {reference}.",
    is_default: true,
    placeholders: ["name", "business_name", "amount", "reference"],
    preview: "Infinity Billing: Your withdrawal request of TZS 250,000 has been approved and is being processed. Ref: WD-1A2B3C4D.",
    characters: 118,
    segments: 1,
  },
  {
    event: "withdrawal_approved",
    audience: "tenant",
    language: "sw",
    body: "Infinity Billing: Ombi lako la kutoa TZS {amount} limeidhinishwa na linafanyiwa kazi. Kumbukumbu: {reference}.",
    is_default: false,
    placeholders: ["name", "business_name", "amount", "reference"],
    preview: "Infinity Billing: Ombi lako la kutoa TZS 250,000 limeidhinishwa na linafanyiwa kazi. Kumbukumbu: WD-1A2B3C4D.",
    characters: 109,
    segments: 1,
  },
];

const LOG: PlatformSmsNotification[] = [
  {
    id: "n1",
    event: "withdrawal_approval_admin_alert",
    audience: "platform_admin",
    status: "failed",
    recipient_masked: "25571****101",
    tenant_id: "t1",
    tenant_name: "Pwani Fiber",
    subject_type: "withdrawal",
    subject_id: "1a2b3c4d-0000-0000-0000-000000000000",
    provider: "swalasms",
    sender_id: "INFINITY",
    provider_reference: null,
    error_code: "insufficient_balance",
    attempts: 1,
    resend_count: 0,
    can_retry: true,
    created_at: "2026-12-07T09:00:00Z",
    sent_at: null,
    delivered_at: null,
  },
  {
    id: "n2",
    event: "tenant_approved_welcome",
    audience: "tenant",
    status: "delivered",
    recipient_masked: "25575****303",
    tenant_id: "t2",
    tenant_name: "Mwanga WiFi",
    subject_type: "tenant",
    subject_id: "t2",
    provider: "swalasms",
    sender_id: "INFINITY",
    provider_reference: "uid-9",
    error_code: null,
    attempts: 1,
    resend_count: 0,
    can_retry: false,
    created_at: "2026-12-07T08:00:00Z",
    sent_at: "2026-12-07T08:00:01Z",
    delivered_at: "2026-12-07T08:00:09Z",
  },
];

function serve(overview: PlatformSmsOverview = OVERVIEW) {
  fetchMock.mockImplementation((path: string) => {
    if (path.includes("/templates")) return Promise.resolve({ success: true, data: TEMPLATES });
    if (path.includes("/notifications"))
      return Promise.resolve({ success: true, data: LOG, meta: { page: 1, page_size: 50, total: 2, total_pages: 1 } });
    return Promise.resolve({ success: true, data: overview });
  });
}

describe("PlatformSmsAlerts", () => {
  beforeEach(() => {
    fetchMock.mockReset();
    mutateMock.mockReset();
  });

  it("shows real operational indicators linking to the existing management pages", async () => {
    serve();
    renderWithProviders(<PlatformSmsAlerts />);
    const clients = await screen.findByText("Pending client approvals");
    expect(clients.closest("a")).toHaveAttribute("href", "/super-admin/tenants");
    expect(screen.getByText("Pending withdrawal approvals").closest("a")).toHaveAttribute(
      "href",
      "/super-admin/financial/disbursements",
    );
    expect(screen.getByText("SMS delivery failures (7 days)")).toBeInTheDocument();
  });

  it("never renders credentials or full phone numbers, only masked hints", async () => {
    serve();
    renderWithProviders(<PlatformSmsAlerts />);
    await screen.findByText("Platform sender");
    expect(screen.getByLabelText(/^API key/)).toHaveAttribute("type", "password");
    expect(screen.getByLabelText(/^API key/)).toHaveValue("");
    expect(document.body.textContent).toContain("+255 7** *** 101");
    expect(document.body.textContent).not.toMatch(/255712000101|0712000101/);
  });

  it("only offers Platform Admins with a valid number as recipients and saves the selection", async () => {
    serve();
    mutateMock.mockResolvedValue({ success: true, data: OVERVIEW });
    const user = userEvent.setup();
    renderWithProviders(<PlatformSmsAlerts />);
    await screen.findByText("Platform Admin events");

    const withdrawalBlock = screen.getByText("Withdrawal approval required").closest("div")!;
    const noPhone = within(withdrawalBlock).getByText("No Phone Admin").closest("label")!;
    expect(within(noPhone).getByRole("checkbox")).toBeDisabled();
    const approver = within(withdrawalBlock).getByText("Finance Approver").closest("label")!;
    await user.click(within(approver).getByRole("checkbox"));
    await user.click(screen.getByRole("checkbox", { name: "Enable Platform SMS Alerts" }));
    await user.click(screen.getByRole("checkbox", { name: "Withdrawal completed" }));
    await user.click(screen.getByRole("button", { name: "Save settings" }));

    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/super-admin/platform-sms/settings", {
        accessToken: "tok",
        method: "PUT",
        body: expect.objectContaining({
          enabled: true,
          default_language: "en",
          recipients: { tenant_signup_admin_alert: [ME], withdrawal_approval_admin_alert: [OTHER] },
          events: expect.objectContaining({ withdrawal_completed: false, tenant_approved_welcome: true }),
        }),
      }),
    );
  });

  it("previews templates in English and Kiswahili with character and SMS counts", async () => {
    serve();
    const user = userEvent.setup();
    renderWithProviders(<PlatformSmsAlerts />);
    await user.click(await screen.findByRole("tab", { name: "Templates" }));
    const en = await screen.findByTestId("template-withdrawal_approved-en");
    const sw = screen.getByTestId("template-withdrawal_approved-sw");
    expect(within(en).getByText(/approved and is being processed/)).toBeInTheDocument();
    expect(within(en).getByText("118 characters · 1 SMS")).toBeInTheDocument();
    expect(within(sw).getByText(/limeidhinishwa/)).toBeInTheDocument();
    expect(within(sw).getByText("Custom")).toBeInTheDocument();
  });

  it("lists notifications with masked recipients and retries a failed one explicitly", async () => {
    serve();
    mutateMock.mockResolvedValue({ success: true, data: { ...LOG[0], status: "queued", can_retry: false } });
    const user = userEvent.setup();
    renderWithProviders(<PlatformSmsAlerts />);
    await user.click(await screen.findByRole("tab", { name: "Notification log" }));
    expect(await screen.findByText("Pwani Fiber")).toBeInTheDocument();
    expect(screen.getByText("WD-1A2B3C4D")).toBeInTheDocument();
    expect(screen.getByText("25571****101")).toBeInTheDocument();
    expect(screen.getByText("insufficient_balance")).toBeInTheDocument();
    const retries = screen.getAllByRole("button", { name: "Retry SMS" });
    expect(retries).toHaveLength(1); // the delivered one cannot be resent
    await user.click(retries[0]!);
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith("/api/v1/super-admin/platform-sms/notifications/n1/retry", {
        accessToken: "tok",
        method: "POST",
      }),
    );
  });

  it("warns when the deployment kill switch is off and disables the test SMS", async () => {
    serve({ ...OVERVIEW, sms_kill_switch_on: false });
    renderWithProviders(<PlatformSmsAlerts />);
    expect(await screen.findByText(/SMS is switched off on this deployment/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send test SMS to me" })).toBeDisabled();
  });

  it("renders in Kiswahili", async () => {
    serve();
    renderWithProviders(<PlatformSmsAlerts />, { locale: "sw" });
    expect(await screen.findByText("Tahadhari za SMS za Jukwaa")).toBeInTheDocument();
    expect(screen.getByText("Wateja wanaosubiri kuidhinishwa")).toBeInTheDocument();
    expect(screen.getByText("Usajili mpya wa mteja")).toBeInTheDocument();
  });

  it.each(["standard", "light", "dark"] as const)("renders under the %s theme", async (theme) => {
    serve();
    renderWithProviders(<PlatformSmsAlerts />, { theme });
    expect(await screen.findByText("Platform sender")).toBeInTheDocument();
    expect(screen.getByRole("tablist")).toBeInTheDocument();
  });
});
