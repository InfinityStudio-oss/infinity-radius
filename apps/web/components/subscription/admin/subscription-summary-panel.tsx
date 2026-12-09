"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { DashboardSection } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { ADMIN_SUBSCRIPTIONS_BASE, type AdminOverview } from "@/lib/platform-subscription-admin";
import { SubscriptionKpis } from "@/components/subscription/platform-subscriptions-admin";

/** Command Center: real platform subscription metrics. Hidden without view permission. */
export function SubscriptionSummaryPanel() {
  const t = useTranslations("subscriptionAdmin.summary");
  const q = useApiQuery<ApiEnvelope<AdminOverview>>(`${ADMIN_SUBSCRIPTIONS_BASE}/overview`);
  const overview = q.data?.data;
  if (q.state === "error" || !overview) return null;
  return (
    <DashboardSection title={t("title")} description={t("description")}>
      <div className="flex flex-col gap-3">
        <SubscriptionKpis overview={overview} />
        <Link
          href="/super-admin/subscriptions"
          className="text-primary self-start text-sm font-semibold"
        >
          {t("open")}
        </Link>
      </div>
    </DashboardSection>
  );
}
