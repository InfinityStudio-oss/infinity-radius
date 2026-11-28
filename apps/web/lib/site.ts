/**
 * Public brand + canonical-domain constants for SEO (metadataBase,
 * canonical URLs, sitemap, robots, JSON-LD). Not a secret — safe to ship to
 * the browser. NEXT_PUBLIC_SITE_URL can override the canonical origin (e.g.
 * a preview deployment); production defaults to the branded domain.
 */
export const SITE_NAME = "Infinity Billing";

export const SITE_URL = (
  process.env.NEXT_PUBLIC_SITE_URL || "https://www.infinitybilling.co.tz"
).replace(/\/+$/, "");

export const SITE_TAGLINE = "ISP Billing & WiFi Management Platform";

export const SITE_DESCRIPTION =
  "Infinity Billing helps ISPs, WISPs and WiFi operators in Tanzania run hotspot billing, internet packages, vouchers, customer payments, collections and payouts from one platform.";

/** Public, indexable marketing routes — the sitemap is built from this. */
export const PUBLIC_ROUTES = [
  "/",
  "/features",
  "/solutions",
  "/about",
  "/documentation",
  "/get-started",
  "/contact",
  "/support",
  "/privacy",
  "/terms",
] as const;

/** Absolute URL on the canonical origin for a site-relative path. */
export function absoluteUrl(path = "/"): string {
  return `${SITE_URL}${path.startsWith("/") ? path : `/${path}`}`;
}
