/**
 * Single source of truth for Infinity Billing's public-facing contact
 * details, referenced by the footer, /contact, /support, /privacy, and
 * /terms. Update here to change everywhere.
 */
export const PUBLIC_CONTACT = {
  generalEmail: "info@infinityradius.com",
  supportEmail: "help@infinityradius.com",
  phoneDisplay: "+255 747 730 270",
  phoneHref: "tel:+255747730270",
} as const;
