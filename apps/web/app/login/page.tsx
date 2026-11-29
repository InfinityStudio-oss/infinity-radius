"use client";

import { useState, useSyncExternalStore, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Eye, EyeOff, LifeBuoy, Loader2, Lock, Moon, Sun } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import { LoginBrandPanel } from "@/components/auth/login-brand-panel";
import { PublicLogo } from "@/components/public/public-logo";
import { createClient } from "@/lib/supabase/client";
import { apiFetch, ApiClientError } from "@/lib/api-client";
import type { ApiEnvelope, CurrentUserRead } from "@/lib/api-types";
import { recordSignInPreference } from "@/lib/session-persistence";

const ACCOUNT_STATUS_REDIRECTS: Record<string, string> = {
  PENDING_VERIFICATION: "/account/pending-review",
  MORE_INFORMATION_REQUIRED: "/account/action-required",
  REJECTED: "/account/rejected",
  SUSPENDED: "/account/suspended",
};

type LoginTheme = "dark" | "light";
const THEME_KEY = "ib.login.theme";

const THEMES: Record<
  LoginTheme,
  { page: string; card: string; title: string; muted: string; label: string; input: string; link: string; divider: string }
> = {
  dark: {
    page: "bg-[#0b1120]",
    card: "border-slate-800 bg-slate-900/70",
    title: "text-white",
    muted: "text-slate-400",
    label: "text-slate-200",
    input: "border-slate-700 bg-slate-950/60 text-white placeholder:text-slate-500",
    link: "text-cyan-300 hover:text-cyan-200",
    divider: "border-slate-800",
  },
  light: {
    page: "bg-slate-50",
    card: "border-slate-200 bg-white",
    title: "text-slate-900",
    muted: "text-slate-600",
    label: "text-slate-700",
    input: "border-slate-300 bg-white text-slate-900 placeholder:text-slate-400",
    link: "text-blue-700 hover:text-blue-800",
    divider: "border-slate-200",
  },
};

// Sign-in screen theme, persisted per browser. Read through
// useSyncExternalStore so the server render (always dark) and the first
// client render agree, then the saved choice applies without a mismatch.
let memoryTheme: LoginTheme | null = null;
const themeListeners = new Set<() => void>();

function readTheme(): LoginTheme {
  if (memoryTheme) return memoryTheme;
  try {
    return localStorage.getItem(THEME_KEY) === "light" ? "light" : "dark";
  } catch {
    return "dark";
  }
}

function subscribeTheme(listener: () => void): () => void {
  themeListeners.add(listener);
  return () => themeListeners.delete(listener);
}

function writeTheme(next: LoginTheme): void {
  memoryTheme = next;
  try {
    localStorage.setItem(THEME_KEY, next);
  } catch {
    // Storage unavailable: the in-memory choice still applies this visit.
  }
  themeListeners.forEach((listener) => listener());
}

