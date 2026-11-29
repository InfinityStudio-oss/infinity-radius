"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { Receipt } from "lucide-react";
import { DataTable, MoneyDisplay, PageHeader, StatusBadge } from "@infinity-radius/ui";
import type { DataTableColumn } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { COLLECTION_STATUSES, presentCollectionStatus } from "@/lib/collections/status";
import { formatDateTime } from "@/lib/payment-gateways";
import { useStatusLabel } from "@/lib/use-status-label";

/**
 * Every customer payment, from BOTH sources — the tenant's unified
 * transaction view.
 *
 * Deliberately not the Collections page: that one stays scoped to
 * transaction_type=COLLECTION — payments a staff member requested — so a
 * captive-portal purchase can never appear there or inflate its counts.
 * This page is the opposite, and is where support answers "a customer says
 * they paid and has no internet".
 *
 * That question needs two independent answers, which is why Source and
 * Access are separate columns: a row can be COMPLETED with access FAILED,
 * meaning the money is settled and the customer is still offline. Reading
 * one column would hide exactly the case that matters.
 */

interface PaymentRow {
  id: string;
  reference: string;
  transaction_type: string | null;
  payment_provider: string | null;
  payer_phone_masked: string | null;
  amount: string;
  currency: string;
  status: string;
  activation_status: string | null;
  provider_reference: string | null;
  created_at: string;
  completed_at: string | null;
}

interface PaymentsResponse {
  data: PaymentRow[];
  meta: { page: number; page_size: number; total: number; total_pages: number };
}

const PROVIDER_LABEL: Record<string, string> = { SELCOM_COLLECTION: "Infinity Billing Gateway" };

/** Display helpers bound to the active language. */
function usePaymentLabels() {
  const t = useTranslations("payments");
  const status = useStatusLabel();
  return useMemo(
    () => ({
      source: (value: string | null) => (value && t.has(`types.${value}`) ? t(`types.${value}`) : "—"),
      provider: (value: string | null) => (!value ? "—" : (PROVIDER_LABEL[value] ?? value)),
      // Only captive-portal purchases grant access; a manual Collection has
      // nothing to activate, so blank is correct rather than "pending".
      access: (row: PaymentRow) =>
        row.activation_status
          ? status("access", row.activation_status)
          : row.transaction_type === "CAPTIVE_PORTAL"
            ? status("access", "NOT_STARTED")
            : "—",
      status: (value: string) => status("collection", value),
    }),
    [t, status],
  );
}

function StatusCell({ status }: { status: string }) {
  const labels = usePaymentLabels();
  return <StatusBadge variant={presentCollectionStatus(status).variant} label={labels.status(status)} />;
}

const FIELD =
  "border-outline bg-surface text-on-surface rounded-lg border px-2.5 py-1.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-cyan-500/40";

function usePaymentColumns(): DataTableColumn<PaymentRow>[] {
  const t = useTranslations("payments.columns");
  const labels = usePaymentLabels();
  return useMemo(
    () => [
      { key: "reference", header: t("transaction"), render: (r) => <span className="font-mono text-xs">{r.reference}</span> },
      { key: "payer_phone_masked", header: t("customer"), render: (r) => r.payer_phone_masked ?? "—" },
      { key: "amount", header: t("amount"), align: "right", render: (r) => <MoneyDisplay amount={r.amount} /> },
      { key: "payment_provider", header: t("provider"), render: (r) => <span className="text-xs">{labels.provider(r.payment_provider)}</span> },
      { key: "transaction_type", header: t("type"), render: (r) => <span className="text-xs">{labels.source(r.transaction_type)}</span> },
      { key: "status", header: t("status"), render: (r) => <StatusCell status={r.status} /> },
      { key: "activation_status", header: t("access"), render: (r) => <span className="text-xs">{labels.access(r)}</span> },
      {
        key: "provider_reference",
        header: t("providerRef"),
        render: (r) => <span className="font-mono text-xs">{r.provider_reference || "—"}</span>,
      },
      { key: "created_at", header: t("created"), render: (r) => <span className="text-xs">{formatDateTime(r.created_at)}</span> },
      {
        key: "completed_at",
        header: t("completed"),
        render: (r) => <span className="text-xs">{r.completed_at ? formatDateTime(r.completed_at) : "—"}</span>,
      },
    ],
    [t, labels],
  );
}

