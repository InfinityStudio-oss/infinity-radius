"use client";

import { useTranslations } from "next-intl";
import { CheckCircle2, CircleHelp, Wrench } from "lucide-react";
import { DataTable, ErrorState, LoadingSkeleton, PageHeader } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import type { RouterOverview, RouterOverviewRow } from "@/lib/network";
import { routerStatus } from "@/lib/device-status";
import { DeviceStatusBadge } from "@/components/network/device-status-badge";

type Result = "ok" | "missing" | "attention" | "none";

const RESULT_STYLE: Record<Result, { icon: typeof CheckCircle2; className: string }> = {
  ok: { icon: CheckCircle2, className: "text-success" },
  missing: { icon: Wrench, className: "text-warning" },
  attention: { icon: Wrench, className: "text-warning" },
  none: { icon: CircleHelp, className: "text-on-surface-variant" },
};

/**
 * Network health from real reports only. Checks never reveal a secret: the
 * RADIUS shared secret and WireGuard private key are reported only as
 * "configured / not configured".
 */
export default function NetworkHealthPage() {
  const t = useTranslations("network.health");
  const tn = useTranslations("network");
  const query = useApiQuery<ApiEnvelope<RouterOverview>>("/api/v1/routers/overview");
  const data = query.data?.data ?? null;
  const state = (value: string) => (tn.has(`state.${value}`) ? tn(`state.${value}`) : value);

  const header = <PageHeader title={t("title")} description={t("description")} />;
  if (!data) {
    return (
      <div className="flex flex-col gap-5">
        {header}
        {query.state === "error" ? (
          <ErrorState
            title={tn("common.loadError")}
            description={query.error?.status === 403 ? tn("common.noAccess") : query.error?.message}
            onRetry={query.refetch}
          />
        ) : (
          <LoadingSkeleton className="h-72 w-full rounded-2xl" />
        )}
      </div>
    );
  }

  const { summary, items } = data;
  const agent = summary.network_agent_configured;
  const done = items.filter((r) => r.provisioning_status === "completed").length;
  const checks: { key: string; result: Result; detail: string }[] = [
    { key: "agent", result: agent ? "ok" : "missing", detail: t(agent ? "explain.agentOk" : "explain.agentMissing") },
    {
      key: "radius",
      result: summary.accounting_connected ? "ok" : "missing",
      detail: t(summary.accounting_connected ? "explain.radiusOk" : "explain.radiusMissing"),
    },
    {
      key: "routers",
      result: summary.total === 0 ? "none" : !agent ? "missing" : summary.online === summary.total ? "ok" : "attention",
      detail: agent ? t("explain.routers", { online: summary.online, total: summary.total }) : t("explain.agentMissing"),
    },
    {
      key: "provisioning",
      result: summary.total === 0 ? "none" : done === summary.total ? "ok" : "attention",
      detail: t("explain.provisioning", { done, total: summary.total }),
    },
  ];

  return (
    <div className="flex flex-col gap-5">
      {header}

      <section aria-label={t("checks")} className="grid gap-3 sm:grid-cols-2">
        {checks.map((c) => {
          const { icon: Icon, className } = RESULT_STYLE[c.result];
          return (
            <div
              key={c.key}
              data-check={c.key}
              data-result={c.result}
              className="bg-surface-container-lowest border-outline-variant/30 flex items-start gap-3 rounded-xl border px-4 py-3"
            >
              <Icon size={18} className={`mt-0.5 shrink-0 ${className}`} aria-hidden />
              <div className="flex min-w-0 flex-col gap-0.5">
                <p className="text-on-surface text-sm font-semibold">
                  {t(`check.${c.key}`)} · <span className={className}>{t(`result.${c.result}`)}</span>
                </p>
                <p className="text-on-surface-variant text-xs">{c.detail}</p>
              </div>
            </div>
          );
        })}
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="text-on-surface text-sm font-bold">{t("perRouter")}</h2>
        <DataTable<RouterOverviewRow>
          rows={items}
          state={items.length === 0 ? "empty" : "success"}
          emptyState={{ title: t("emptyTitle"), description: t("emptyBody") }}
          columns={[
            { key: "name", header: t("col.router"), render: (r) => <span className="font-medium">{r.name}</span> },
            { key: "status", header: t("col.status"), render: (r) => <DeviceStatusBadge status={routerStatus(r, agent)} /> },
            { key: "wireguard", header: t("col.wireguard"), render: (r) => state(r.network_agent_state) },
            { key: "radius", header: t("col.radius"), render: (r) => state(r.radius_state) },
            { key: "hotspot", header: t("col.hotspot"), render: (r) => state(r.hotspot_state) },
            {
              key: "heartbeat",
              header: t("col.heartbeat"),
              render: (r) => (r.last_seen_at ? formatDateTime(r.last_seen_at) : tn("common.never")),
            },
          ]}
        />
      </section>
    </div>
  );
}
