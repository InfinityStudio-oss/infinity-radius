import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      // Authenticated apps, account-state screens, auth flows, and the
      // per-router captive portal are not public content.
      disallow: [
        "/dashboard",
        "/super-admin",
        "/account",
        "/captive-portal",
        "/portal",
        "/login",
        "/forgot-password",
        "/reset-password",
      ],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
