"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { AUTH_BUTTON, AUTH_INPUT, AUTH_LABEL, AUTH_LINK, AuthFrame } from "@/components/auth/auth-frame";
import { createClient } from "@/lib/supabase/client";

export default function ResetPasswordPage() {
  const t = useTranslations("auth.reset");
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [sessionReady, setSessionReady] = useState<boolean | null>(null);

  useEffect(() => {
    const supabase = createClient();
    supabase.auth.getSession().then(({ data }) => setSessionReady(data.session !== null));
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (password !== confirmPassword) {
      setError(t("mismatch"));
      return;
    }

    setSubmitting(true);
    const supabase = createClient();
    const { error: updateError } = await supabase.auth.updateUser({ password });
    setSubmitting(false);

    if (updateError) {
      setError(updateError.message);
      return;
    }

    await supabase.auth.signOut();
    router.push("/login");
  }

  return (
    <AuthFrame>
      <h1 className="text-on-surface text-2xl font-semibold tracking-tight">{t("title")}</h1>
      <p className="text-on-surface-variant mt-1.5 text-sm">{t("subtitle")}</p>

      {sessionReady === false ? (
        <div className="mt-6 flex flex-col gap-3">
          <p role="alert" className="text-sm text-red-600 dark:text-red-400">
            {t("invalidLink")}
          </p>
          <Link href="/forgot-password" className={AUTH_LINK}>
            {t("requestNew")}
          </Link>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="mt-8 flex flex-col gap-5">
          <div className="flex flex-col gap-1.5">
            <label htmlFor="password" className={AUTH_LABEL}>
              {t("newPassword")}
            </label>
            <input
              id="password"
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={AUTH_INPUT}
              aria-describedby="password-hint"
            />
            <p id="password-hint" className="text-on-surface-variant text-xs">
              {t("minLength")}
            </p>
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="confirm-password" className={AUTH_LABEL}>
              {t("confirmPassword")}
            </label>
            <input
              id="confirm-password"
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className={AUTH_INPUT}
            />
          </div>

          {error && (
            <p role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-600 dark:text-red-400">
              {error}
            </p>
          )}

          <button type="submit" disabled={submitting || sessionReady === null} className={AUTH_BUTTON}>
            {submitting && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}
            {submitting ? t("updating") : t("update")}
          </button>
        </form>
      )}
    </AuthFrame>
  );
}
