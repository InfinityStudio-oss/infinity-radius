import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Default App Router stubs for components rendered outside Next.js. A
// test that needs to assert navigation declares its own vi.mock, which
// takes precedence over this one.
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  usePathname: () => "/dashboard",
  useSearchParams: () => new URLSearchParams(),
}));

// The client env module reads NEXT_PUBLIC_* at import time; tests never
// talk to a real backend, so a placeholder base URL is enough and makes it
// obvious in any accidental network attempt that it came from a test.
process.env.NEXT_PUBLIC_API_BASE_URL ??= "http://api.test.invalid";
process.env.NEXT_PUBLIC_SUPABASE_URL ??= "http://supabase.test.invalid";
process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ??= "test-anon-key-not-a-real-credential";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

// jsdom has no matchMedia; the theme provider reads it for "System". A
// plain function (not vi.fn) so restoreAllMocks never strips it.
if (typeof window !== "undefined" && !window.matchMedia) {
  window.matchMedia = (query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList;
}
