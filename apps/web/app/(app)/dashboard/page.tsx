"use client";

import { useTranslations } from "next-intl";
import { DashboardSection, PageHeader } from "@infinity-radius/ui";
import { CollectionsUsagePanel } from "@/components/dashboard/collections-usage-panel";
import { DashboardHeaderActions } from "@/components/dashboard/dashboard-header-actions";
import { DashboardSummaryCards } from "@/components/dashboard/dashboard-summary-cards";
import { NeedsAttentionPanel } from "@/components/dashboard/needs-attention-panel";
import { NetworkHealthPanel } from "@/components/dashboard/network-health-panel";
import { PackagePerformancePanel } from "@/components/dashboard/package-performance-panel";
import { PaymentGatewayPanel } from "@/components/dashboard/payment-gateway-panel";
import { RecentSessionsTable } from "@/components/dashboard/recent-sessions-table";
import { RecentTransactionsTable } from "@/components/dashboard/recent-transactions-table";

/**
 * Operations Overview. Reading order: KPIs → what needs action → trends and
 * network → recent activity → configuration. Every widget fetches its own
 * aggregate endpoint, so one slow source never blanks the whole page.
 */
export default function DashboardOverviewPage() {
  const t = useTranslations("dashboard");
  return (
    <div className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={t("description")} actions={<DashboardHeaderActions />} />

      <DashboardSummaryCards />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <DashboardSection title={t("sections.trends")} className="xl:col-span-2">
          <CollectionsUsagePanel />
        </DashboardSection>

        <div className="flex flex-col gap-4">
          <DashboardSection title={t("sections.attention")} description={t("sections.attentionDescription")}>
            <NeedsAttentionPanel />
          </DashboardSection>
          <DashboardSection title={t("sections.networkHealth")} description={t("sections.networkHealthDescription")}>
            <NetworkHealthPanel />
          </DashboardSection>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <DashboardSection title={t("sections.recentTransactions")} className="xl:col-span-2">
          <RecentTransactionsTable />
        </DashboardSection>

        <DashboardSection title={t("sections.recentSessions")}>
          <RecentSessionsTable />
        </DashboardSection>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <DashboardSection
          title={t("sections.packagePerformance")}
          description={t("sections.packagePerformanceDescription")}
          className="xl:col-span-2"
        >
          <PackagePerformancePanel />
        </DashboardSection>

        <PaymentGatewayPanel />
      </div>
    </div>
  );
}
