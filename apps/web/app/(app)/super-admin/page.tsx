import { getTranslations } from "next-intl/server";
import { DashboardSection, PageHeader } from "@infinity-radius/ui";
import { PendingPayoutsPanel } from "@/components/super-admin/pending-payouts-panel";
import { PlatformActivityPanel } from "@/components/super-admin/platform-activity-panel";
import { PlatformTrendsPanel } from "@/components/super-admin/platform-trends-panel";
import { SuperAdminSummaryCards } from "@/components/super-admin/super-admin-summary-cards";
import { SubscriptionSummaryPanel } from "@/components/subscription/admin/subscription-summary-panel";

export default async function SuperAdminOverviewPage() {
  const t = await getTranslations("admin.overview");
  return (
    <div className="flex flex-col gap-3">
      <PageHeader
        size="large"
        title={t("title")}
        description={t("description")}
        titleClassName="text-[1.5rem] sm:text-[1.875rem] lg:text-[2.25rem] leading-[1.1]"
        descriptionClassName="text-sm sm:text-base max-w-2xl"
      />

      <SuperAdminSummaryCards />

      <SubscriptionSummaryPanel />

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-3">
        <DashboardSection title={t("trends")} className="xl:col-span-2">
          <PlatformTrendsPanel />
        </DashboardSection>

        <DashboardSection
          title={t("pendingPayouts")}
          description={t("pendingPayoutsDescription")}
        >
          <PendingPayoutsPanel />
        </DashboardSection>
      </div>

      <DashboardSection
        title={t("activity")}
        description={t("activityDescription")}
      >
        <PlatformActivityPanel />
      </DashboardSection>
    </div>
  );
}
