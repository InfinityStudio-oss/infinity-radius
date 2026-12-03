"use client";

import { createContext, useCallback, useContext, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { saveAccountPreference } from "@/lib/account-preferences";
import {
  ACCENT_COOKIE,
  ACCOUNT_ACCENT_KEY,
  ACCOUNT_DENSITY_KEY,
  ACCOUNT_LOCALE_KEY,
  ACCOUNT_SIDEBAR_KEY,
  ACCOUNT_THEME_KEY,
  DENSITY_COOKIE,
  LOCALE_COOKIE,
  SIDEBAR_COOKIE,
  THEME_COOKIE,
  resolveAppearance,
  writePreferenceCookie,
  type Accent,
  type Density,
  type Locale,
  type NavTone,
  type ResolvedTheme,
  type SidebarMode,
  type ThemePreference,
} from "@/lib/preferences";

interface PreferencesValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  theme: ThemePreference;
  /** Workspace tone. */
  resolvedTheme: ResolvedTheme;
  navTone: NavTone;
  setTheme: (theme: ThemePreference) => void;
  accent: Accent;
  setAccent: (accent: Accent) => void;
  density: Density;
  setDensity: (density: Density) => void;
  sidebar: SidebarMode;
  setSidebar: (mode: SidebarMode) => void;
}

const PreferencesContext = createContext<PreferencesValue | null>(null);

const DARK_QUERY = "(prefers-color-scheme: dark)";

function subscribeSystemTheme(onChange: () => void): () => void {
  const media = window.matchMedia(DARK_QUERY);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

function systemPrefersDark(): boolean {
  return window.matchMedia(DARK_QUERY).matches;
}

/**
 * Sets the workspace tone before first paint when the preference is
 * "system", so the page never flashes the wrong theme. Rendered by the
 * (app) layout as the first child of the theme root. ("system" always
 * keeps the dark navigation, so only data-theme needs correcting.)
 */
export const SYSTEM_THEME_SCRIPT =
  "(function(){var r=document.currentScript&&document.currentScript.parentElement;" +
  "if(r&&r.getAttribute('data-theme-preference')==='system'){" +
  "r.setAttribute('data-theme',window.matchMedia('" +
  DARK_QUERY +
  "').matches?'dark':'light');}})();";

export function PreferencesProvider({
  initialLocale,
  initialTheme,
  initialAccent = "blue",
  initialDensity = "comfortable",
  initialSidebar,
  children,
}: {
  initialLocale: Locale;
  initialTheme: ThemePreference;
  initialAccent?: Accent;
  initialDensity?: Density;
  initialSidebar: SidebarMode;
  children: ReactNode;
}) {
  const router = useRouter();
  const [theme, setThemeState] = useState<ThemePreference>(initialTheme);
  const [accent, setAccentState] = useState<Accent>(initialAccent);
  const [density, setDensityState] = useState<Density>(initialDensity);
  const [sidebar, setSidebarState] = useState<SidebarMode>(initialSidebar);
  // Server snapshot: light (the script above corrects "system" pre-paint;
  // suppressHydrationWarning on the root covers that one attribute).
  const prefersDark = useSyncExternalStore(subscribeSystemTheme, systemPrefersDark, () => false);
  const { workspace: resolvedTheme, nav: navTone } = resolveAppearance(theme, prefersDark);

  const setTheme = useCallback((next: ThemePreference) => {
    setThemeState(next);
    writePreferenceCookie(THEME_COOKIE, next);
    void saveAccountPreference(ACCOUNT_THEME_KEY, next);
  }, []);

  const setAccent = useCallback((next: Accent) => {
    setAccentState(next);
    writePreferenceCookie(ACCENT_COOKIE, next);
    void saveAccountPreference(ACCOUNT_ACCENT_KEY, next);
  }, []);

  const setDensity = useCallback((next: Density) => {
    setDensityState(next);
    writePreferenceCookie(DENSITY_COOKIE, next);
    void saveAccountPreference(ACCOUNT_DENSITY_KEY, next);
  }, []);

  const setLocale = useCallback(
    (next: Locale) => {
      if (next === initialLocale) return;
      writePreferenceCookie(LOCALE_COOKIE, next);
      void saveAccountPreference(ACCOUNT_LOCALE_KEY, next);
      // Re-renders server components with the new messages; no reload, no sign-out.
      router.refresh();
    },
    [initialLocale, router],
  );

  const setSidebar = useCallback((mode: SidebarMode) => {
    setSidebarState(mode);
    writePreferenceCookie(SIDEBAR_COOKIE, mode);
    void saveAccountPreference(ACCOUNT_SIDEBAR_KEY, mode);
  }, []);

  const value = useMemo<PreferencesValue>(
    () => ({
      locale: initialLocale,
      setLocale,
      theme,
      resolvedTheme,
      navTone,
      setTheme,
      accent,
      setAccent,
      density,
      setDensity,
      sidebar,
      setSidebar,
    }),
    [initialLocale, setLocale, theme, resolvedTheme, navTone, setTheme, accent, setAccent, density, setDensity, sidebar, setSidebar],
  );

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
}

export function usePreferences(): PreferencesValue {
  const value = useContext(PreferencesContext);
  if (!value) throw new Error("usePreferences must be used inside PreferencesProvider");
  return value;
}

/** The element carrying the appearance attributes for everything inside the (app) group. */
export function ThemeRoot({ lang, children }: { lang: string; children: ReactNode }) {
  const { theme, resolvedTheme, navTone, accent, density } = usePreferences();
  return (
    <div
      data-theme={resolvedTheme}
      data-theme-preference={theme}
      data-nav={navTone}
      data-accent={accent}
      data-density={density}
      lang={lang}
      className="contents"
      suppressHydrationWarning
    >
      {children}
    </div>
  );
}
