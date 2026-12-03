"use client";

import { createClient } from "@/lib/supabase/client";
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
  resolveAccent,
  resolveDensity,
  resolveLocale,
  resolveSidebarMode,
  resolveThemePreference,
  writePreferenceCookie,
  type AccountPreferenceKey,
} from "@/lib/preferences";

/**
 * Best-effort: saves a preference on the signed-in account so it follows
 * the user across devices. Failure (signed out, offline) is ignored — the
 * cookie already applied the choice on this device.
 */
export async function saveAccountPreference(key: AccountPreferenceKey, value: string) {
  try {
    const supabase = createClient();
    const { data } = await supabase.auth.getSession();
    if (!data.session) return;
    await supabase.auth.updateUser({ data: { [key]: value } });
  } catch {
    // ignore — cookie remains the source for this device
  }
}

const ADOPT: { key: AccountPreferenceKey; cookie: string; resolve: (v: string) => string }[] = [
  { key: ACCOUNT_LOCALE_KEY, cookie: LOCALE_COOKIE, resolve: resolveLocale },
  { key: ACCOUNT_THEME_KEY, cookie: THEME_COOKIE, resolve: resolveThemePreference },
  { key: ACCOUNT_ACCENT_KEY, cookie: ACCENT_COOKIE, resolve: resolveAccent },
  { key: ACCOUNT_DENSITY_KEY, cookie: DENSITY_COOKIE, resolve: resolveDensity },
  { key: ACCOUNT_SIDEBAR_KEY, cookie: SIDEBAR_COOKIE, resolve: resolveSidebarMode },
];

/**
 * After sign-in: adopt the account's saved appearance and language on this
 * device. Returns true when a cookie changed, so the caller can refresh.
 */
export function applyAccountPreferences(metadata: Record<string, unknown> | null | undefined): boolean {
  if (!metadata) return false;
  let changed = false;
  for (const { key, cookie, resolve } of ADOPT) {
    const value = metadata[key];
    if (typeof value === "string") {
      writePreferenceCookie(cookie, resolve(value));
      changed = true;
    }
  }
  return changed;
}
