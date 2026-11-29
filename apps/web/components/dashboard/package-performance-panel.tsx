"use client";

import { useTranslations } from "next-intl";

import { Package as PackageIcon } from "lucide-react";
import { DataTable, MoneyDisplay } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";

interface PackagePerformanceRow {
  package_id: string;
  package_name: string;
  active_subscriptions: number;
  total_subscriptions: number;
  revenue_tzs: string;
}

interface PackagePerformanceResponse {
  success: boolean;
  data: PackagePerformanceRow[];
}

/** Real per-package subscription/revenue ranking for this tenant — see
 * GET /api/v1/dashboard/package-performance. Empty until at least one
 * subscription exists against any package. */
export function PackagePerformancePanel() {
  const t = useTranslations("dashboard.widgets");
  const { state, data, error, refetch } = useApiQuery<PackagePerformanceResponse>(
    "/api/v1/dashboard/package-performance",
  );

  const rows = (data?.data ?? []).map((row) => ({ ...row, id: row.package_id }));
  const tableState = state === "loading" ? "loading" : state === "error" ? "error" : rows.length === 0 ? "empty" : "success";

  return (
    <DataTable
      columns={[
        { key: "package_name", header: t("package") },
        { key: "active_subscriptions", header: t("active"), align: "right" },
        { key: "total_subscriptions", header: t("total"), align: "right" },
        {
          key: "revenue_tzs",
          header: t("revenue"),
          align: "right",
          render: (row) => <MoneyDisplay amount={row.revenue_tzs} />,
        },
      ]}
      rows={rows}
      state={tableState}
      emptyState={{
        icon: <PackageIcon size={24} />,
        title: t("packagesEmpty"),
        description: t("packagesEmptyBody"),
      }}
      errorState={{
        title: t("packagesError"),
        description: error?.message,
        onRetry: refetch,
      }}
    />
  );
}
