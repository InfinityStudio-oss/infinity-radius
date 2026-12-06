import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { PortalView, type PortalViewProps } from "./portal-view";
import { PortalPreview } from "./portal-preview";
import type { PublicPortalConfig } from "@/lib/captive-portal/portal-config";
import type { PortalPackage } from "@/lib/captive-portal/plans";

const CONFIG: PublicPortalConfig = {
  version: 3,
  template: "standard",
  branding: { business_name: "Kibo Net", logo_url: null, accent_color: "#0f766e", welcome_message: null, footer_text: "Karibu" },
  support: { phone: "255712345678", whatsapp: null, email: null, terms_url: null, privacy_url: null },
  packages: { layout: "cards", show_speed: true, show_description: true, featured_package_id: "day", hidden_package_ids: ["secret"] },
  voucher_enabled: true,
  payments_enabled: true,
  payment_provider_label: null,
  language: { default: "en", allow_switch: true },
  show_site_name: true,
};

const PACKAGES: PortalPackage[] = [
  { id: "hour", name: "Hourly", description: null, price_tzs: "500", duration_minutes: 60, download_speed_kbps: 2048, upload_speed_kbps: null, device_limit: 1 },
  { id: "day", name: "Daily", description: "All day", price_tzs: "1000", duration_minutes: 1440, download_speed_kbps: 2048, upload_speed_kbps: null, device_limit: 1 },
  { id: "secret", name: "Hidden plan", description: null, price_tzs: "1", duration_minutes: 60, download_speed_kbps: null, upload_speed_kbps: null, device_limit: 1 },
];

function view(overrides: Partial<PortalViewProps> = {}) {
  const props: PortalViewProps = {
    config: CONFIG,
    packages: PACKAGES,
    language: "en",
    onLanguageChange: vi.fn(),
    siteName: "Main Hall",
    entry: "plans",
    onEntryChange: vi.fn(),
    selectedId: null,
    onSelect: vi.fn(),
    phone: "",
    onPhoneChange: vi.fn(),
    voucherCode: "",
    onVoucherCodeChange: vi.fn(),
    onPay: vi.fn(),
    onRedeem: vi.fn(),
    outcome: null,
    onRetry: vi.fn(),
    ...overrides,
  };
  return { props, ...render(<PortalView {...props} />) };
}

describe("PortalView", () => {
  it("shows real packages with honest badges, hiding tenant-hidden ones", () => {
    view();
    expect(screen.getByText("Kibo Net")).toBeInTheDocument();
    expect(screen.getByText("Site: Main Hall")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Daily/ })).toHaveTextContent("Popular");
    expect(screen.getByRole("radio", { name: /Daily/ })).toHaveTextContent("Save 91%");
    expect(screen.queryByText("Hidden plan")).not.toBeInTheDocument();
    expect(screen.getByText("Select a package to continue")).toBeInTheDocument();
  });

  it("shows a checkout summary and pays only through the callback", async () => {
    const { props } = view({ selectedId: "day", phone: "0712345678" });
    expect(screen.getByText("Order summary")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Pay now/ }));
    expect(props.onPay).toHaveBeenCalledTimes(1);
    // Mobile sticky CTA summarises the same choice.
    expect(screen.getByRole("button", { name: /Continue · TZS 1,000/ })).toBeInTheDocument();
  });

  it("offers no Pay button when the gateway cannot collect", () => {
    view({ config: { ...CONFIG, payments_enabled: false, voucher_enabled: false }, selectedId: "day" });
    expect(screen.queryByRole("button", { name: /Pay now/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Online payment is not available/)).toBeInTheDocument();
  });

  it("never says connected while access is still activating", () => {
    view({ outcome: { kind: "activating" } });
    expect(screen.getByText("Activating your access")).toBeInTheDocument();
    expect(screen.queryByText("Connected")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start browsing" })).not.toBeInTheDocument();
  });

  it("shows expiry and Start browsing once access is active", async () => {
    const onStartBrowsing = vi.fn();
    view({
      outcome: { kind: "connected", expiresAt: "2026-12-05T09:00:00Z", receipt: "R-1", canStartBrowsing: true },
      onStartBrowsing,
    });
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByText(/Expires: 5 Dec 2026, 12:00/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start browsing" }));
    expect(onStartBrowsing).toHaveBeenCalled();
  });

  it("under review warns against paying again and offers no retry", () => {
    view({ outcome: { kind: "under-review" } });
    expect(screen.getByText(/Please do NOT pay again/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("a failed payment can be retried deliberately", async () => {
    const { props } = view({ outcome: { kind: "failed" } });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(props.onRetry).toHaveBeenCalled();
  });

  it("renders the voucher form and Kiswahili copy", () => {
    view({ entry: "voucher", language: "sw" });
    expect(screen.getByText("Nina vocha")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unganisha" })).toBeDisabled();
  });
});

describe("PortalPreview", () => {
  it("renders the same portal, inert, at the chosen device width", () => {
    render(<PortalPreview config={CONFIG} packages={PACKAGES} device="tablet" screen="connected" language="en" />);
    const frame = screen.getByTestId("portal-preview");
    expect(frame).toHaveAttribute("data-device", "tablet");
    expect(screen.getByText("Preview")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
  });

  it("asks for name and email only when the tenant's gateway requires them", async () => {
    const onCustomerChange = vi.fn();
    view({
      config: { ...CONFIG, requires_customer_details: true },
      selectedId: "day",
      customer: { firstName: "", lastName: "", email: "" },
      onCustomerChange,
    });
    expect(screen.getByText("The payment provider needs your name and email for this payment.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Email"), "a");
    expect(onCustomerChange).toHaveBeenCalledWith("email", "a");
    expect(screen.getByLabelText("First name")).toHaveAttribute("autocomplete", "given-name");
  });

  it("shows no customer fields for other gateways", () => {
    view({ selectedId: "day" });
    expect(screen.queryByLabelText("First name")).not.toBeInTheDocument();
  });
});
