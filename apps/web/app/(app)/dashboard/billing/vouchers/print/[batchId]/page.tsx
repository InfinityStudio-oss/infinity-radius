"use client";

import { use } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowLeft, Lock, Printer } from "lucide-react";
import { ErrorState, LoadingSkeleton, PageHeader } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatBytes } from "@/lib/format";
import { speedDisplay } from "@/lib/package-format";
import { useFormatValidity } from "@/lib/use-format-validity";

interface PrintBatch {
  batch_id: string;
  tenant_name: string;
  tenant_logo_url: string | null;
  support_phone: string | null;
  package_name: string;
  price_tzs: string;
  duration_minutes: number | null;
  bytes_limit: number | null;
  download_speed_kbps: number | null;
  upload_speed_kbps: number | null;
  codes: { id: string; code: string }[];
}

/**
 * Printable cards, tenant-branded (the ISP's name/logo, not ours). No QR
 * code: a QR would carry the voucher code itself — a bearer credential —
 * and adds nothing over typing a 10-character code on the portal.
 */
export default function VoucherPrintPage({ params }: { params: Promise<{ batchId: string }> }) {
  const { batchId } = use(params);
  const t = useTranslations("lists.vouchers.printPage");
  const tn = useTranslations("network.common");
  const formatValidity = useFormatValidity();
  const query = useApiQuery<ApiEnvelope<PrintBatch>>(`/api/v1/vouchers/batches/${encodeURIComponent(batchId)}/print`);
  const data = query.data?.data ?? null;

  const back = (
    <Link href="/dashboard/billing/vouchers" className="text-primary inline-flex items-center gap-1 text-sm font-semibold">
      <ArrowLeft size={14} aria-hidden /> {t("back")}
    </Link>
  );

  if (!data) {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} actions={back} />
        {query.state === "error" ? (
          <ErrorState title={tn("loadError")} description={query.error?.message} onRetry={query.refetch} />
        ) : (
          <LoadingSkeleton className="h-72 w-full rounded-2xl" />
        )}
      </div>
    );
  }

  const validity = formatValidity(data.duration_minutes);
  const speed = speedDisplay(data.download_speed_kbps);

  return (
    <div className="flex flex-col gap-5">
      {/* Only the card sheet prints; the app shell around it does not. */}
      <style>{`@media print {
        body * { visibility: hidden !important; }
        #voucher-sheet, #voucher-sheet * { visibility: visible !important; }
        #voucher-sheet { position: absolute; inset: 0; padding: 8mm; }
        @page { margin: 8mm; }
      }`}</style>
      <PageHeader
        title={t("title")}
        description={t("summary", { count: data.codes.length, package: data.package_name })}
        actions={
          <div className="flex items-center gap-3">
            {back}
            <button
              type="button"
              disabled={data.codes.length === 0}
              onClick={() => window.print()}
              className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold disabled:opacity-40"
            >
              <Printer size={16} aria-hidden /> {t("printNow")}
            </button>
          </div>
        }
      />
      <p className="text-on-surface-variant flex items-start gap-2 text-xs">
        <Lock size={13} className="mt-0.5 shrink-0" aria-hidden /> {t("securityNote")}
      </p>

      {data.codes.length === 0 ? (
        <p className="text-on-surface-variant text-sm">{t("nothing")}</p>
      ) : (
        <div id="voucher-sheet" className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 print:grid-cols-3 print:gap-2">
          {data.codes.map((c) => (
            <article
              key={c.id}
              className="flex break-inside-avoid flex-col gap-2 rounded-xl border border-dashed border-neutral-400 bg-white p-3 text-neutral-900"
            >
              <header className="flex items-center gap-2">
                {data.tenant_logo_url && (
                  // eslint-disable-next-line @next/next/no-img-element -- tenant-hosted logo URL
                  <img src={data.tenant_logo_url} alt="" className="h-7 w-7 rounded object-contain" />
                )}
                <span className="truncate text-sm font-bold">{data.tenant_name}</span>
              </header>
              <div>
                <p className="text-[0.625rem] font-semibold uppercase tracking-wide text-neutral-500">{t("code")}</p>
                <p className="font-mono text-xl font-bold tracking-widest">{c.code}</p>
              </div>
              <dl className="grid grid-cols-3 gap-1 text-[0.6875rem]">
                <div>
                  <dt className="text-neutral-500">{t("validFor")}</dt>
                  <dd className="font-semibold">{validity ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-neutral-500">{t("speed")}</dt>
                  <dd className="font-semibold">{speed ?? "—"}</dd>
                </div>
                <div>
                  <dt className="text-neutral-500">{t("data")}</dt>
                  <dd className="font-semibold">{data.bytes_limit ? formatBytes(data.bytes_limit) : t("unlimited")}</dd>
                </div>
              </dl>
              <p className="text-[0.6875rem] font-semibold">{data.package_name}</p>
              <p className="text-[0.6875rem] text-neutral-600">{t("howTo")}</p>
              {data.support_phone && (
                <p className="text-[0.6875rem] font-semibold">{t("support", { phone: data.support_phone })}</p>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
