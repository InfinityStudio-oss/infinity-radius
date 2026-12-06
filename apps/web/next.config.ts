import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";
import { STATIC_SECURITY_HEADERS } from "./lib/security-headers";

const withNextIntl = createNextIntlPlugin("./i18n/request.ts");

// Static security headers for every path, pages and static files alike.
// The Content-Security-Policy is per-request (it carries a nonce) and is set
// only in proxy.ts — see lib/security-headers.ts, the single source of both.

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@infinity-radius/ui", "@infinity-radius/types"],
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [...STATIC_SECURITY_HEADERS],
      },
    ];
  },
};

export default withNextIntl(nextConfig);
