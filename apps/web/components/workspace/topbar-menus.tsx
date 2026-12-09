"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Bell, Grid3x3, HelpCircle, LogOut, Megaphone, Moon, PanelLeft, Settings, Sun } from "lucide-react";
import { useFormatter, useLocale, useNow, useTranslations } from "next-intl";
import { cn, formatMoney } from "@infinity-radius/ui";
import { LanguageSwitch } from "@/components/preferences/preference-controls";
import { usePreferences } from "@/components/providers/preferences-provider";
import { CHANGELOG } from "@/lib/changelog";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { useReadState } from "@/lib/read-state";
import { clearSignInPreference } from "@/lib/session-persistence";
import { createClient } from "@/lib/supabase/client";
import type { ThemePreference } from "@/lib/preferences";
import { canSee, type NavItem } from "./nav-config";
import { Popover } from "./popover";

const ITEM =
  "hover:bg-surface-container-high text-on-surface flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary";

function Badge({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white">
      {count > 9 ? "9+" : count}
    </span>
  );
}

/* ------------------------------------------------------------ What's New */

export function WhatsNewMenu({ userKey, compact }: { userKey: string | null; compact?: boolean }) {
  const t = useTranslations("topbar");
  const locale = useLocale() as "en" | "sw";
  const format = useFormatter();
  const { readIds, markRead } = useReadState(userKey ? `ib.whatsnew.${userKey}` : null);
  const unread = CHANGELOG.filter((entry) => !readIds.includes(entry.id)).length;

  return (
    <Popover
      label={t("whatsNew")}
      onOpenChange={(open) => open && markRead(CHANGELOG.map((e) => e.id))}
      trigger={
        <>
          <Megaphone size={18} aria-hidden="true" />
          {!compact && <span className="hidden xl:inline">{t("whatsNew")}</span>}
          <Badge count={unread} />
        </>
      }
    >
      {() => (
        <div className="p-2">
          <p className="text-on-surface px-2 py-1.5 text-sm font-semibold">{t("whatsNewPanel.title")}</p>
          {CHANGELOG.length === 0 ? (
            <p className="text-on-surface-variant px-2 py-4 text-sm">{t("whatsNewPanel.empty")}</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {CHANGELOG.map((entry) => {
                const body = (
                  <>
                    <span className="text-on-surface-variant text-[11px] uppercase tracking-wide">
                      {format.dateTime(new Date(`${entry.date}T09:00:00Z`), { dateStyle: "medium" })}
                    </span>
                    <span className="text-on-surface text-sm font-medium">{entry.title[locale]}</span>
                    <span className="text-on-surface-variant text-xs leading-relaxed">{entry.body[locale]}</span>
                  </>
                );
                return (
                  <li key={entry.id}>
                    {entry.href ? (
                      <Link href={entry.href} className={cn(ITEM, "flex-col items-start gap-0.5")}>
                        {body}
                      </Link>
                    ) : (
                      <div className="flex flex-col gap-0.5 px-2.5 py-2">{body}</div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </Popover>
  );
}

/* ------------------------------------------------------------ Notifications */

interface NotificationItem {
  id: string;
  type:
    | "payment_failed"
    | "payment_completed"
    | "withdrawal_updated"
    | "subscription_expiring"
    | "gateway_attention"
    | "platform_trial_ending"
    | "platform_trial_expired"
    | "platform_subscription_expiring"
    | "platform_subscription_expired"
    | "platform_payment_success"
    | "platform_subscription_updated"
    | "platform_plan_scheduled";
  occurred_at: string;
  amount: string | null;
  currency: string | null;
  status: string | null;
  name: string | null;
  customer: string | null;
  expires_at: string | null;
}

const NOTIFICATION_HREF: Record<NotificationItem["type"], string> = {
  payment_failed: "/dashboard/finance/payments",
  payment_completed: "/dashboard/finance/payments",
  withdrawal_updated: "/dashboard/finance/payouts",
  subscription_expiring: "/dashboard/billing/subscriptions",
  gateway_attention: "/dashboard/payments/gateways",
  platform_trial_ending: "/dashboard/account/subscription",
  platform_trial_expired: "/dashboard/account/subscription",
  platform_subscription_expiring: "/dashboard/account/subscription",
  platform_subscription_expired: "/dashboard/account/subscription",
  platform_payment_success: "/dashboard/account/subscription",
  platform_subscription_updated: "/dashboard/account/subscription",
  platform_plan_scheduled: "/dashboard/account/subscription",
};

export function NotificationsMenu({ userKey, enabled }: { userKey: string | null; enabled: boolean }) {
  const t = useTranslations("topbar");
  const tStatus = useTranslations("status");
  const format = useFormatter();
  // A shared clock so relative times ("5 minutes ago") agree between server
  // and browser and refresh once a minute.
  const now = useNow({ updateInterval: 60_000 });
  const { state, data } = useApiQuery<{ data: { items: NotificationItem[] } }>(
    enabled ? "/api/v1/workspace/notifications" : null,
  );
  const { readIds, markRead } = useReadState(userKey ? `ib.notifications.${userKey}` : null);
  const items = data?.data.items ?? [];
  const unread = items.filter((item) => !readIds.includes(item.id)).length;

  function describe(item: NotificationItem): { title: string; body: string } {
    const amount = formatMoney(item.amount, item.currency ?? "TZS") ?? "";
    const customer = item.customer ?? t("notificationsPanel.aCustomer");
    switch (item.type) {
      case "payment_failed":
        return { title: t("notificationsPanel.paymentFailed"), body: t("notificationsPanel.paymentFailedBody", { amount, customer }) };
      case "payment_completed":
        return { title: t("notificationsPanel.paymentCompleted"), body: t("notificationsPanel.paymentCompletedBody", { amount, customer }) };
      case "withdrawal_updated":
        return {
          title: t("notificationsPanel.withdrawalUpdated"),
          body: t("notificationsPanel.withdrawalUpdatedBody", {
            amount,
            status: item.status && tStatus.has(`withdrawal.${item.status}`) ? tStatus(`withdrawal.${item.status}`) : (item.status ?? ""),
          }),
        };
      case "subscription_expiring":
        return {
          title: t("notificationsPanel.subscriptionExpiring"),
          body: t("notificationsPanel.subscriptionExpiringBody", {
            when: item.expires_at ? format.relativeTime(new Date(item.expires_at), now) : "",
          }),
        };
      case "platform_trial_ending":
        return {
          title: t("notificationsPanel.platformTrialEnding"),
          body: t("notificationsPanel.platformTrialEndingBody", {
            when: item.expires_at ? format.relativeTime(new Date(item.expires_at), now) : "",
          }),
        };
      case "platform_trial_expired":
        return { title: t("notificationsPanel.platformTrialExpired"), body: t("notificationsPanel.platformTrialExpiredBody") };
      case "platform_subscription_expiring":
        return {
          title: t("notificationsPanel.platformSubscriptionExpiring"),
          body: t("notificationsPanel.platformSubscriptionExpiringBody", {
            when: item.expires_at ? format.relativeTime(new Date(item.expires_at), now) : "",
          }),
        };
      case "platform_subscription_expired":
        return {
          title: t("notificationsPanel.platformSubscriptionExpired"),
          body: t("notificationsPanel.platformSubscriptionExpiredBody"),
        };
      case "platform_payment_success":
        return {
          title: t("notificationsPanel.platformPaymentSuccess"),
          body: t("notificationsPanel.platformPaymentSuccessBody", { amount, plan: item.name ?? "" }),
        };
      case "platform_subscription_updated":
        return {
          title: t("notificationsPanel.platformSubscriptionUpdated"),
          body: t("notificationsPanel.platformSubscriptionUpdatedBody", {
            plan: item.name ?? "",
            expiry: item.expires_at ? format.dateTime(new Date(item.expires_at), { dateStyle: "medium", timeZone: "Africa/Dar_es_Salaam" }) : "",
          }),
        };
      case "platform_plan_scheduled":
        return {
          title: t("notificationsPanel.platformPlanScheduled"),
          body: t("notificationsPanel.platformPlanScheduledBody", {
            plan: item.name ?? "",
            date: item.expires_at ? format.dateTime(new Date(item.expires_at), { dateStyle: "medium", timeZone: "Africa/Dar_es_Salaam" }) : "",
          }),
        };
      case "gateway_attention":
        return {
          title: t("notificationsPanel.gatewayAttention"),
          body: t("notificationsPanel.gatewayAttentionBody", {
            name: item.name ?? "",
            status: item.status && tStatus.has(`gateway.${item.status}`) ? tStatus(`gateway.${item.status}`) : (item.status ?? ""),
          }),
        };
    }
  }

  return (
    <Popover
      label={t("notifications")}
      panelClassName="w-96"
      trigger={
        <>
          <Bell size={18} aria-hidden="true" />
          <Badge count={unread} />
        </>
      }
    >
      {(close) => (
        <div className="p-2">
          <div className="flex items-center justify-between px-2 py-1.5">
            <p className="text-on-surface text-sm font-semibold">
              {t("notificationsPanel.title")}
              {unread > 0 && (
                <span className="text-on-surface-variant ml-2 text-xs font-normal">
                  {t("notificationsPanel.unreadCount", { count: unread })}
                </span>
              )}
            </p>
            {unread > 0 && (
              <button
                type="button"
                className="text-tertiary rounded text-xs font-semibold hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                onClick={() => markRead(items.map((i) => i.id))}
              >
                {t("notificationsPanel.markAllRead")}
              </button>
            )}
          </div>
          {state === "error" ? (
            <p className="text-on-surface-variant px-2 py-4 text-sm">{t("notificationsPanel.unavailable")}</p>
          ) : items.length === 0 ? (
            <p className="text-on-surface-variant px-2 py-6 text-center text-sm">{t("notificationsPanel.empty")}</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {items.map((item) => {
                const { title, body } = describe(item);
                const isUnread = !readIds.includes(item.id);
                return (
                  <li key={item.id}>
                    <Link
                      href={NOTIFICATION_HREF[item.type]}
                      onClick={() => {
                        markRead([item.id]);
                        close();
                      }}
                      className={cn(ITEM, "items-start")}
                    >
                      <span
                        aria-hidden="true"
                        className={cn("mt-1.5 h-2 w-2 shrink-0 rounded-full", isUnread ? "bg-primary" : "bg-transparent")}
                      />
                      <span className="flex min-w-0 flex-col">
                        <span className="text-sm font-medium">{title}</span>
                        <span className="text-on-surface-variant truncate text-xs">{body}</span>
                        <span className="text-on-surface-variant text-[11px]">
                          {format.relativeTime(new Date(item.occurred_at), now)}
                        </span>
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </Popover>
  );
}

/* ------------------------------------------------------------ App launcher */

export function AppLauncher({ modules, roles }: { modules: NavItem[]; roles: readonly string[] | null }) {
  const t = useTranslations("topbar");
  const tNav = useTranslations("nav.items");
  const visible = modules.filter((m) => canSee(m, roles));
  return (
    <Popover label={t("apps")} panelClassName="w-80" trigger={<Grid3x3 size={18} aria-hidden="true" />}>
      {(close) => (
        <div className="p-3">
          <p className="text-on-surface px-1 pb-2 text-sm font-semibold">{t("launcher.title")}</p>
          <ul className="grid grid-cols-3 gap-1.5">
            {visible.map((module) => (
              <li key={module.href}>
                <Link
                  href={module.href}
                  onClick={close}
                  className="hover:bg-surface-container-high text-on-surface flex flex-col items-center gap-1.5 rounded-xl px-1 py-3 text-center text-[11px] font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary [&_svg]:h-5 [&_svg]:w-5"
                >
                  <span className="text-tertiary bg-tertiary/10 flex h-9 w-9 items-center justify-center rounded-lg">
                    {module.icon}
                  </span>
                  {tNav(module.key)}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Popover>
  );
}

/* ------------------------------------------------------------ Profile */

export function ProfileMenu({
  name,
  email,
  roles,
  tenantName,
  settingsHref,
  helpHref,
}: {
  name: string | null;
  email: string | null;
  roles: readonly string[] | null;
  tenantName: string | null;
  settingsHref: string;
  helpHref: string;
}) {
  const t = useTranslations("topbar");
  const router = useRouter();
  const { theme, setTheme } = usePreferences();
  const displayName = name || email || t("account");
  const role = roles?.find((r) => t.has(`roles.${r}`));
  const roleLabel = role ? t(`roles.${role}`) : null;
  const initial = displayName.slice(0, 1).toUpperCase();

  async function signOut() {
    clearSignInPreference();
    await createClient().auth.signOut();
    router.replace("/login");
    router.refresh();
  }

  const themes: { value: ThemePreference; icon: React.ReactNode; label: string }[] = [
    { value: "standard", icon: <PanelLeft size={14} aria-hidden="true" />, label: t("themeStandard") },
    { value: "light", icon: <Sun size={14} aria-hidden="true" />, label: t("themeLight") },
    { value: "dark", icon: <Moon size={14} aria-hidden="true" />, label: t("themeDark") },
  ];

  return (
    <Popover
      label={`${t("account")}: ${displayName}`}
      panelClassName="w-72"
      triggerClassName="pl-1 pr-2"
      trigger={
        <>
          <span className="bg-primary text-on-primary flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-bold">
            {initial}
          </span>
          <span className="hidden min-w-0 flex-col items-start leading-tight lg:flex">
            <span className="text-on-surface max-w-36 truncate text-sm font-semibold">{displayName}</span>
            {roleLabel && <span className="text-on-surface-variant text-[11px]">{roleLabel}</span>}
          </span>
        </>
      }
    >
      {(close) => (
        <div className="p-2">
          <div className="border-outline-variant mb-1 border-b px-2.5 pb-3 pt-1.5">
            <p className="text-on-surface truncate text-sm font-semibold">{displayName}</p>
            {email && email !== displayName && <p className="text-on-surface-variant truncate text-xs">{email}</p>}
            <p className="text-on-surface-variant mt-1 text-xs">
              {[roleLabel, tenantName].filter(Boolean).join(" · ")}
            </p>
          </div>
          <Link href={settingsHref} onClick={close} className={ITEM}>
            <Settings size={16} aria-hidden="true" /> {t("settings")}
          </Link>
          <Link href={helpHref} onClick={close} className={ITEM}>
            <HelpCircle size={16} aria-hidden="true" /> {t("help")}
          </Link>
          <div className="flex items-center justify-between px-2.5 py-2">
            <span className="text-on-surface-variant text-xs">{t("language")}</span>
            <LanguageSwitch />
          </div>
          <div className="px-2.5 py-2">
            <span className="text-on-surface-variant text-xs">{t("theme")}</span>
            <div role="radiogroup" aria-label={t("theme")} className="mt-1.5 grid grid-cols-3 gap-1">
              {themes.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  role="radio"
                  aria-checked={theme === option.value}
                  onClick={() => setTheme(option.value)}
                  className={cn(
                    "flex items-center justify-center gap-1 rounded-md border px-1.5 py-1.5 text-[11px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                    theme === option.value
                      ? "border-primary text-on-surface bg-primary/10"
                      : "border-outline-variant text-on-surface-variant",
                  )}
                >
                  {option.icon}
                  {option.label}
                </button>
              ))}
            </div>
          </div>
          <button type="button" onClick={signOut} className={cn(ITEM, "border-outline-variant mt-1 border-t pt-2.5 text-red-600 dark:text-red-400")}>
            <LogOut size={16} aria-hidden="true" /> {t("signOut")}
          </button>
        </div>
      )}
    </Popover>
  );
}
