/**
 * Captive portal configuration types (mirroring apps/api/app/schemas/
 * captive_studio.py) and the six original Infinity Billing portal
 * templates, expressed as design tokens.
 *
 * The portal is a public page outside the dashboard's own theme, so each
 * template carries its full palette; only the accent comes from the tenant.
 */

import type { PortalPackage } from "@/lib/captive-portal/plans";

export const PORTAL_TEMPLATES = [
  "standard",
  "signal",
  "minimal",
  "night",
  "voucher_first",
  "quick_buy",
] as const;
export type PortalTemplate = (typeof PORTAL_TEMPLATES)[number];
export type PackageLayout = "cards" | "list" | "compact";

export interface PortalConfig {
  template: PortalTemplate;
  branding: {
    business_name: string | null;
    logo_id: string | null;
    accent_color: string | null;
    welcome_message: string | null;
    footer_text: string | null;
  };
  support: {
    phone: string | null;
    whatsapp: string | null;
    email: string | null;
    terms_url: string | null;
    privacy_url: string | null;
  };
  packages: {
    layout: PackageLayout;
    show_speed: boolean;
    show_description: boolean;
    featured_package_id: string | null;
    hidden_package_ids: string[];
  };
  voucher: { enabled: boolean };
  payments: { enabled: boolean };
  language: { default: "en" | "sw" | "auto"; allow_switch: boolean };
  advanced: { show_site_name: boolean };
}

/** What the public endpoint returns — and what the studio builds for its preview. */
export interface PublicPortalConfig {
  version: number;
  template: PortalTemplate;
  branding: {
    business_name: string;
    logo_url: string | null;
    accent_color: string | null;
    welcome_message: string | null;
    footer_text: string | null;
  };
  support: PortalConfig["support"];
  packages: PortalConfig["packages"];
  voucher_enabled: boolean;
  payments_enabled: boolean;
  payment_provider_label: string | null;
  /** The gateway needs the customer's first name, last name and email (Snippe). */
  requires_customer_details?: boolean;
  language: PortalConfig["language"];
  show_site_name: boolean;
}

export const DEFAULT_ACCENT = "#2563eb";

export interface TemplateTokens {
  bg: string;
  surface: string;
  surfaceAlt: string;
  text: string;
  muted: string;
  border: string;
  /** Hero band behind the header: "none" | "band" | "wave" */
  hero: "none" | "band" | "wave";
  radius: string;
  dark: boolean;
  /** Which entry the template puts first. */
  lead: "plans" | "voucher" | "quick";
}

export const TEMPLATE_TOKENS: Record<PortalTemplate, TemplateTokens> = {
  standard: {
    bg: "#f4f6fa",
    surface: "#ffffff",
    surfaceAlt: "#eef1f6",
    text: "#0f172a",
    muted: "#5b6577",
    border: "#dde3ec",
    hero: "band",
    radius: "16px",
    dark: false,
    lead: "plans",
  },
  signal: {
    bg: "#f2f5f9",
    surface: "#ffffff",
    surfaceAlt: "#e9eef5",
    text: "#0b1324",
    muted: "#526077",
    border: "#d7dee9",
    hero: "wave",
    radius: "18px",
    dark: false,
    lead: "plans",
  },
  minimal: {
    bg: "#ffffff",
    surface: "#ffffff",
    surfaceAlt: "#f6f7f9",
    text: "#111827",
    muted: "#6b7280",
    border: "#e5e7eb",
    hero: "none",
    radius: "10px",
    dark: false,
    lead: "plans",
  },
  night: {
    bg: "#0a1020",
    surface: "#121a2e",
    surfaceAlt: "#1a2440",
    text: "#e8edf7",
    muted: "#97a3bd",
    border: "#26324f",
    hero: "wave",
    radius: "18px",
    dark: true,
    lead: "plans",
  },
  voucher_first: {
    bg: "#f5f6f8",
    surface: "#ffffff",
    surfaceAlt: "#eceff3",
    text: "#101828",
    muted: "#5d6779",
    border: "#dce1e8",
    hero: "band",
    radius: "14px",
    dark: false,
    lead: "voucher",
  },
  quick_buy: {
    bg: "#f3f6f4",
    surface: "#ffffff",
    surfaceAlt: "#e8efea",
    text: "#0d1a14",
    muted: "#55665d",
    border: "#d6e0da",
    hero: "none",
    radius: "14px",
    dark: false,
    lead: "quick",
  },
};

function channel(hex: string, start: number): number {
  const value = parseInt(hex.slice(start, start + 2), 16) / 255;
  return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
}

/** Text colour that stays readable on the tenant's accent (WCAG relative luminance). */
export function onAccent(accent: string): string {
  if (!/^#[0-9a-fA-F]{6}$/.test(accent)) return "#ffffff";
  const luminance = 0.2126 * channel(accent, 1) + 0.7152 * channel(accent, 3) + 0.0722 * channel(accent, 5);
  return luminance > 0.45 ? "#0b1220" : "#ffffff";
}

export function accentOf(config: Pick<PublicPortalConfig, "branding">): string {
  const value = config.branding.accent_color;
  return value && /^#[0-9a-fA-F]{6}$/.test(value) ? value : DEFAULT_ACCENT;
}

/** Packages the portal shows: tenant-hidden ones removed, featured first. */
export function visiblePackages(
  packages: readonly PortalPackage[],
  settings: Pick<PortalConfig["packages"], "hidden_package_ids" | "featured_package_id">,
): PortalPackage[] {
  const hidden = new Set(settings.hidden_package_ids);
  const shown = packages.filter((p) => !hidden.has(p.id));
  return [
    ...shown.filter((p) => p.id === settings.featured_package_id),
    ...shown.filter((p) => p.id !== settings.featured_package_id),
  ];
}

/** Builds the public projection from a draft, for the live studio preview. */
export function previewConfigFrom(
  draft: PortalConfig,
  options: {
    tenantName: string;
    logoUrl: string | null;
    paymentsAvailable: boolean;
    providerLabel: string | null;
    requiresCustomerDetails?: boolean;
  },
): PublicPortalConfig {
  return {
    version: 0,
    template: draft.template,
    branding: {
      business_name: draft.branding.business_name?.trim() || options.tenantName,
      logo_url: options.logoUrl,
      accent_color: draft.branding.accent_color,
      welcome_message: draft.branding.welcome_message,
      footer_text: draft.branding.footer_text,
    },
    support: draft.support,
    packages: draft.packages,
    voucher_enabled: draft.voucher.enabled,
    payments_enabled: draft.payments.enabled && options.paymentsAvailable,
    payment_provider_label: options.paymentsAvailable ? options.providerLabel : null,
    requires_customer_details: options.paymentsAvailable && Boolean(options.requiresCustomerDetails),
    language: draft.language,
    show_site_name: draft.advanced.show_site_name,
  };
}

/** Where the portal opens: the voucher-first template leads with the
 *  voucher form (when vouchers are on); every other template with plans. */
export function initialEntryFor(config: Pick<PublicPortalConfig, "template" | "voucher_enabled" | "payments_enabled">): "plans" | "voucher" {
  if (!config.voucher_enabled) return "plans";
  if (!config.payments_enabled) return "voucher";
  return TEMPLATE_TOKENS[config.template].lead === "voucher" ? "voucher" : "plans";
}

/** The API returns logo paths relative to itself. */
export function absoluteLogoUrl(url: string | null, apiBase: string): string | null {
  if (!url) return null;
  return url.startsWith("/") ? `${apiBase}${url}` : url;
}
