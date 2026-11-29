"use client";

import { useState } from "react";
import { ArrowUpFromLine, Banknote } from "lucide-react";
import { DataTable, MoneyDisplay, PageHeader, StatusBadge } from "@infinity-radius/ui";
import type { DataTableColumn } from "@infinity-radius/ui";
import { WithdrawDialog } from "@/components/dashboard/withdraw-dialog";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import {
  WITHDRAWAL_AVAILABILITY_MESSAGE,
  WITHDRAWAL_STATUS_LABEL,
  WITHDRAWAL_STATUS_VARIANT,
  useWithdrawalAvailability,
} from "@/lib/withdrawals";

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
  const availability = useWithdrawalAvailability();
  const withdrawals = useApiQuery<{ data: WithdrawalRow[] }>("/api/v1/payouts");
  const destinations = useApiQuery<{ data: Destination[] }>("/api/v1/payouts/destinations");
  const [dialogOpen, setDialogOpen] = useState(false);

  const destinationLabel = new Map((destinations.data?.data ?? []).map((d) => [d.id, d.label]));
  const rows = withdrawals.data?.data ?? [];

  const columns: DataTableColumn<WithdrawalRow>[] = [
    { key: "created_at", header: "Requested", render: (r) => <span className="text-xs">{formatDateTime(r.created_at)}</span> },
    { key: "amount", header: "Amount", align: "right", render: (r) => <MoneyDisplay amount={r.amount} currency={r.currency} /> },
    {
      key: "provider_charge",
      header: "Provider fee",
      align: "right",
      render: (r) => (r.provider_charge ? <MoneyDisplay amount={r.provider_charge} currency={r.currency} /> : "—"),
    },
    { key: "destination_id", header: "Destination", render: (r) => destinationLabel.get(r.destination_id) ?? "—" },
    {
      key: "status",
      header: "Status",
      render: (r) => (
        <div className="flex flex-col gap-0.5">
          <StatusBadge
            variant={WITHDRAWAL_STATUS_VARIANT[r.status] ?? "neutral"}
            label={WITHDRAWAL_STATUS_LABEL[r.status] ?? r.status}
          />
          {r.failure_reason && <span className="text-on-surface-variant text-[11px]">{r.failure_reason}</span>}
        </div>
      ),
    },
    {
      key: "provider_reference",
      header: "Provider Ref",
      render: (r) => <span className="font-mono text-xs">{r.provider_reference ?? "—"}</span>,
    },
    { key: "completed_at", header: "Completed", render: (r) => <span className="text-xs">{r.completed_at ? formatDateTime(r.completed_at) : "—"}</span> },
  ];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Withdrawals"
        description="Withdrawals from your Infinity Billing Gateway balance to your bank or mobile money account."
        actions={
          <button
            type="button"
            onClick={() => setDialogOpen(true)}
            disabled={availability !== "available"}
            className="bg-primary text-on-primary flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            <ArrowUpFromLine size={16} aria-hidden="true" />
            Request withdrawal
          </button>
        }
      />

      {availability !== "available" && availability !== "loading" && (
        <p role="status" className="bg-surface-container-low border-outline-variant/60 text-on-surface-variant rounded-xl border px-4 py-3 text-sm">
          {WITHDRAWAL_AVAILABILITY_MESSAGE[availability]}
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
          title: "No withdrawals yet",
          description: "Withdrawals you request will appear here with their live status.",
        }}
        errorState={{ title: "Unable to load withdrawals", description: withdrawals.error?.message, onRetry: withdrawals.refetch }}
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
