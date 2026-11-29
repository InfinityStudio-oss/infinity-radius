"use client";

import { ErrorState, MetricCard, PageHeader } from "@infinity-radius/ui";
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
  const { state, data, error, refetch } = useApiQuery<{ data: ReconciliationHealth }>(
    "/api/v1/super-admin/reconciliation-health",
  );
  const header = (
    <PageHeader
      title="Reconciliation"
      description="The automatic checks that confirm pending payments and withdrawals with the provider."
    />
  );

  if (state === "error") {
    return (
      <div className="flex flex-col gap-6">
        {header}
        <ErrorState title="Unable to load reconciliation health" description={error?.message} onRetry={refetch} />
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
          No reconciliation run has been recorded yet.
        </p>
      )}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="Last run"
          status={status}
          value={h?.last_run_at ? formatDateTime(h.last_run_at) : "Never"}
          caption={
            h?.minutes_since_last_run !== null && h?.minutes_since_last_run !== undefined
              ? `${Math.round(h.minutes_since_last_run)} min ago`
              : undefined
          }
        />
        <MetricCard label="Checked last run" status={status} value={h?.last_scanned ?? "—"} />
        <MetricCard label="Resolved last run" status={status} value={h?.last_resolved ?? "—"} />
        <MetricCard label="Still pending" status={status} value={h?.last_still_pending ?? "—"} />
        <MetricCard label="Failed last run" status={status} value={h?.last_failed ?? "—"} />
        <MetricCard label="Alerts raised" status={status} value={h?.last_alerted ?? "—"} />
        <MetricCard label="Processing now" accent="secondary" status={status} value={h?.currently_processing} />
        <MetricCard label="Ambiguous — needs review" accent="tertiary" status={status} value={h?.currently_ambiguous} />
      </div>
    </div>
  );
}
