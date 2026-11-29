"use client";

import { BookOpenCheck } from "lucide-react";
import { MoneyDisplay } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useTranslations } from "next-intl";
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
  const t = useTranslations("lists.ledger");
  return (
    <ApiListPage<LedgerRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/wallet/ledger"
      columns={[
        { key: "created_at", header: t("date"), render: (r) => formatDateTime(r.created_at) },
        { key: "entry_type", header: t("entry"), render: (r) => humanize(r.entry_type) },
        { key: "description", header: t("descriptionCol"), render: (r) => r.description ?? "—" },
        { key: "wallet_bucket", header: t("balance"), render: (r) => humanize(r.wallet_bucket) },
        {
          key: "amount",
          header: t("amount"),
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
          header: t("balanceAfter"),
          align: "right",
          render: (r) => <MoneyDisplay amount={r.balance_after} />,
        },
      ]}
      emptyIcon={<BookOpenCheck size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("emptyBody")}
    />
  );
}
