import type { ReactElement, ReactNode } from "react";
import { render, type RenderOptions } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { PreferencesProvider } from "@/components/providers/preferences-provider";
import { messagesFor } from "@/i18n/messages";
import type { Locale, SidebarMode, ThemePreference } from "@/lib/preferences";

interface ProviderOptions {
  locale?: Locale;
  theme?: ThemePreference;
  sidebar?: SidebarMode;
}

/** Renders inside the same providers as the (app) layout. Tests that use
 * it must mock next/navigation (PreferencesProvider uses the router). */
export function renderWithProviders(
  ui: ReactElement,
  { locale = "en", theme = "standard", sidebar = "expanded", ...options }: ProviderOptions & RenderOptions = {},
) {
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <NextIntlClientProvider locale={locale} messages={messagesFor(locale)} timeZone="Africa/Dar_es_Salaam">
        <PreferencesProvider initialLocale={locale} initialTheme={theme} initialSidebar={sidebar}>
          {children}
        </PreferencesProvider>
      </NextIntlClientProvider>
    );
  }
  return render(ui, { wrapper: Wrapper, ...options });
}
