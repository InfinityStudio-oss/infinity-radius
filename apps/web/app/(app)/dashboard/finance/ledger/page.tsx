"use client";

import { BookOpenCheck } from "lucide-react";
import { MoneyDisplay } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { humanize } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";

interface LedgerRow {
  id: string;
  entry_type: string;
  direction: string;
  wallet_bucket: string | null;
  amount: string;
  balance_after: string | null;
  description: string | null;
  created_at: string;
}

export default function LedgerPage() {
  return (
    <ApiListPage<LedgerRow>
      title="Ledger"
      description="Every movement in your Infinity Billing wallet. Entries are permanent and never edited."
      apiPath="/api/v1/wallet/ledger"
      columns={[
        { key: "created_at", header: "Date", render: (r) => formatDateTime(r.created_at) },
        { key: "entry_type", header: "Entry", render: (r) => humanize(r.entry_type) },
        { key: "description", header: "Description", render: (r) => r.description ?? "—" },
        { key: "wallet_bucket", header: "Balance", render: (r) => humanize(r.wallet_bucket) },
        {
          key: "amount",
          header: "Amount",
          align: "right",
          render: (r) => (
            <span className={r.direction === "credit" ? "text-success" : "text-on-surface"}>
              {r.direction === "credit" ? "+" : "−"}
              <MoneyDisplay amount={r.amount} />
            </span>
          ),
        },
        {
          key: "balance_after",
          header: "Balance after",
          align: "right",
          render: (r) => <MoneyDisplay amount={r.balance_after} />,
        },
      ]}
      emptyIcon={<BookOpenCheck size={28} />}
      emptyTitle="No ledger entries yet"
      emptyDescription="Entries are added when payments are completed and when withdrawals move money."
    />
  );
}