function friendlySignInError(message: string): string {
  const lower = message.toLowerCase();
  if (lower.includes("invalid login credentials")) return "Incorrect email or password.";
  if (lower.includes("email not confirmed")) {
    return "Please verify your email address first. Check your inbox for the verification link.";
  }
  return message;
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const theme = useSyncExternalStore(subscribeTheme, readTheme, (): LoginTheme => "dark");

  function toggleTheme() {
    writeTheme(theme === "dark" ? "light" : "dark");
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    const supabase = createClient();
    const { data: signInData, error: signInError } = await supabase.auth.signInWithPassword({
      email,
      password,
    });

    if (signInError) {
      setSubmitting(false);
      setError(friendlySignInError(signInError.message));
      return;
    }

    recordSignInPreference(remember);

    // Route by the database-resolved role/tenant state, never guessed —
    // FastAPI enforces the same restrictions independently either way, so
    // a wrong guess here would just be redirected again, not a security gap.
    const accessToken = signInData.session?.access_token ?? null;
    try {
      const envelope = await apiFetch<ApiEnvelope<CurrentUserRead>>("/api/v1/auth/me", {
        accessToken,
      });
      const view = envelope.data;

      const accountRedirect = view.tenant_status
        ? ACCOUNT_STATUS_REDIRECTS[view.tenant_status]
        : undefined;

      if (view.roles.includes("SUPER_ADMIN")) {
        router.push("/super-admin");
      } else if (view.tenant_status === "ACTIVE") {
        router.push("/dashboard");
      } else if (accountRedirect) {
        router.push(accountRedirect);
      } else {
        router.push("/dashboard");
      }
    } catch (viewError) {
      setSubmitting(false);
      setError(
        viewError instanceof ApiClientError
          ? viewError.message
          : "Signed in, but couldn't load your account. Please try again.",
      );
      return;
    }

    router.refresh();
  }

  const t = THEMES[theme];
  const focusRing =
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-0";

  return (
    <div className={cn("flex min-h-screen", t.page)}>
      <LoginBrandPanel />

      <main className="flex flex-1 flex-col px-4 py-6 sm:px-8 lg:px-12">
        <div className="flex items-center justify-between">
          <Link href="/" className={cn("rounded-md lg:invisible", focusRing)} aria-label="Infinity Billing home">
            <PublicLogo variant="full" tone={theme === "dark" ? "light" : "default"} priority className="h-9" />
          </Link>
          <div className="flex items-center gap-1">
            <Link
              href="/support"
              className={cn("inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm", t.muted, focusRing)}
            >
              <LifeBuoy size={16} aria-hidden="true" />
              Help
            </Link>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
              className={cn("rounded-md p-2", t.muted, focusRing)}
            >
              {theme === "dark" ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
            </button>
          </div>
        </div>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className={cn("w-full max-w-md rounded-2xl border p-7 shadow-xl sm:p-9", t.card)}>
            <h1 className={cn("text-2xl font-semibold tracking-tight", t.title)}>Welcome back</h1>
            <p className={cn("mt-1.5 text-sm", t.muted)}>Sign in to manage your Infinity Billing workspace.</p>

            <form onSubmit={handleSubmit} className="mt-8 flex flex-col gap-5">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="email" className={cn("text-sm font-medium", t.label)}>
                  Email
                </label>
                <input
                  id="email"
                  type="email"
                  required
                  autoComplete="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className={cn("rounded-lg border px-3.5 py-2.5 text-sm", t.input, focusRing)}
                  placeholder="you@company.co.tz"
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <div className="flex items-center justify-between">
                  <label htmlFor="password" className={cn("text-sm font-medium", t.label)}>
                    Password
                  </label>
                  <Link href="/forgot-password" className={cn("rounded text-sm font-medium", t.link, focusRing)}>
                    Forgot password?
                  </Link>
                </div>
                <div className="relative">
                  <input
                    id="password"
                    type={showPassword ? "text" : "password"}
                    required
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className={cn("w-full rounded-lg border py-2.5 pl-3.5 pr-11 text-sm", t.input, focusRing)}
                    placeholder="••••••••"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    aria-pressed={showPassword}
                    aria-controls="password"
                    className={cn("absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-lg", t.muted, focusRing)}
                  >
                    {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
                  </button>
                </div>
              </div>

              <label htmlFor="remember" className={cn("flex cursor-pointer items-center gap-2.5 text-sm", t.label)}>
                <input
                  id="remember"
                  type="checkbox"
                  checked={remember}
                  onChange={(e) => setRemember(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-500 accent-cyan-500"
                />
                Remember me
              </label>

              {error && (
                <p role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-500">
                  {error}
                </p>
              )}

              <button
                type="submit"
                disabled={submitting}
                className={cn(
                  "inline-flex items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-blue-600 to-cyan-500 px-4 py-3 text-sm font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:from-blue-500 hover:to-cyan-400 disabled:cursor-wait disabled:opacity-70",
                  focusRing,
                )}
              >
                {submitting ? (
                  <>
                    <Loader2 size={16} className="animate-spin" aria-hidden="true" />
                    Signing in…
                  </>
                ) : (
                  "Sign In"
                )}
              </button>
            </form>

            <p className={cn("mt-6 border-t pt-5 text-center text-sm", t.divider, t.muted)}>
              New to Infinity Billing?{" "}
              <Link href="/get-started" className={cn("rounded font-medium", t.link, focusRing)}>
                Create an account
              </Link>
            </p>
          </div>
        </div>

        <p className={cn("flex items-center justify-center gap-1.5 text-xs", t.muted)}>
          <Lock size={13} aria-hidden="true" />
          Secure sign-in over an encrypted connection
        </p>
      </main>
    </div>
  );
}
