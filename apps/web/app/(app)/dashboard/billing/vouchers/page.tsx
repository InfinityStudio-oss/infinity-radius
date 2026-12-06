"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Ban, Plus, Printer, Ticket } from "lucide-react";
import { ConfirmationDialog, FilterBar, FilterPill } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { GenerateVouchersDialog } from "@/components/billing/generate-vouchers-dialog";
import { NoticeBar } from "@/components/network/network-ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { formatBytes, formatDate } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";
import { FRONTLINE, MANAGEMENT } from "@/components/workspace/nav-config";

type Lifecycle = "AVAILABLE" | "REDEEMED" | "ACTIVE" | "EXPIRED" | "REVOKED";

interface VoucherRow {
  id: string;
  batch_id: string;
  code: string;
  status: string;
  lifecycle: Lifecycle | null;
  package_name: string | null;
  customer_name: string | null;
  redeemed_at: string | null;
  expires_at: string | null;
  bytes_used: number | null;
  created_at: string;
}

interface BatchRow {
  id: string;
  quantity: number;
  prefix: string | null;
  created_at: string;
}

const LIFECYCLE_CLASS: Record<Lifecycle, string> = {
  AVAILABLE: "bg-primary/10 text-primary",
  REDEEMED: "bg-warning/10 text-warning",
  ACTIVE: "bg-success/10 text-success",
  EXPIRED: "bg-surface-container-high text-on-surface-variant",
  REVOKED: "bg-danger/10 text-danger",
};

/** Stored status a filter maps to. Redeemed covers active + expired-by-use. */
const FILTERS: { key: string; status: string | null; label: Lifecycle | "all" }[] = [
  { key: "all", status: null, label: "all" },
  { key: "available", status: "UNUSED", label: "AVAILABLE" },
  { key: "redeemed", status: "USED", label: "REDEEMED" },
  { key: "expired", status: "EXPIRED", label: "EXPIRED" },
  { key: "revoked", status: "VOID", label: "REVOKED" },
];

function LifecycleBadge({ value }: { value: Lifecycle }) {
  const t = useTranslations("lists.vouchers");
  return (
    <span
      title={t(`lifecycleHelp.${value}`)}
      className={`inline-flex rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold ${LIFECYCLE_CLASS[value]}`}
    >
      {t(`lifecycle.${value}`)}
    </span>
  );
}

