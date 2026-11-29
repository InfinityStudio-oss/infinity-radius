"use client";

import { Banknote } from "lucide-react";
import { DataTable, MoneyDisplay, StatusBadge } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { useStatusLabel } from "@/lib/use-status-label";

interface PendingPayoutRow {
  withdrawal_id: string;
  tenant_name: string;
  amount_tzs: string;
  status: string;
  requested_at: string;
}

interface PendingPayoutsResponse {
  success: boolean;
  data: PendingPayoutRow[];
}

/** Real withdrawals awaiting maker-checker approval, across every tenant —
 * see GET /api/v1/super-admin/pending-payouts. */
export function PendingPayoutsPanel() {
  const t = useTranslations("admin.panels");
  const statusLabel = useStatusLabel();
  const { state, data, error, refetch } = useApiQuery<PendingPayoutsResponse>(
    "/api/v1/super-admin/pending-payouts",
  );

  const rows = (data?.data ?? []).map((row) => ({ ...row, id: row.withdrawal_id }));
  const tableState =
    state === "loading" ? "loading" : state === "error" ? "error" : rows.length === 0 ? "empty" : "success";

  return (
    <DataTable
      columns={[
        { key: "tenant_name", header: t("tenant") },
        {
          key: "amount_tzs",
          header: t("amount"),
          align: "right",
          render: (row) => <MoneyDisplay amount={row.amount_tzs} />,
        },
        {
          key: "status",
          header: t("status"),
          render: (row) => (
            <StatusBadge
              variant={row.status === "APPROVED" ? "success" : "pending"}
              label={statusLabel("withdrawal", row.status)}
            />
          ),
        },
        {
          key: "requested_at",
          header: t("requested"),
          align: "right",
          render: (row) =>
            new Date(row.requested_at).toLocaleString("en-TZ", {
              dateStyle: "medium",
              timeStyle: "short",
              timeZone: "Africa/Dar_es_Salaam",
            }),
        },
      ]}
      rows={rows}
      state={tableState}
      emptyState={{
        icon: <Banknote size={24} />,
        title: t("noPayouts"),
        description: t("noPayoutsDescription"),
      }}
      errorState={{
        title: t("payoutsError"),
        description: error?.message,
        onRetry: refetch,
      }}
    />
  );
}
