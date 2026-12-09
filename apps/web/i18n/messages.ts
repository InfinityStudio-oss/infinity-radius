/**
 * Translation catalogue, one JSON file per domain and locale under
 * messages/<locale>/<domain>.json. English is the source of truth; other
 * locales are deep-merged ON TOP of English, so a key missing from a
 * translation renders English instead of a raw key like
 * "dashboard.payments.title". messages.test.ts fails the build's test run
 * if any locale is missing a key English has.
 */
import enAdmin from "@/messages/en/admin.json";
import enAi from "@/messages/en/ai.json";
import enAuth from "@/messages/en/auth.json";
import enCommon from "@/messages/en/common.json";
import enDashboard from "@/messages/en/dashboard.json";
import enExperience from "@/messages/en/experience.json";
import enGateways from "@/messages/en/gateways.json";
import enLists from "@/messages/en/lists.json";
import enNav from "@/messages/en/nav.json";
import enNetwork from "@/messages/en/network.json";
import enPayments from "@/messages/en/payments.json";
import enPppoe from "@/messages/en/pppoe.json";
import enReports from "@/messages/en/reports.json";
import enSettings from "@/messages/en/settings.json";
import enSms from "@/messages/en/sms.json";
import enStatus from "@/messages/en/status.json";
import enSubscription from "@/messages/en/subscription.json";
import enSubscriptionAdmin from "@/messages/en/subscriptionAdmin.json";
import enTopbar from "@/messages/en/topbar.json";
import swAdmin from "@/messages/sw/admin.json";
import swAi from "@/messages/sw/ai.json";
import swAuth from "@/messages/sw/auth.json";
import swCommon from "@/messages/sw/common.json";
import swDashboard from "@/messages/sw/dashboard.json";
import swExperience from "@/messages/sw/experience.json";
import swGateways from "@/messages/sw/gateways.json";
import swLists from "@/messages/sw/lists.json";
import swNav from "@/messages/sw/nav.json";
import swNetwork from "@/messages/sw/network.json";
import swPayments from "@/messages/sw/payments.json";
import swPppoe from "@/messages/sw/pppoe.json";
import swReports from "@/messages/sw/reports.json";
import swSettings from "@/messages/sw/settings.json";
import swSms from "@/messages/sw/sms.json";
import swStatus from "@/messages/sw/status.json";
import swSubscription from "@/messages/sw/subscription.json";
import swSubscriptionAdmin from "@/messages/sw/subscriptionAdmin.json";
import swTopbar from "@/messages/sw/topbar.json";
import type { Locale } from "@/lib/preferences";

export type Messages = Record<string, unknown>;

export const CATALOGUE: Record<Locale, Messages> = {
  en: {
    admin: enAdmin,
    ai: enAi,
    auth: enAuth,
    common: enCommon,
    dashboard: enDashboard,
    experience: enExperience,
    gateways: enGateways,
    lists: enLists,
    nav: enNav,
    network: enNetwork,
    payments: enPayments,
    pppoe: enPppoe,
    reports: enReports,
    settings: enSettings,
    sms: enSms,
    status: enStatus,
    subscription: enSubscription,
    subscriptionAdmin: enSubscriptionAdmin,
    topbar: enTopbar,
  },
  sw: {
    admin: swAdmin,
    ai: swAi,
    auth: swAuth,
    common: swCommon,
    dashboard: swDashboard,
    experience: swExperience,
    gateways: swGateways,
    lists: swLists,
    nav: swNav,
    network: swNetwork,
    payments: swPayments,
    pppoe: swPppoe,
    reports: swReports,
    settings: swSettings,
    sms: swSms,
    status: swStatus,
    subscription: swSubscription,
    subscriptionAdmin: swSubscriptionAdmin,
    topbar: swTopbar,
  },
};

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function deepMerge(base: Messages, override: Messages): Messages {
  const out: Messages = { ...base };
  for (const [key, value] of Object.entries(override)) {
    out[key] = isObject(value) && isObject(base[key]) ? deepMerge(base[key] as Messages, value) : value;
  }
  return out;
}

export function messagesFor(locale: Locale): Messages {
  return locale === "en" ? CATALOGUE.en : deepMerge(CATALOGUE.en, CATALOGUE[locale]);
}

/** Dotted paths of every leaf string — used by the completeness test. */
export function leafKeys(messages: Messages, prefix = ""): string[] {
  return Object.entries(messages).flatMap(([key, value]) =>
    isObject(value) ? leafKeys(value, `${prefix}${key}.`) : [`${prefix}${key}`],
  );
}
