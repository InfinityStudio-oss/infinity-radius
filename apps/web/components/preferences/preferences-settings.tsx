"use client";

import type { ReactNode } from "react";
import { Monitor, Moon, PanelLeft, PanelLeftClose, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { usePreferences } from "@/components/providers/preferences-provider";
import { LOCALES } from "@/lib/preferences";

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; icon?: ReactNode; lang?: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            lang={option.lang}
            onClick={() => onChange(option.value)}
            className={cn(
              "flex items-center gap-2.5 rounded-xl border px-4 py-3 text-left text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500",
              selected
                ? "border-tertiary bg-tertiary/10 text-on-surface"
                : "border-outline-variant text-on-surface-variant hover:border-outline",
            )}
          >
            {option.icon}
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

function Section({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <section className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-5">
      <h2 className="text-on-surface font-semibold">{title}</h2>
      <p className="text-on-surface-variant mb-4 mt-1 text-sm">{description}</p>
      {children}
    </section>
  );
}

/** Language, theme and sidebar preferences — applied instantly, saved per account. */
export function PreferencesSettings() {
  const t = useTranslations("settings");
  const { locale, setLocale, theme, setTheme, sidebar, setSidebar } = usePreferences();

  return (
    <div className="flex flex-col gap-4">
      <Section title={t("language.title")} description={t("language.description")}>
        <Choice
          label={t("language.title")}
          value={locale}
          onChange={setLocale}
          options={LOCALES.map((code) => ({ value: code, label: t(`language.${code}`), lang: code }))}
        />
      </Section>

      <Section title={t("appearance.title")} description={t("appearance.description")}>
        <Choice
          label={t("appearance.title")}
          value={theme}
          onChange={setTheme}
          options={[
            { value: "light", label: t("appearance.light"), icon: <Sun size={16} aria-hidden="true" /> },
            { value: "dark", label: t("appearance.dark"), icon: <Moon size={16} aria-hidden="true" /> },
            { value: "system", label: t("appearance.system"), icon: <Monitor size={16} aria-hidden="true" /> },
          ]}
        />
      </Section>

      <Section title={t("sidebar.title")} description={t("sidebar.description")}>
        <Choice
          label={t("sidebar.title")}
          value={sidebar}
          onChange={setSidebar}
          options={[
            { value: "expanded", label: t("sidebar.expanded"), icon: <PanelLeft size={16} aria-hidden="true" /> },
            { value: "compact", label: t("sidebar.compact"), icon: <PanelLeftClose size={16} aria-hidden="true" /> },
          ]}
        />
      </Section>

      <p className="text-on-surface-variant text-xs">{t("savedNote")}</p>
    </div>
  );
}
