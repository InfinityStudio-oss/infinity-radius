"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { Wallet as WalletIcon, ArrowUpFromLine } from "lucide-react";
import {
  MetricCard,
  MoneyDisplay,
  PageHeader,
  StatusBadge,
  DataTable,
  formatMoney,
} from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { WithdrawDialog } from "@/components/dashboard/withdraw-dialog";
import {
  WITHDRAWAL_AVAILABILITY_MESSAGE,
  WITHDRAWAL_STATUS_LABEL,
  WITHDRAWAL_STATUS_VARIANT,
  useWithdrawalAvailability,
} from "@/lib/withdrawals";

interface Wallet {
  available_balance_tzs: string;
  pending_balance_tzs: string;
  reserved_balance_tzs: string;
  total_disbursed_tzs: string;
}

interface Destination {
  id: string;
  label: string;
  channel: string;
  destination_code: string | null;
  account_number: string | null;
  account_name: string | null;
  is_default: boolean;
}

interface Withdrawal {
  id: string;
  amount: string;
  currency: string;
  status: string;
  approval_required: boolean;
  created_at: string;
}

export default function WalletPage() {
  const t = useTranslations("payments.wallet");
  const wallet = useApiQuery<{ data: Wallet }>("/api/v1/wallet");
  const destinations = useApiQuery<{ data: Destination[] }>("/api/v1/payouts/destinations");
  const withdrawals = useApiQuery<{ data: Withdrawal[] }>("/api/v1/payouts");
  const [dialogOpen, setDialogOpen] = useState(false);
  const availability = useWithdrawalAvailability();

  const balance = wallet.data?.data;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <button
            type="button"
            onClick={() => setDialogOpen(true)}
            disabled={wallet.state !== "success" || availability !== "available"}
            className="bg-primary-container text-on-primary-container flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            <ArrowUpFromLine size={16} />
            {t("withdraw")}
          </button>
        }
      />

      {availability !== "available" && availability !== "loading" && (
        <p role="status" className="bg-surface-container-low border-outline-variant/60 text-on-surface-variant rounded-xl border px-4 py-3 text-sm">
          {WITHDRAWAL_AVAILABILITY_MESSAGE[availability]}
        </p>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <MetricCard
          label={t("available")}
          icon={<WalletIcon size={18} />}
          accent="primary"
          status={balance ? "ok" : wallet.state === "loading" ? "no_data" : "unavailable"}
          value={formatMoney(balance?.available_balance_tzs, "TZS") ?? undefined}
        />
        <MetricCard
          label={t("reserved")}
          accent="secondary"
          status={balance ? "ok" : wallet.state === "loading" ? "no_data" : "unavailable"}
          value={formatMoney(balance?.reserved_balance_tzs, "TZS") ?? undefined}
        />
        <MetricCard
          label={t("disbursed")}
          accent="tertiary"
          status={balance ? "ok" : wallet.state === "loading" ? "no_data" : "unavailable"}
          value={formatMoney(balance?.total_disbursed_tzs, "TZS") ?? undefined}
        />
      </div>

      <DataTable<Withdrawal>
        columns={[
          {
            key: "created_at",
            header: t("requested"),
            render: (row) => new Date(row.created_at).toLocaleString(),
          },
          {
            key: "amount",
            header: t("amount"),
            align: "right",
            render: (row) => <MoneyDisplay amount={row.amount} currency={row.currency} />,
          },
          {
            key: "status",
            header: t("status"),
            align: "right",
            render: (row) => (
              <StatusBadge
                variant={WITHDRAWAL_STATUS_VARIANT[row.status] ?? "neutral"}
                label={WITHDRAWAL_STATUS_LABEL[row.status] ?? row.status}
              />
            ),
          },
        ]}
        rows={withdrawals.data?.data ?? []}
        state={
          withdrawals.state === "loading"
            ? "loading"
            : withdrawals.state === "error"
              ? "error"
              : (withdrawals.data?.data.length ?? 0) === 0
                ? "empty"
                : "success"
        }
        emptyState={{
          icon: <WalletIcon size={28} />,
          title: t("empty"),
          description: t("emptyBody"),
        }}
      />

      <WithdrawDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        destinations={destinations.data?.data ?? []}
        onCompleted={() => {
          wallet.refetch();
          withdrawals.refetch();
        }}
      />
    </div>
  );
}
