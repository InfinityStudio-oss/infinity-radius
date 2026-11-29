"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { ArrowUpFromLine, Banknote } from "lucide-react";
import { DataTable, MoneyDisplay, PageHeader, StatusBadge } from "@infinity-radius/ui";
import type { DataTableColumn } from "@infinity-radius/ui";
import { WithdrawDialog } from "@/components/dashboard/withdraw-dialog";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import { WITHDRAWAL_STATUS_VARIANT, useWithdrawalAvailability } from "@/lib/withdrawals";
import { useStatusLabel } from "@/lib/use-status-label";

interface Destination {
  id: string;
  label: string;
  channel: string;
  destination_code: string | null;
  account_number: string | null;
  account_name: string | null;
  is_default: boolean;
}

interface WithdrawalRow {
  id: string;
  destination_id: string;
  amount: string;
  currency: string;
  status: string;
  provider_reference: string | null;
  provider_charge: string | null;
  failure_reason: string | null;
  approval_required: boolean;
  created_at: string;
  completed_at: string | null;
}

/**
 * Infinity Billing Gateway withdrawals — the existing withdrawal state
 * machine (2FA, Super Admin approval above the threshold, Selcom
 * disbursement) is untouched; this page only lists it and opens the same
 * request dialog the Wallet page uses. Tenants whose funds settle directly
 * with their provider see why withdrawals don't apply instead of a button
 * the server would refuse.
 */
export default function WithdrawalsPage() {
  const t = useTranslations("payments.withdrawals");
  const tc = useTranslations("payments.columns");
  const status = useStatusLabel();
  const availability = useWithdrawalAvailability();
  const withdrawals = useApiQuery<{ data: WithdrawalRow[] }>("/api/v1/payouts");
  const destinations = useApiQuery<{ data: Destination[] }>("/api/v1/payouts/destinations");
  const [dialogOpen, setDialogOpen] = useState(false);

  const destinationLabel = new Map((destinations.data?.data ?? []).map((d) => [d.id, d.label]));
  const rows = withdrawals.data?.data ?? [];

  const columns: DataTableColumn<WithdrawalRow>[] = [
    { key: "created_at", header: t("requested"), render: (r) => <span className="text-xs">{formatDateTime(r.created_at)}</span> },
    { key: "amount", header: tc("amount"), align: "right", render: (r) => <MoneyDisplay amount={r.amount} currency={r.currency} /> },
    {
      key: "provider_charge",
      header: t("fee"),
      align: "right",
      render: (r) => (r.provider_charge ? <MoneyDisplay amount={r.provider_charge} currency={r.currency} /> : "—"),
    },
    { key: "destination_id", header: t("destination"), render: (r) => destinationLabel.get(r.destination_id) ?? "—" },
    {
      key: "status",
      header: tc("status"),
      render: (r) => (
        <div className="flex flex-col gap-0.5">
          <StatusBadge
            variant={WITHDRAWAL_STATUS_VARIANT[r.status] ?? "neutral"}
            label={status("withdrawal", r.status)}
          />
          {r.failure_reason && <span className="text-on-surface-variant text-[11px]">{r.failure_reason}</span>}
        </div>
      ),
    },
    {
      key: "provider_reference",
      header: tc("providerRef"),
      render: (r) => <span className="font-mono text-xs">{r.provider_reference ?? "—"}</span>,
    },
    { key: "completed_at", header: tc("completed"), render: (r) => <span className="text-xs">{r.completed_at ? formatDateTime(r.completed_at) : "—"}</span> },
  ];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <button
            type="button"
            onClick={() => setDialogOpen(true)}
            disabled={availability !== "available"}
            className="bg-primary text-on-primary flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            <ArrowUpFromLine size={16} aria-hidden="true" />
            {t("request")}
          </button>
        }
      />

      {availability !== "available" && availability !== "loading" && (
        <p role="status" className="bg-surface-container-low border-outline-variant/60 text-on-surface-variant rounded-xl border px-4 py-3 text-sm">
          {t(availability === "not_enabled" ? "notEnabled" : availability)}
        </p>
      )}

      <DataTable<WithdrawalRow>
        columns={columns}
        rows={rows}
        state={
          withdrawals.state === "loading"
            ? "loading"
            : withdrawals.state === "error"
              ? "error"
              : rows.length === 0
                ? "empty"
                : "success"
        }
        emptyState={{
          icon: <Banknote size={28} />,
          title: t("empty"),
          description: t("emptyBody"),
        }}
        errorState={{ title: t("loadError"), description: withdrawals.error?.message, onRetry: withdrawals.refetch }}
      />

      <WithdrawDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        destinations={destinations.data?.data ?? []}
        onCompleted={() => withdrawals.refetch()}
      />
    </div>
  );
}
