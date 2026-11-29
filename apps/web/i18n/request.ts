import { cookies } from "next/headers";
import { getRequestConfig } from "next-intl/server";
import { messagesFor } from "@/i18n/messages";
import { LOCALE_COOKIE, resolveLocale } from "@/lib/preferences";

/**
 * next-intl without URL-based routing: the language comes from the
 * `ib-locale` cookie (set by the language switch, and restored from the
 * user's account on sign-in), so no page URL or canonical changes.
 */
export default getRequestConfig(async () => {
  const store = await cookies();
  const locale = resolveLocale(store.get(LOCALE_COOKIE)?.value);
  return {
    locale,
    messages: messagesFor(locale),
    timeZone: "Africa/Dar_es_Salaam",
    onError(error) {
      // Missing keys already fall back to English via the merged catalogue;
      // anything else is logged, never thrown at the user.
      if (process.env.NODE_ENV !== "production") console.warn(error.message);
    },
    getMessageFallback({ namespace, key }) {
      return [namespace, key].filter(Boolean).join(".");
    },
  };
});