export default function PaymentsPage() {
  const t = useTranslations("payments");
  const labels = usePaymentLabels();
  const status = useStatusLabel();
  const columns = usePaymentColumns();
  const [filters, setFilters] = useState({
    search: "",
    status: "",
    transaction_type: "",
    payment_provider: "",
    date_from: "",
    date_to: "",
    amount_min: "",
    amount_max: "",
  });
  const [page, setPage] = useState(1);

  const path = useMemo(() => {
    const qs = new URLSearchParams({ page: String(page), page_size: "20" });
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) qs.set(key, value.trim());
    }
    return `/api/v1/payments?${qs.toString()}`;
  }, [filters, page]);

  const { state, data, error, refetch } = useApiQuery<PaymentsResponse>(path);
  const rows = data?.data ?? [];
  const meta = data?.meta;
  const tableState = state === "success" ? (rows.length ? "success" : "empty") : state;
  const filtered = Object.values(filters).some((v) => v.trim());

  function update(key: keyof typeof filters, value: string) {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
      />

      <form
        role="search"
        aria-label={t("filters.label")}
        className="bg-surface-container-low border-outline-variant/60 grid grid-cols-2 gap-2 rounded-2xl border p-3 md:grid-cols-4 xl:grid-cols-9"
        onSubmit={(e) => e.preventDefault()}
      >
        <label className="col-span-2 flex flex-col gap-1 text-xs md:col-span-2">
          <span className="text-on-surface-variant">{t("filters.search")}</span>
          <input className={FIELD} value={filters.search} onChange={(e) => update("search", e.target.value)} />
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.status")}</span>
          <select className={FIELD} value={filters.status} onChange={(e) => update("status", e.target.value)}>
            <option value="">{t("filters.all")}</option>
            {COLLECTION_STATUSES.map((s) => (
              <option key={s} value={s}>
                {status("collection", s)}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.type")}</span>
          <select
            className={FIELD}
            value={filters.transaction_type}
            onChange={(e) => update("transaction_type", e.target.value)}
          >
            <option value="">{t("filters.all")}</option>
            <option value="COLLECTION">{t("types.COLLECTION")}</option>
            <option value="CAPTIVE_PORTAL">{t("types.CAPTIVE_PORTAL")}</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.provider")}</span>
          <select
            className={FIELD}
            value={filters.payment_provider}
            onChange={(e) => update("payment_provider", e.target.value)}
          >
            <option value="">{t("filters.all")}</option>
            {Object.entries(PROVIDER_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.from")}</span>
          <input type="date" className={FIELD} value={filters.date_from} onChange={(e) => update("date_from", e.target.value)} />
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.to")}</span>
          <input type="date" className={FIELD} value={filters.date_to} onChange={(e) => update("date_to", e.target.value)} />
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.minAmount")}</span>
          <input
            inputMode="decimal"
            className={FIELD}
            value={filters.amount_min}
            onChange={(e) => update("amount_min", e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs">
          <span className="text-on-surface-variant">{t("filters.maxAmount")}</span>
          <input
            inputMode="decimal"
            className={FIELD}
            value={filters.amount_max}
            onChange={(e) => update("amount_max", e.target.value)}
          />
        </label>
      </form>

      {/* Phones: cards. Tablet and up: the full table. */}
      <ul className="flex flex-col gap-2 md:hidden" aria-label="Payments">
        {tableState === "success" &&
          rows.map((r) => (
            <li key={r.id} className="bg-surface-container-low border-outline-variant/60 rounded-xl border p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <MoneyDisplay amount={r.amount} />
                <StatusCell status={r.status} />
              </div>
              <p className="text-on-surface-variant mt-1 font-mono text-xs">{r.reference}</p>
              <p className="text-on-surface-variant mt-1 text-xs">
                {labels.source(r.transaction_type)} · {labels.provider(r.payment_provider)} · {r.payer_phone_masked ?? "—"}
              </p>
              <p className="text-on-surface-variant mt-1 text-xs">
                {formatDateTime(r.created_at)} · {t("accessPrefix", { status: labels.access(r) })}
              </p>
            </li>
          ))}
      </ul>

      <div className={tableState === "success" ? "hidden md:block" : ""}>
        <DataTable<PaymentRow>
          columns={columns}
          rows={rows}
          state={tableState}
          emptyState={{
            icon: <Receipt size={28} />,
            title: filtered ? t("emptyFiltered") : t("empty"),
            description: filtered
              ? t("emptyFilteredBody")
              : t("emptyBody"),
          }}
          errorState={{ title: t("loadError"), description: error?.message, onRetry: refetch }}
        />
      </div>

      {meta && meta.total_pages > 1 && (
        <nav className="flex items-center justify-between text-sm" aria-label="Pagination">
          <span className="text-on-surface-variant">
            Page {meta.page} of {meta.total_pages} · {meta.total} payments
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              className="border-outline-variant rounded-lg border px-3 py-1.5 disabled:opacity-50"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
            >
              Previous
            </button>
            <button
              type="button"
              className="border-outline-variant rounded-lg border px-3 py-1.5 disabled:opacity-50"
              disabled={page >= meta.total_pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