function RecentBatches({ version, canPrint }: { version: number; canPrint: boolean }) {
  const t = useTranslations("lists.vouchers");
  const { state, data } = useApiQuery<{ data: BatchRow[]; meta: { total: number } }>(
    `/api/v1/vouchers/batches?page_size=5&v=${version}`,
  );
  if (state !== "success" || !data || data.data.length === 0) return null;
  return (
    <section
      aria-label={t("recentBatches", { total: data.meta.total })}
      className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-4"
    >
      <h2 className="text-on-surface text-sm font-semibold">{t("recentBatches", { total: data.meta.total })}</h2>
      <ul className="mt-2 flex flex-col gap-1 text-sm">
        {data.data.map((b) => (
          <li key={b.id} className="text-on-surface-variant flex items-center justify-between gap-2">
            <span>
              {b.prefix ? <span className="font-mono">{b.prefix}</span> : t("batch")} · {t("codes", { count: b.quantity })}
            </span>
            <span className="flex items-center gap-3">
              <span>{formatDate(b.created_at)}</span>
              {canPrint && (
                <Link
                  href={`/dashboard/billing/vouchers/print/${b.id}`}
                  className="text-primary inline-flex items-center gap-1 font-semibold"
                >
                  <Printer size={14} aria-hidden /> {t("print")}
                </Link>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function LifecycleLegend() {
  const t = useTranslations("lists.vouchers");
  return (
    <details className="text-on-surface-variant text-xs">
      <summary className="cursor-pointer font-semibold">{t("lifecycleTitle")}</summary>
      <dl className="mt-2 grid gap-1.5 sm:grid-cols-2">
        {(Object.keys(LIFECYCLE_CLASS) as Lifecycle[]).map((l) => (
          <div key={l} className="flex items-start gap-2">
            <dt className="shrink-0">
              <LifecycleBadge value={l} />
            </dt>
            <dd>{t(`lifecycleHelp.${l}`)}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export default function VouchersPage() {
  const t = useTranslations("lists.vouchers");
  const { token } = useAccessToken();
  const me = useCurrentUser();
  const roles = me.state === "success" ? (me.data?.data.roles ?? []) : [];
  const canGenerate = roles.some((r) => FRONTLINE.includes(r));
  const canRevoke = roles.some((r) => MANAGEMENT.includes(r));
  const [filter, setFilter] = useState("all");
  const [version, setVersion] = useState(0);
  const [generating, setGenerating] = useState(false);
  const [revoking, setRevoking] = useState<VoucherRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  const status = FILTERS.find((f) => f.key === filter)?.status ?? null;
  const query = useMemo<Record<string, string> | undefined>(() => (status ? { status } : undefined), [status]);

  async function revoke() {
    if (!revoking) return;
    setBusy(true);
    try {
      await apiMutate(`/api/v1/vouchers/codes/${revoking.id}/revoke`, { accessToken: token });
      setNotice({ tone: "success", text: t("revokedNotice") });
      setVersion((v) => v + 1);
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError && err.message ? err.message : t("revokeError") });
    } finally {
      setBusy(false);
      setRevoking(null);
    }
  }

  return (
    <>
      <ApiListPage<VoucherRow>
        key={`${version}-${filter}`}
        title={t("title")}
        description={t("description")}
        apiPath="/api/v1/vouchers/codes"
        query={query}
        searchPlaceholder={t("search")}
        actions={
          canGenerate && (
            <button
              type="button"
              onClick={() => setGenerating(true)}
              className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold"
            >
              <Plus size={16} aria-hidden /> {t("generate")}
            </button>
          )
        }
        columns={[
          { key: "code", header: t("code"), render: (r) => <span className="font-mono text-xs">{r.code}</span> },
          { key: "package", header: t("package"), render: (r) => r.package_name ?? "—" },
          { key: "lifecycle", header: t("status"), render: (r) => (r.lifecycle ? <LifecycleBadge value={r.lifecycle} /> : "—") },
          { key: "customer", header: t("customer"), render: (r) => r.customer_name ?? "—" },
          { key: "created_at", header: t("created"), render: (r) => formatDate(r.created_at) },
          { key: "redeemed_at", header: t("redeemed"), render: (r) => (r.redeemed_at ? formatDateTime(r.redeemed_at) : "—") },
          { key: "expires_at", header: t("expires"), render: (r) => (r.expires_at ? formatDateTime(r.expires_at) : "—") },
          { key: "usage", header: t("usage"), align: "right", render: (r) => (r.bytes_used === null ? "—" : formatBytes(r.bytes_used)) },
          {
            key: "actions",
            header: t("actions"),
            align: "right",
            render: (r) =>
              r.lifecycle === "AVAILABLE" ? (
                <span className="inline-flex items-center gap-3">
                  {canGenerate && (
                    <Link
                      href={`/dashboard/billing/vouchers/print/${r.batch_id}`}
                      className="text-primary inline-flex items-center gap-1 text-sm font-semibold"
                    >
                      <Printer size={14} aria-hidden /> {t("print")}
                    </Link>
                  )}
                  {canRevoke && (
                    <button
                      type="button"
                      onClick={() => setRevoking(r)}
                      className="text-danger inline-flex items-center gap-1 text-sm font-semibold"
                      aria-label={`${t("revoke")} ${r.code}`}
                    >
                      <Ban size={14} aria-hidden /> {t("revoke")}
                    </button>
                  )}
                </span>
              ) : null,
          },
        ]}
        emptyIcon={<Ticket size={28} />}
        emptyTitle={t("empty")}
        emptyDescription={t("emptyBody")}
      >
        <NoticeBar notice={notice} />
        <FilterBar>
          {FILTERS.map((f) => (
            <FilterPill key={f.key} active={filter === f.key} onClick={() => setFilter(f.key)}>
              {f.label === "all" ? t("filterAll") : t(`lifecycle.${f.label}`)}
            </FilterPill>
          ))}
        </FilterBar>
        <LifecycleLegend />
        <RecentBatches version={version} canPrint={canGenerate} />
      </ApiListPage>

      {generating && (
        <GenerateVouchersDialog
          onClose={() => setGenerating(false)}
          onGenerated={(_batchId, count) => {
            setGenerating(false);
            setNotice({ tone: "success", text: t("generatedNotice", { count }) });
            setVersion((v) => v + 1);
          }}
        />
      )}

      <ConfirmationDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title={t("revokeTitle")}
        description={revoking ? t("revokeBody", { code: revoking.code }) : undefined}
        confirmLabel={t("revoke")}
        destructive
        busy={busy}
        onConfirm={revoke}
      />
    </>
  );
}
