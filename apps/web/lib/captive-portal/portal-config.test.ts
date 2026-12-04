import { describe, expect, it } from "vitest";
import {
  PORTAL_TEMPLATES,
  TEMPLATE_TOKENS,
  initialEntryFor,
  onAccent,
  previewConfigFrom,
  visiblePackages,
  type PortalConfig,
} from "./portal-config";
import { PORTAL_COPY, resolvePortalLanguage } from "./portal-i18n";

const DRAFT: PortalConfig = {
  template: "standard",
  branding: { business_name: null, logo_id: null, accent_color: "#0f766e", welcome_message: null, footer_text: null },
  support: { phone: null, whatsapp: null, email: null, terms_url: null, privacy_url: null },
  packages: { layout: "cards", show_speed: true, show_description: true, featured_package_id: null, hidden_package_ids: [] },
  voucher: { enabled: true },
  payments: { enabled: true },
  language: { default: "auto", allow_switch: true },
  advanced: { show_site_name: true },
};

describe("templates", () => {
  it("ships exactly the six original templates, each with full tokens", () => {
    expect([...PORTAL_TEMPLATES]).toEqual(["standard", "signal", "minimal", "night", "voucher_first", "quick_buy"]);
    for (const template of PORTAL_TEMPLATES) {
      expect(TEMPLATE_TOKENS[template].bg).toMatch(/^#[0-9a-f]{6}$/);
    }
  });

  it("picks readable text on light and dark accents", () => {
    expect(onAccent("#fde047")).toBe("#0b1220");
    expect(onAccent("#1e3a8a")).toBe("#ffffff");
    expect(onAccent("not-a-colour")).toBe("#ffffff");
  });

  it("opens voucher_first on the voucher form only when vouchers are on", () => {
    expect(initialEntryFor({ template: "voucher_first", voucher_enabled: true, payments_enabled: true })).toBe("voucher");
    expect(initialEntryFor({ template: "voucher_first", voucher_enabled: false, payments_enabled: true })).toBe("plans");
    expect(initialEntryFor({ template: "standard", voucher_enabled: true, payments_enabled: false })).toBe("voucher");
    expect(initialEntryFor({ template: "standard", voucher_enabled: true, payments_enabled: true })).toBe("plans");
  });
});

describe("previewConfigFrom", () => {
  it("never offers payment in the preview when the gateway cannot collect", () => {
    const off = previewConfigFrom(DRAFT, { tenantName: "Kibo Net", logoUrl: null, paymentsAvailable: false, providerLabel: "Selcom" });
    expect(off.payments_enabled).toBe(false);
    expect(off.payment_provider_label).toBeNull();
    expect(off.branding.business_name).toBe("Kibo Net");
    const on = previewConfigFrom(DRAFT, { tenantName: "Kibo Net", logoUrl: null, paymentsAvailable: true, providerLabel: null });
    expect(on.payments_enabled).toBe(true);
  });
});

describe("visiblePackages", () => {
  it("drops hidden packages and puts the featured one first", () => {
    const list = ["a", "b", "c"].map((id) => ({
      id,
      name: id,
      description: null,
      price_tzs: "100",
      duration_minutes: 60,
      download_speed_kbps: null,
      upload_speed_kbps: null,
      device_limit: 1,
    }));
    expect(visiblePackages(list, { hidden_package_ids: ["b"], featured_package_id: "c" }).map((p) => p.id)).toEqual(["c", "a"]);
  });
});

describe("portal language", () => {
  it("prefers the customer's stored choice, then the tenant default, then the browser", () => {
    expect(resolvePortalLanguage("en", ["sw-TZ"], "sw")).toBe("sw");
    expect(resolvePortalLanguage("sw", ["en-US"], null)).toBe("sw");
    expect(resolvePortalLanguage("auto", ["sw-TZ", "en"], null)).toBe("sw");
    expect(resolvePortalLanguage("auto", ["en-GB"], null)).toBe("en");
    expect(resolvePortalLanguage("auto", [], "fr")).toBe("en");
  });

  it("has a Kiswahili string for every English one", () => {
    expect(Object.keys(PORTAL_COPY.sw).sort()).toEqual(Object.keys(PORTAL_COPY.en).sort());
    for (const value of Object.values(PORTAL_COPY.sw)) expect(value.trim()).not.toBe("");
  });
});
