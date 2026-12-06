/**
 * The single source of the web app's HTTP security headers.
 *
 * - STATIC_SECURITY_HEADERS are the same on every response (pages, 404s,
 *   static files), so next.config.ts sends them for every path.
 * - The Content-Security-Policy carries a fresh per-request nonce, so
 *   proxy.ts builds it with buildContentSecurityPolicy() for each page
 *   request. It is never also set in next.config.ts — one header, one
 *   source.
 *
 * Every origin in the policy is derived from the public env (API base URL,
 * Supabase URL): the browser talks to nothing else. Payment providers, SMS
 * gateways and AI vendors are called by the API server-to-server and so
 * are deliberately absent.
 */

/** No `preload`: preloading is a separate, hard-to-reverse decision. */
export const HSTS_VALUE = "max-age=31536000; includeSubDomains";

/** Least privilege: nothing in the app uses these browser features. */
export const PERMISSIONS_POLICY_VALUE = [
  "camera=()",
  "microphone=()",
  "geolocation=()",
  "usb=()",
  "accelerometer=()",
  "gyroscope=()",
  "magnetometer=()",
  "payment=(self)",
  "fullscreen=(self)",
].join(", ");

export const STATIC_SECURITY_HEADERS: ReadonlyArray<{ key: string; value: string }> = [
  { key: "Strict-Transport-Security", value: HSTS_VALUE },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: PERMISSIONS_POLICY_VALUE },
  // Legacy twin of CSP frame-ancestors 'self', for browsers without CSP2.
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
];

/**
 * The captive portal's last step posts a hidden form to the hotspot
 * router's own login page — a LAN address (often plain http) that is
 * different for every router and can't be listed ahead of time. Only these
 * paths may submit forms off-site, and only these skip
 * upgrade-insecure-requests (which would rewrite that http form target to
 * https and break the hand-off).
 */
const ROUTER_HANDOFF_PATHS = ["/captive-portal"];

export function isRouterHandoffPath(pathname: string): boolean {
  return ROUTER_HANDOFF_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

function originOf(url: string): string {
  return new URL(url).origin;
}

export interface CspOptions {
  nonce: string;
  pathname: string;
  apiBaseUrl: string;
  supabaseUrl: string;
  isDev: boolean;
}

export function buildContentSecurityPolicy({
  nonce,
  pathname,
  apiBaseUrl,
  supabaseUrl,
  isDev,
}: CspOptions): string {
  const api = originOf(apiBaseUrl);
  const supabase = originOf(supabaseUrl);
  const handoff = isRouterHandoffPath(pathname);

  const directives: Array<[string, string[]]> = [
    ["default-src", ["'self'"]],
    // 'strict-dynamic': scripts the nonced Next.js runtime loads are
    // trusted; nothing else, inline or remote, runs. React needs eval only
    // for dev-mode debugging, never in production.
    ["script-src", ["'self'", `'nonce-${nonce}'`, "'strict-dynamic'", ...(isDev ? ["'unsafe-eval'"] : [])]],
    // React style={{}} attributes and Radix positioning write inline
    // styles; styles can't run code. No nonce here — a nonce would make
    // browsers ignore 'unsafe-inline' and break those attributes.
    ["style-src", ["'self'", "'unsafe-inline'"]],
    // https: covers the API's logo endpoint and any https logo a tenant
    // record points at (legacy logo_url); data: covers Supabase's MFA
    // QR code (a data:image/svg) and next/image blur placeholders.
    ["img-src", ["'self'", "data:", "https:"]],
    // next/font self-hosts the fonts.
    ["font-src", ["'self'"]],
    ["connect-src", ["'self'", api, supabase]],
    ["frame-src", ["'none'"]],
    ["object-src", ["'none'"]],
    ["base-uri", ["'self'"]],
    ["form-action", handoff ? ["'self'", "http:", "https:"] : ["'self'"]],
    ["frame-ancestors", ["'self'"]],
  ];

  const policy = directives.map(([name, sources]) => `${name} ${sources.join(" ")}`);
  if (!handoff && !isDev) policy.push("upgrade-insecure-requests");
  return policy.join("; ");
}

/** 128 bits of randomness, base64 — unguessable and unique per request. */
export function createNonce(): string {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary);
}
