import type { NextConfig } from "next";

// Clickjacking/MIME-sniffing/referrer/permissions hardening only — a
// script/style Content-Security-Policy is deliberately not set here yet.
// Next.js's hydration payload needs either 'unsafe-inline' (weak) or a
// per-request nonce (requires wiring through proxy.ts) to avoid breaking
// the app, and that needs a real browser check before shipping — see
// docs/deployment.md.
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), interest-cohort=()",
  },
  // Clickjacking protection — equivalent to X-Frame-Options: DENY but the
  // modern, CSP-based mechanism; this app is never legitimately framed.
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
];

// Brand migration: Infinity Radius (infinityradius.com) → Infinity Billing
// (www.infinitybilling.co.tz). The old-domain 301 is OFF unless
// LEGACY_DOMAIN_REDIRECT=true is set in Vercel at BUILD time — flip it only
// once www.infinitybilling.co.tz is attached, serving, and Supabase/CORS
// accept it. Only the two legacy hosts match, so the new domain can never
// loop. /captive-portal and /portal are deliberately excluded: MikroTik
// walled gardens on existing routers still allow only the old hostname.
const NEW_ORIGIN = "https://www.infinitybilling.co.tz";
const LEGACY_HOSTS = ["www.infinityradius.com", "infinityradius.com"];
const LEGACY_REDIRECT_ENABLED = process.env.LEGACY_DOMAIN_REDIRECT === "true";

function legacyDomainRedirects() {
  if (!LEGACY_REDIRECT_ENABLED) return [];
  return LEGACY_HOSTS.flatMap((host) => [
    {
      source: "/",
      has: [{ type: "host" as const, value: host }],
      destination: `${NEW_ORIGIN}/`,
      statusCode: 301 as const,
    },
    {
      source: "/:path((?!captive-portal(?:/|$)|portal(?:/|$)).+)",
      has: [{ type: "host" as const, value: host }],
      destination: `${NEW_ORIGIN}/:path`,
      statusCode: 301 as const,
    },
  ]);
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@infinity-radius/ui", "@infinity-radius/types"],
  async redirects() {
    return legacyDomainRedirects();
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: securityHeaders,
      },
    ];
  },
};

export default nextConfig;
