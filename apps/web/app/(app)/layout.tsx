import { cookies, headers } from "next/headers";
import { NextIntlClientProvider } from "next-intl";
import { getMessages } from "next-intl/server";
import { PreferencesProvider, SYSTEM_THEME_SCRIPT, ThemeRoot } from "@/components/providers/preferences-provider";
import {
  ACCENT_COOKIE,
  DENSITY_COOKIE,
  LOCALE_COOKIE,
  SIDEBAR_COOKIE,
  THEME_COOKIE,
  resolveAccent,
  resolveDensity,
  resolveLocale,
  resolveSidebarMode,
  resolveThemePreference,
} from "@/lib/preferences";

/**
 * Everything users sign into — dashboard, Super Admin, sign-in, password
 * reset, account status — shares this layout: language (next-intl, from
 * cookie) and theme/sidebar preferences, rendered on the server so the
 * first paint is already correct. The public marketing site is outside
 * this group (it has no preference cookies).
 */
export default async function AppGroupLayout({ children }: { children: React.ReactNode }) {
  const store = await cookies();
  const locale = resolveLocale(store.get(LOCALE_COOKIE)?.value);
  const theme = resolveThemePreference(store.get(THEME_COOKIE)?.value);
  const sidebar = resolveSidebarMode(store.get(SIDEBAR_COOKIE)?.value);
  const accent = resolveAccent(store.get(ACCENT_COOKIE)?.value);
  const density = resolveDensity(store.get(DENSITY_COOKIE)?.value);
  const messages = await getMessages();
  // Set by proxy.ts; lets this inline script run under the nonce CSP.
  const nonce = (await headers()).get("x-nonce") ?? undefined;

  return (
    <NextIntlClientProvider locale={locale} messages={messages} timeZone="Africa/Dar_es_Salaam">
      <PreferencesProvider
        initialLocale={locale}
        initialTheme={theme}
        initialAccent={accent}
        initialDensity={density}
        initialSidebar={sidebar}
      >
        <ThemeRoot lang={locale === "sw" ? "sw-TZ" : "en-TZ"}>
          <script nonce={nonce} dangerouslySetInnerHTML={{ __html: SYSTEM_THEME_SCRIPT }} />
          {children}
        </ThemeRoot>
      </PreferencesProvider>
    </NextIntlClientProvider>
  );
}
