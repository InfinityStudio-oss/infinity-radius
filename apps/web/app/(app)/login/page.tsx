"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Eye, EyeOff, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { AUTH_BUTTON, AUTH_FOCUS, AUTH_INPUT, AUTH_LABEL, AUTH_LINK, AuthFrame } from "@/components/auth/auth-frame";
import { LoginBrandPanel } from "@/components/auth/login-brand-panel";
import { createClient } from "@/lib/supabase/client";
import { apiFetch, ApiClientError } from "@/lib/api-client";
import type { ApiEnvelope, CurrentUserRead } from "@/lib/api-types";
import { applyAccountPreferences } from "@/lib/account-preferences";
import { recordSignInPreference } from "@/lib/session-persistence";

const ACCOUNT_STATUS_REDIRECTS: Record<string, string> = {
  PENDING_VERIFICATION: "/account/pending-review",
  MORE_INFORMATION_REQUIRED: "/account/action-required",
  REJECTED: "/account/rejected",
  SUSPENDED: "/account/suspended",
};

export default function LoginPage() {
  const t = useTranslations("auth");
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [remember, setRemember] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function friendlySignInError(message: string): string {
    const lower = message.toLowerCase();
    if (lower.includes("invalid login credentials")) return t("errors.invalidCredentials");
    if (lower.includes("email not confirmed")) return t("errors.emailNotConfirmed");
    return message;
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
    // The account's saved language/theme follow the user to this device.
    applyAccountPreferences(signInData.user?.user_metadata);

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
      setError(viewError instanceof ApiClientError ? viewError.message : t("errors.accountLoad"));
      return;
    }

    router.refresh();
  }

  return (
    <AuthFrame aside={<LoginBrandPanel />}>
      <h1 className="text-on-surface text-2xl font-semibold tracking-tight">{t("welcomeBack")}</h1>
      <p className="text-on-surface-variant mt-1.5 text-sm">{t("subtitle")}</p>

      <form onSubmit={handleSubmit} className="mt-8 flex flex-col gap-5">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email" className={AUTH_LABEL}>
            {t("email")}
          </label>
          <input
            id="email"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={AUTH_INPUT}
            placeholder="you@company.co.tz"
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between">
            <label htmlFor="password" className={AUTH_LABEL}>
              {t("password")}
            </label>
            <Link href="/forgot-password" className={cn("text-sm", AUTH_LINK)}>
              {t("forgotPassword")}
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
              className={cn(AUTH_INPUT, "pr-11")}
              placeholder="••••••••"
            />
            <button
              type="button"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? t("hidePassword") : t("showPassword")}
              aria-pressed={showPassword}
              aria-controls="password"
              className={cn(
                "text-on-surface-variant absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-lg",
                AUTH_FOCUS,
              )}
            >
              {showPassword ? <EyeOff size={18} aria-hidden="true" /> : <Eye size={18} aria-hidden="true" />}
            </button>
          </div>
        </div>

        <label htmlFor="remember" className={cn("flex cursor-pointer items-center gap-2.5 text-sm", "text-on-surface")}>
          <input
            id="remember"
            type="checkbox"
            checked={remember}
            onChange={(e) => setRemember(e.target.checked)}
            className="h-4 w-4 rounded border-slate-500 accent-cyan-500"
          />
          {t("rememberMe")}
        </label>

        {error && (
          <p role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400">
            {error}
          </p>
        )}

        <button type="submit" disabled={submitting} className={AUTH_BUTTON}>
          {submitting ? (
            <>
              <Loader2 size={16} className="animate-spin" aria-hidden="true" />
              {t("signingIn")}
            </>
          ) : (
            t("signIn")
          )}
        </button>
      </form>

      <p className="border-outline-variant text-on-surface-variant mt-6 border-t pt-5 text-center text-sm">
        {t("newHere")}{" "}
        <Link href="/get-started" className={AUTH_LINK}>
          {t("createAccount")}
        </Link>
      </p>
    </AuthFrame>
  );
}
