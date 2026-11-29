"use client";

import { ErrorState, MetricCard, PageHeader } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";

interface ReconciliationHealth {
  last_run_at: string | null;
  minutes_since_last_run: number | null;
  last_scanned: number | null;
  last_resolved: number | null;
  last_still_pending: number | null;
  last_failed: number | null;
  last_alerted: number | null;
  currently_processing: number;
  currently_ambiguous: number;
}

export default function ReconciliationPage() {
  const t = useTranslations("admin.reconciliation");
  const { state, data, error, refetch } = useApiQuery<{ data: ReconciliationHealth }>(
    "/api/v1/super-admin/reconciliation-health",
  );
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
    />
  );

  if (state === "error") {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <ErrorState title={t("loadError")} description={error?.message} onRetry={refetch} />
      </div>
    );
  }

  const h = data?.data;
  const status = h ? "ok" : "no_data";
  const neverRan = h && !h.last_run_at;

  return (
    <div className="flex flex-col gap-6">
      {header}
      {neverRan && (
        <p role="status" className="bg-surface-container-low border-outline-variant/60 text-on-surface-variant rounded-xl border px-4 py-3 text-sm">
          {t("neverRan")}
        </p>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label={t("lastRun")}
          status={status}
          value={h?.last_run_at ? formatDateTime(h.last_run_at) : t("never")}
          caption={
            h?.minutes_since_last_run !== null && h?.minutes_since_last_run !== undefined
              ? t("minAgo", { minutes: Math.round(h.minutes_since_last_run) })
              : undefined
          }
        />
        <MetricCard label={t("checked")} status={status} value={h?.last_scanned ?? "—"} />
        <MetricCard label={t("resolved")} status={status} value={h?.last_resolved ?? "—"} />
        <MetricCard label={t("stillPending")} status={status} value={h?.last_still_pending ?? "—"} />
        <MetricCard label={t("failed")} status={status} value={h?.last_failed ?? "—"} />
        <MetricCard label={t("alerts")} status={status} value={h?.last_alerted ?? "—"} />
        <MetricCard label={t("processing")} accent="secondary" status={status} value={h?.currently_processing} />
        <MetricCard label={t("ambiguous")} accent="tertiary" status={status} value={h?.currently_ambiguous} />
      </div>
    </div>
  );
}
