// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/env", () => ({
  clientEnv: {
    NEXT_PUBLIC_API_BASE_URL: "https://api.example.test",
    NEXT_PUBLIC_SUPABASE_URL: "https://project.supabase.example",
    NEXT_PUBLIC_SUPABASE_ANON_KEY: "anon",
  },
}));

const refreshed = vi.hoisted(() => ({ cookies: [] as { name: string; value: string }[] }));

vi.mock("@supabase/ssr", () => ({
  createServerClient: (
    _url: string,
    _key: string,
    options: { cookies: { setAll: (c: { name: string; value: string; options: object }[]) => void } },
  ) => ({
    auth: {
      getUser: async () => {
        if (refreshed.cookies.length) {
          options.cookies.setAll(refreshed.cookies.map((c) => ({ ...c, options: {} })));
        }
        return { data: { user: null } };
      },
    },
  }),
}));

const { proxy } = await import("./proxy");

function nonceOf(csp: string | null): string {
  const match = /'nonce-([^']+)'/.exec(csp ?? "");
  if (!match?.[1]) throw new Error("no nonce in CSP");
  return match[1];
}

describe("proxy", () => {
  it("sends the CSP on the response and forwards it (with the nonce) to rendering", async () => {
    refreshed.cookies = [];
    const response = await proxy(new NextRequest("https://www.example.test/login"));
    const csp = response.headers.get("content-security-policy");
    const nonce = nonceOf(csp);

    expect(csp).toContain("connect-src 'self' https://api.example.test https://project.supabase.example");
    expect(response.headers.get("x-middleware-request-content-security-policy")).toBe(csp);
    expect(response.headers.get("x-middleware-request-x-nonce")).toBe(nonce);
  });

  it("uses a fresh nonce per request", async () => {
    refreshed.cookies = [];
    const a = await proxy(new NextRequest("https://www.example.test/"));
    const b = await proxy(new NextRequest("https://www.example.test/"));
    expect(nonceOf(a.headers.get("content-security-policy"))).not.toBe(
      nonceOf(b.headers.get("content-security-policy")),
    );
  });

  it("keeps the CSP and the refreshed session cookie when Supabase rotates it", async () => {
    refreshed.cookies = [{ name: "sb-session", value: "rotated" }];
    const response = await proxy(new NextRequest("https://www.example.test/dashboard"));
    expect(response.headers.get("content-security-policy")).toContain("'strict-dynamic'");
    expect(response.cookies.get("sb-session")?.value).toBe("rotated");
    expect(response.headers.get("x-middleware-request-cookie")).toContain("sb-session=rotated");
    expect(response.headers.get("x-middleware-request-x-nonce")).toBeTruthy();
  });

  it("gives the captive portal its router hand-off form policy", async () => {
    refreshed.cookies = [];
    const response = await proxy(new NextRequest("https://www.example.test/captive-portal?mac=x"));
    const csp = response.headers.get("content-security-policy");
    expect(csp).toContain("form-action 'self' http: https:");
    expect(csp).not.toContain("upgrade-insecure-requests");
  });
});
