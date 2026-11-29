"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { LifeBuoy, Lock } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { PublicLogo } from "@/components/public/public-logo";
import { LanguageSwitch, ThemeToggle } from "@/components/preferences/preference-controls";
import { usePreferences } from "@/components/providers/preferences-provider";

export const AUTH_FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500";
export const AUTH_INPUT =
  "border-outline bg-surface text-on-surface placeholder:text-on-surface-variant/60 w-full rounded-lg border px-3.5 py-2.5 text-sm " +
  AUTH_FOCUS;
export const AUTH_LABEL = "text-on-surface text-sm font-medium";
export const AUTH_LINK = "text-tertiary rounded font-medium hover:underline " + AUTH_FOCUS;
export const AUTH_BUTTON =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-blue-600 to-cyan-500 px-4 py-3 text-sm font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:from-blue-500 hover:to-cyan-400 disabled:cursor-wait disabled:opacity-70 " +
  AUTH_FOCUS;

/**
 * Shared frame for sign-in, forgot-password and reset-password: brand
 * header, Help, EN | SW, light/dark, and the card area. Wrapped in the
 * workspace token scope so every color follows the selected theme.
 */
export function AuthFrame({ aside, children }: { aside?: ReactNode; children: ReactNode }) {
  const t = useTranslations("auth");
  const { resolvedTheme } = usePreferences();

  return (
    <div className="tenant-light bg-surface flex min-h-screen">
      {aside}
      <main className="flex flex-1 flex-col px-4 py-6 sm:px-8 lg:px-12">
        <div className="flex items-center justify-between gap-3">
          <Link href="/" className={cn("rounded-md", aside && "lg:invisible", AUTH_FOCUS)} aria-label={t("home")}>
            <PublicLogo variant="full" tone={resolvedTheme === "dark" ? "light" : "default"} priority className="h-9" />
          </Link>
          <div className="flex items-center gap-1.5">
            <Link
              href="/support"
              className={cn(
                "text-on-surface-variant hover:text-on-surface inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-sm",
                AUTH_FOCUS,
              )}
            >
              <LifeBuoy size={16} aria-hidden="true" />
              <span className="hidden sm:inline">{t("help")}</span>
            </Link>
            <LanguageSwitch />
            <ThemeToggle />
          </div>
        </div>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className="bg-surface-container-low border-outline-variant w-full max-w-md rounded-2xl border p-7 shadow-xl sm:p-9">
            {children}
          </div>
        </div>

        <p className="text-on-surface-variant flex items-center justify-center gap-1.5 text-xs">
          <Lock size={13} aria-hidden="true" />
          {t("secure")}
        </p>
      </main>
    </div>
  );
}
