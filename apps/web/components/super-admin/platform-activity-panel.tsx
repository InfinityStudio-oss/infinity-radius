"use client";

import { History } from "lucide-react";
import { DataTable } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";

interface AuditLogRow {
  id: string;
  tenant_id: string | null;
  action: string;
  target_type: string | null;
  created_at: string;
}

interface AuditLogListResponse {
  success: boolean;
  data: AuditLogRow[];
}

/** Real, immutable admin/operational events across every tenant — see
 * GET /api/v1/super-admin/audit-logs. */
export function PlatformActivityPanel() {
  const t = useTranslations("admin.panels");
  const { state, data, error, refetch } = useApiQuery<AuditLogListResponse>(
    "/api/v1/super-admin/audit-logs?page_size=8",
  );

  const rows = data?.data ?? [];
  const tableState =
    state === "loading" ? "loading" : state === "error" ? "error" : rows.length === 0 ? "empty" : "success";

  return (
    <DataTable
      columns={[
        { key: "action", header: t("action") },
        {
          key: "target_type",
          header: t("target"),
          render: (row) => row.target_type ?? "—",
        },
        {
          key: "tenant_id",
          header: t("tenant"),
          render: (row) => (row.tenant_id ? row.tenant_id.slice(0, 8) : t("platform")),
        },
        {
          key: "created_at",
          header: t("when"),
          align: "right",
          render: (row) =>
            new Date(row.created_at).toLocaleString("en-TZ", {
              dateStyle: "medium",
              timeStyle: "short",
              timeZone: "Africa/Dar_es_Salaam",
            }),
        },
      ]}
      rows={rows}
      state={tableState}
      emptyState={{
        icon: <History size={24} />,
        title: t("noActivity"),
        description: t("noActivityDescription"),
      }}
      errorState={{
        title: t("activityError"),
        description: error?.message,
        onRetry: refetch,
      }}
    />
  );
}
