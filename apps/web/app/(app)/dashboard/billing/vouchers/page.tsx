"use client";

import { Ticket } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { useTranslations } from "next-intl";
import { formatDate, statusVariant } from "@/lib/format";
import { useStatusLabel } from "@/lib/use-status-label";
import { formatDateTime } from "@/lib/payment-gateways";

interface VoucherRow {
  id: string;
  batch_id: string | null;
  code: string;
  status: string;
  redeemed_at: string | null;
  created_at: string;
}

interface BatchRow {
  id: string;
  quantity: number;
  prefix: string | null;
  created_at: string;
}

function RecentBatches() {
  const t = useTranslations("lists.vouchers");
  const { state, data } = useApiQuery<{ data: BatchRow[]; meta: { total: number } }>(
    "/api/v1/vouchers/batches?page_size=5",
  );
  if (state !== "success" || !data || data.data.length === 0) return null;
  return (
    <section
      aria-label="Recent voucher batches"
      className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-4"
    >
      <h2 className="text-on-surface text-sm font-semibold">{t("recentBatches", { total: data.meta.total })}</h2>
      <ul className="mt-2 flex flex-col gap-1 text-sm">
        {data.data.map((b) => (
          <li key={b.id} className="text-on-surface-variant flex justify-between gap-2">
            <span>
              {b.prefix ? <span className="font-mono">{b.prefix}</span> : t("batch")} · {t("codes", { count: b.quantity })}
            </span>
            <span>{formatDate(b.created_at)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function VouchersPage() {
  const t = useTranslations("lists.vouchers");
  const status = useStatusLabel();
  return (
    <ApiListPage<VoucherRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/vouchers/codes"
      searchPlaceholder={t("search")}
      columns={[
        { key: "code", header: t("code"), render: (r) => <span className="font-mono text-xs">{r.code}</span> },
        {
          key: "status",
          header: t("status"),
          render: (r) => <StatusBadge variant={statusVariant(r.status)} label={status("generic", r.status)} />,
        },
        {
          key: "redeemed_at",
          header: t("redeemed"),
          render: (r) => (r.redeemed_at ? formatDateTime(r.redeemed_at) : "—"),
        },
        { key: "created_at", header: t("created"), render: (r) => formatDate(r.created_at) },
      ]}
      emptyIcon={<Ticket size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("emptyBody")}
    >
      <RecentBatches />
    </ApiListPage>
  );
}
