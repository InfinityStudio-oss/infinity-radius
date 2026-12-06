import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { clientEnv } from "@/lib/env";
import { buildContentSecurityPolicy, createNonce } from "@/lib/security-headers";

const CSP_HEADER = "Content-Security-Policy";

/**
 * Per request: sets the nonce-based Content-Security-Policy (Next.js reads
 * the nonce from the request's CSP header and stamps it on its own
 * scripts) and refreshes the Supabase auth session cookie.
 */
export async function proxy(request: NextRequest) {
  const nonce = createNonce();
  const csp = buildContentSecurityPolicy({
    nonce,
    pathname: request.nextUrl.pathname,
    apiBaseUrl: clientEnv.NEXT_PUBLIC_API_BASE_URL,
    supabaseUrl: clientEnv.NEXT_PUBLIC_SUPABASE_URL,
    isDev: process.env.NODE_ENV === "development",
  });

  // Rebuilt after Supabase rewrites cookies, so the request headers always
  // carry both the latest cookies and the CSP/nonce.
  const nextResponse = () => {
    const headers = new Headers(request.headers);
    headers.set("x-nonce", nonce);
    headers.set(CSP_HEADER, csp);
    const response = NextResponse.next({ request: { headers } });
    response.headers.set(CSP_HEADER, csp);
    return response;
  };

  let response = nextResponse();

  const supabase = createServerClient(
    clientEnv.NEXT_PUBLIC_SUPABASE_URL,
    clientEnv.NEXT_PUBLIC_SUPABASE_ANON_KEY,
    {
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(cookiesToSet) {
          for (const { name, value } of cookiesToSet) {
            request.cookies.set(name, value);
          }
          response = nextResponse();
          for (const { name, value, options } of cookiesToSet) {
            response.cookies.set(name, value, options);
          }
        },
      },
    },
  );

  await supabase.auth.getUser();

  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)"],
};
