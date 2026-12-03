/**
 * User interface preferences: language, theme, accent, density and sidebar.
 *
 * Stored in plain cookies so the server can render the right language and
 * appearance on the very first byte (no flash, no hydration mismatch), and
 * mirrored into the signed-in user's Supabase `user_metadata` so they
 * follow the user to other devices. None of these values is sensitive and
 * none ever influences authorization — the API derives tenant and role
 * from the database, never from these.
 */

export const LOCALES = ["en", "sw"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

/**
 * standard — dark navigation + light workspace (the default)
 * light    — light navigation + light workspace
 * dark     — dark navigation + dark workspace
 * system   — standard or dark, following the device
 */
export const THEME_PREFERENCES = ["standard", "light", "dark", "system"] as const;
export type ThemePreference = (typeof THEME_PREFERENCES)[number];
/** The workspace (content area) tone. */
export type ResolvedTheme = "light" | "dark";
/** The navigation (sidebar) tone. */
export type NavTone = "light" | "dark";
export const DEFAULT_THEME: ThemePreference = "standard";

export const ACCENTS = ["blue", "indigo", "violet", "teal"] as const;
export type Accent = (typeof ACCENTS)[number];
/** Infinity Blue. */
export const DEFAULT_ACCENT: Accent = "blue";

export const DENSITIES = ["comfortable", "compact"] as const;
export type Density = (typeof DENSITIES)[number];
export const DEFAULT_DENSITY: Density = "comfortable";

export type SidebarMode = "expanded" | "compact";

export const LOCALE_COOKIE = "ib-locale";
export const THEME_COOKIE = "ib-theme";
export const ACCENT_COOKIE = "ib-accent";
export const DENSITY_COOKIE = "ib-density";
export const SIDEBAR_COOKIE = "ib-sidebar";

/** Keys in Supabase user_metadata — prefixed so they never collide with profile fields. */
export const ACCOUNT_LOCALE_KEY = "ib_locale";
export const ACCOUNT_THEME_KEY = "ib_theme";
export const ACCOUNT_ACCENT_KEY = "ib_accent";
export const ACCOUNT_DENSITY_KEY = "ib_density";
export const ACCOUNT_SIDEBAR_KEY = "ib_sidebar";
export type AccountPreferenceKey =
  | typeof ACCOUNT_LOCALE_KEY
  | typeof ACCOUNT_THEME_KEY
  | typeof ACCOUNT_ACCENT_KEY
  | typeof ACCOUNT_DENSITY_KEY
  | typeof ACCOUNT_SIDEBAR_KEY;

function oneOf<T extends string>(values: readonly T[], value: string | null | undefined, fallback: T): T {
  return (values as readonly string[]).includes(value ?? "") ? (value as T) : fallback;
}

export function resolveLocale(value: string | null | undefined): Locale {
  return oneOf(LOCALES, value, DEFAULT_LOCALE);
}

export function resolveThemePreference(value: string | null | undefined): ThemePreference {
  return oneOf(THEME_PREFERENCES, value, DEFAULT_THEME);
}

export function resolveAccent(value: string | null | undefined): Accent {
  return oneOf(ACCENTS, value, DEFAULT_ACCENT);
}

export function resolveDensity(value: string | null | undefined): Density {
  return oneOf(DENSITIES, value, DEFAULT_DENSITY);
}

export function resolveSidebarMode(value: string | null | undefined): SidebarMode {
  return value === "compact" ? "compact" : "expanded";
}

/** Workspace and navigation tones for a theme preference. */
export function resolveAppearance(
  theme: ThemePreference,
  systemPrefersDark: boolean,
): { workspace: ResolvedTheme; nav: NavTone } {
  switch (theme) {
    case "light":
      return { workspace: "light", nav: "light" };
    case "dark":
      return { workspace: "dark", nav: "dark" };
    case "system":
      return { workspace: systemPrefersDark ? "dark" : "light", nav: "dark" };
    default:
      return { workspace: "light", nav: "dark" };
  }
}

/** Client only. One year, whole site, never sent cross-site. */
export function writePreferenceCookie(name: string, value: string): void {
  const secure = typeof location !== "undefined" && location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${name}=${encodeURIComponent(value)}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
}
