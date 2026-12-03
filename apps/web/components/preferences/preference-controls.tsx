"use client";

import { Moon, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { usePreferences } from "@/components/providers/preferences-provider";
import { LOCALES } from "@/lib/preferences";

const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary";

/** Compact EN | SW segmented control. Switches instantly, no sign-out. */
export function LanguageSwitch({ className }: { className?: string }) {
  const t = useTranslations("topbar");
  const { locale, setLocale } = usePreferences();
  return (
    <div
      role="radiogroup"
      aria-label={t("language")}
      className={cn("border-outline-variant inline-flex rounded-lg border p-0.5 text-xs font-semibold", className)}
    >
      {LOCALES.map((code) => {
        const selected = code === locale;
        return (
          <button
            key={code}
            type="button"
            role="radio"
            aria-checked={selected}
            lang={code}
            onClick={() => setLocale(code)}
            className={cn(
              "rounded-md px-2 py-1 uppercase transition-colors",
              FOCUS,
              selected ? "bg-primary text-on-primary" : "text-on-surface-variant hover:text-on-surface",
            )}
          >
            {code}
          </button>
        );
      })}
    </div>
  );
}

/** Sun/moon toggle between light and dark (System lives in Settings). */
export function ThemeToggle({ className }: { className?: string }) {
  const t = useTranslations("topbar");
  const { resolvedTheme, setTheme } = usePreferences();
  const dark = resolvedTheme === "dark";
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? "standard" : "dark")}
      aria-label={dark ? t("switchToLight") : t("switchToDark")}
      title={dark ? t("switchToLight") : t("switchToDark")}
      className={cn(
        "text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface rounded-lg p-2 transition-colors",
        FOCUS,
        className,
      )}
    >
      {dark ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
    </button>
  );
}
