"use client";

import type { ReactNode } from "react";
import { Check, Monitor, Moon, PanelLeft, PanelLeftClose, Rows3, Rows4, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@infinity-radius/ui";
import { usePreferences } from "@/components/providers/preferences-provider";
import { ACCENTS, LOCALES, type Accent } from "@/lib/preferences";

/** Swatch colours mirror --accent-strong in app/globals.css. */
const ACCENT_SWATCH: Record<Accent, string> = {
  blue: "#2563eb",
  indigo: "#4f46e5",
  violet: "#7c3aed",
  teal: "#0f766e",
};

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; icon?: ReactNode; lang?: string; hint?: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={cn("grid grid-cols-1 gap-2", options.length > 3 ? "sm:grid-cols-2 lg:grid-cols-4" : "sm:grid-cols-3")}
    >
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
              "flex items-center gap-2.5 rounded-xl border px-4 py-3 text-left text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
              selected
                ? "border-primary bg-primary/10 text-on-surface"
                : "border-outline-variant text-on-surface-variant hover:border-outline",
            )}
          >
            {option.icon}
            <span className="flex flex-col">
              <span>{option.label}</span>
              {option.hint && <span className="text-on-surface-variant text-xs font-normal">{option.hint}</span>}
            </span>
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
  const { locale, setLocale, theme, setTheme, accent, setAccent, density, setDensity, sidebar, setSidebar } =
    usePreferences();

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
            {
              value: "standard",
              label: t("appearance.standard"),
              hint: t("appearance.standardHint"),
              icon: <PanelLeft size={16} aria-hidden="true" />,
            },
            {
              value: "light",
              label: t("appearance.light"),
              hint: t("appearance.lightHint"),
              icon: <Sun size={16} aria-hidden="true" />,
            },
            {
              value: "dark",
              label: t("appearance.dark"),
              hint: t("appearance.darkHint"),
              icon: <Moon size={16} aria-hidden="true" />,
            },
            {
              value: "system",
              label: t("appearance.system"),
              hint: t("appearance.systemHint"),
              icon: <Monitor size={16} aria-hidden="true" />,
            },
          ]}
        />
      </Section>

      <Section title={t("accent.title")} description={t("accent.description")}>
        <div role="radiogroup" aria-label={t("accent.title")} className="flex flex-wrap gap-3">
          {ACCENTS.map((value) => {
            const selected = value === accent;
            return (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => setAccent(value)}
                className={cn(
                  "flex items-center gap-2 rounded-xl border px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                  selected ? "border-primary bg-primary/10 text-on-surface" : "border-outline-variant text-on-surface-variant hover:border-outline",
                )}
              >
                <span
                  className="flex h-5 w-5 items-center justify-center rounded-full text-white"
                  style={{ backgroundColor: ACCENT_SWATCH[value] }}
                  aria-hidden="true"
                >
                  {selected && <Check size={12} />}
                </span>
                {t(`accent.${value}`)}
              </button>
            );
          })}
        </div>
      </Section>

      <Section title={t("density.title")} description={t("density.description")}>
        <Choice
          label={t("density.title")}
          value={density}
          onChange={setDensity}
          options={[
            { value: "comfortable", label: t("density.comfortable"), icon: <Rows3 size={16} aria-hidden="true" /> },
            { value: "compact", label: t("density.compact"), icon: <Rows4 size={16} aria-hidden="true" /> },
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
