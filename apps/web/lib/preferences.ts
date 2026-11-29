/**
 * User interface preferences: language, theme and sidebar density.
 *
 * Stored in plain cookies so the server can render the right language and
 * theme on the very first byte (no flash, no hydration mismatch), and
 * mirrored into the signed-in user's Supabase `user_metadata` so they
 * follow the user to other devices. None of these values is sensitive and
 * none ever influences authorization — the API derives tenant and role
 * from the database, never from these.
 */

export const LOCALES = ["en", "sw"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

export const THEME_PREFERENCES = ["light", "dark", "system"] as const;
export type ThemePreference = (typeof THEME_PREFERENCES)[number];
export type ResolvedTheme = "light" | "dark";
export const DEFAULT_THEME: ThemePreference = "light";

export type SidebarMode = "expanded" | "compact";

export const LOCALE_COOKIE = "ib-locale";
export const THEME_COOKIE = "ib-theme";
export const SIDEBAR_COOKIE = "ib-sidebar";

/** Keys in Supabase user_metadata — prefixed so they never collide with profile fields. */
export const ACCOUNT_LOCALE_KEY = "ib_locale";
export const ACCOUNT_THEME_KEY = "ib_theme";

export function resolveLocale(value: string | null | undefined): Locale {
  return (LOCALES as readonly string[]).includes(value ?? "") ? (value as Locale) : DEFAULT_LOCALE;
}

export function resolveThemePreference(value: string | null | undefined): ThemePreference {
  return (THEME_PREFERENCES as readonly string[]).includes(value ?? "")
    ? (value as ThemePreference)
    : DEFAULT_THEME;
}

export function resolveSidebarMode(value: string | null | undefined): SidebarMode {
  return value === "compact" ? "compact" : "expanded";
}

/** Client only. One year, whole site, never sent cross-site. */
export function writePreferenceCookie(name: string, value: string): void {
  const secure = typeof location !== "undefined" && location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${name}=${encodeURIComponent(value)}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
}
