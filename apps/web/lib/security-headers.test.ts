import { describe, expect, it } from "vitest";
import nextConfig from "../next.config";
import {
  HSTS_VALUE,
  PERMISSIONS_POLICY_VALUE,
  STATIC_SECURITY_HEADERS,
  buildContentSecurityPolicy,
  createNonce,
  isRouterHandoffPath,
} from "./security-headers";

const API = "https://infinity-radius-production.up.railway.app";
const SUPABASE = "https://xocgcffxqopyzykeweuj.supabase.co";

function csp(pathname = "/dashboard", isDev = false) {
  return buildContentSecurityPolicy({
    nonce: "abc123",
    pathname,
    apiBaseUrl: `${API}/`,
    supabaseUrl: SUPABASE,
    isDev,
  });
}

function directives(policy: string): Map<string, string[]> {
  return new Map(
    policy.split(";").map((part) => {
      const [name, ...sources] = part.trim().split(/\s+/);
      return [name ?? "", sources];
    }),
  );
}

function header(key: string): string | undefined {
  return STATIC_SECURITY_HEADERS.find((h) => h.key === key)?.value;
}

describe("static security headers", () => {
  it("HSTS is a year with subdomains and is not preloaded", () => {
    expect(header("Strict-Transport-Security")).toBe("max-age=31536000; includeSubDomains");
    expect(HSTS_VALUE).not.toContain("preload");
  });

  it("sets nosniff, a safe referrer policy and same-origin framing", () => {
    expect(header("X-Content-Type-Options")).toBe("nosniff");
    expect(header("Referrer-Policy")).toBe("strict-origin-when-cross-origin");
    expect(header("X-Frame-Options")).toBe("SAMEORIGIN");
  });

  it("Permissions-Policy denies unused features and never uses a wildcard", () => {
    for (const denied of [
      "camera=()",
      "microphone=()",
      "geolocation=()",
      "usb=()",
      "accelerometer=()",
      "gyroscope=()",
      "magnetometer=()",
    ]) {
      expect(PERMISSIONS_POLICY_VALUE).toContain(denied);
    }
    expect(PERMISSIONS_POLICY_VALUE).toContain("payment=(self)");
    expect(PERMISSIONS_POLICY_VALUE).toContain("fullscreen=(self)");
    expect(PERMISSIONS_POLICY_VALUE).not.toContain("*");
    expect(PERMISSIONS_POLICY_VALUE).not.toContain("interest-cohort");
  });

  it("each header appears once, and the CSP is not a static header", () => {
    const keys = STATIC_SECURITY_HEADERS.map((h) => h.key.toLowerCase());
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).not.toContain("content-security-policy");
  });

  it("next.config sends exactly these headers on every path", async () => {
    const rules = await nextConfig.headers!();
    expect(rules).toHaveLength(1);
    expect(rules[0]!.source).toBe("/:path*");
    expect(rules[0]!.headers).toEqual([...STATIC_SECURITY_HEADERS]);
  });
});

describe("Content-Security-Policy", () => {
  it("has every required directive", () => {
    const d = directives(csp());
    for (const name of [
      "default-src",
      "script-src",
      "style-src",
      "img-src",
      "connect-src",
      "object-src",
      "base-uri",
      "frame-ancestors",
      "form-action",
    ]) {
      expect(d.has(name), name).toBe(true);
    }
    expect(d.get("object-src")).toEqual(["'none'"]);
    expect(d.get("frame-ancestors")).toEqual(["'self'"]);
    expect(d.get("base-uri")).toEqual(["'self'"]);
  });

  it("never allows a wildcard where it matters", () => {
    const d = directives(csp());
    for (const name of ["default-src", "script-src", "connect-src"]) {
      expect(d.get(name)).not.toContain("*");
      expect(d.get(name)!.some((s) => s.includes("*"))).toBe(false);
    }
  });

  it("scripts run only by nonce: no unsafe-inline or unsafe-eval in production", () => {
    const script = directives(csp()).get("script-src")!;
    expect(script).toContain("'nonce-abc123'");
    expect(script).toContain("'strict-dynamic'");
    expect(script).not.toContain("'unsafe-inline'");
    expect(script).not.toContain("'unsafe-eval'");
  });

  it("allows unsafe-eval only in development", () => {
    expect(directives(csp("/dashboard", true)).get("script-src")).toContain("'unsafe-eval'");
  });

  it("connects only to the app, the exact API origin and the exact Supabase project", () => {
    expect(directives(csp()).get("connect-src")).toEqual(["'self'", API, SUPABASE]);
    expect(csp()).not.toContain("*.supabase.co");
  });

  it("names no server-to-server provider", () => {
    for (const host of ["snippe", "selcom", "azampay", "clickpesa", "swalasms", "nextsms", "anthropic", "openai"]) {
      expect(csp().toLowerCase()).not.toContain(host);
    }
  });

  it("app pages only submit forms to themselves and upgrade insecure requests", () => {
    const policy = csp("/login");
    expect(directives(policy).get("form-action")).toEqual(["'self'"]);
    expect(policy).toContain("upgrade-insecure-requests");
  });

  it("the captive portal may hand off to the router's own (http) login page", () => {
    const policy = csp("/captive-portal");
    expect(directives(policy).get("form-action")).toEqual(["'self'", "http:", "https:"]);
    expect(policy).not.toContain("upgrade-insecure-requests");
  });

  it("only the captive portal route is a router hand-off path", () => {
    expect(isRouterHandoffPath("/captive-portal")).toBe(true);
    expect(isRouterHandoffPath("/dashboard/experience/captive-portal")).toBe(false);
    expect(isRouterHandoffPath("/captive-portal-evil")).toBe(false);
  });
});

describe("createNonce", () => {
  it("is 128-bit base64 and different every time", () => {
    const a = createNonce();
    const b = createNonce();
    expect(a).toMatch(/^[A-Za-z0-9+/]{22}==$/);
    expect(a).not.toBe(b);
  });
});
