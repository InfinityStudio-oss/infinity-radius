"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { Sparkles } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import {
  SUBSCRIPTION_PAGE_PATH,
  formatSubscriptionDate,
  type PlatformSubscription,
} from "@/lib/platform-subscription";

/**
 * Free-trial / expiring notice above every dashboard page. Quiet while
 * several days remain; more prominent in the last 3 days. Never shown to
 * exempt (legacy) tenants or while billing is off.
 */
export function PlatformTrialBanner({ subscription }: { subscription: PlatformSubscription }) {
  const t = useTranslations("subscription.banner");
  const locale = useLocale();
  if (!subscription.billing_enabled || subscription.exempt) return null;
  const days = subscription.days_remaining ?? 0;
  let text: string | null = null;
  if (subscription.status === "TRIAL") {
    text = t("trial", {
      count: days,
      date: formatSubscriptionDate(subscription.trial_ends_at, locale),
    });
  } else if (subscription.status === "EXPIRING") {
    text = t("expiring", { date: formatSubscriptionDate(subscription.current_period_end, locale) });
  }
  if (text === null) return null;
  const urgent = days <= 3;
  return (
    <div
      role="status"
      className={cn(
        "mb-4 flex flex-col gap-2 rounded-xl border px-4 py-2.5 text-sm sm:flex-row sm:items-center sm:justify-between",
        urgent
          ? "border-amber-500/40 bg-amber-500/10 text-on-surface"
          : "border-outline-variant/40 bg-surface-container-low text-on-surface-variant",
      )}
    >
      <span className="flex items-center gap-2">
        <Sparkles size={16} className="text-primary shrink-0" aria-hidden="true" />
        <span>
          {subscription.status === "TRIAL" && <strong className="text-on-surface mr-1">{t("freeTrial")}</strong>}
          {text}
        </span>
      </span>
      <Link href={SUBSCRIPTION_PAGE_PATH} className="text-primary shrink-0 font-semibold">
        {t("cta")}
      </Link>
    </div>
  );
}
