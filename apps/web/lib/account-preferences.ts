"use client";

import { createClient } from "@/lib/supabase/client";
import {
  ACCOUNT_LOCALE_KEY,
  ACCOUNT_THEME_KEY,
  LOCALE_COOKIE,
  THEME_COOKIE,
  resolveLocale,
  resolveThemePreference,
  writePreferenceCookie,
} from "@/lib/preferences";

/**
 * Best-effort: saves a preference on the signed-in account so it follows
 * the user across devices. Failure (signed out, offline) is ignored — the
 * cookie already applied the choice on this device.
 */
export async function saveAccountPreference(key: typeof ACCOUNT_LOCALE_KEY | typeof ACCOUNT_THEME_KEY, value: string) {
  try {
    const supabase = createClient();
    const { data } = await supabase.auth.getSession();
    if (!data.session) return;
    await supabase.auth.updateUser({ data: { [key]: value } });
  } catch {
    // ignore — cookie remains the source for this device
  }
}

/**
 * After sign-in: adopt the account's saved language/theme on this device.
 * Returns true when a cookie changed, so the caller can refresh.
 */
export function applyAccountPreferences(metadata: Record<string, unknown> | null | undefined): boolean {
  if (!metadata) return false;
  let changed = false;
  const locale = metadata[ACCOUNT_LOCALE_KEY];
  if (typeof locale === "string") {
    writePreferenceCookie(LOCALE_COOKIE, resolveLocale(locale));
    changed = true;
  }
  const theme = metadata[ACCOUNT_THEME_KEY];
  if (typeof theme === "string") {
    writePreferenceCookie(THEME_COOKIE, resolveThemePreference(theme));
    changed = true;
  }
  return changed;
}
