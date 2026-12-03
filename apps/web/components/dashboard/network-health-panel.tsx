"use client";

import { useTranslations } from "next-intl";

import Link from "next/link";
import { PlugZap, Router as RouterIcon } from "lucide-react";
import {
  DashboardListSkeleton,
  EmptyState,
  ErrorState,
  RouterHealthCard,
  type RouterStatus,
} from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import type { DashboardSummary } from "@/components/dashboard/dashboard-summary-cards";

interface RouterHealthRow {
  id: string;
  name: string;
  status: string;
  last_seen_at: string | null;
  active_users: number | null;
  latency_ms: number | null;
  cpu_load_pct: number | null;
  uptime_seconds: number | null;
}

interface RouterHealthResponse {
  success: boolean;
  data: RouterHealthRow[];
}

function formatUptime(seconds: number | null): string | null {
  if (seconds === null) return null;
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  return `${days}d ${hours}h`;
}

function formatLastSeen(iso: string | null): string | null {
  if (iso === null) return null;
  return new Date(iso).toLocaleString("en-TZ", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "Africa/Dar_es_Salaam",
  });
}

/** Real per-router status from the database, plus whatever live telemetry
 * actually exists (none yet — see GET /api/v1/routers/health) rendered
 * honestly as "Unavailable" rather than invented. */
export function NetworkHealthPanel() {
  const t = useTranslations("dashboard.widgets");
  const { state, data, error, refetch } =
    useApiQuery<RouterHealthResponse>("/api/v1/routers/health");
  const summary = useApiQuery<{ success: boolean; data: DashboardSummary }>("/api/v1/dashboard/summary");
  // Unknown until the summary loads — only an explicit false shows the notice.
  const monitoringConfigured = summary.data?.data.network_monitoring_configured;

  if (state === "loading") return <DashboardListSkeleton rows={4} />;

  if (state === "error" || !data) {
    return (
      <ErrorState
        title={t("healthError")}
        description={error?.message}
        onRetry={refetch}
      />
    );
  }

  const routers = data.data;
  const notConnected =
    monitoringConfigured === false ? (
      <div className="border-warning/40 bg-warning/5 flex items-start gap-2 rounded-lg border px-3 py-2" role="status">
        <PlugZap size={16} className="text-warning mt-0.5 shrink-0" aria-hidden="true" />
        <div>
          <p className="text-on-surface text-sm font-semibold">{t("monitoringNotConnected")}</p>
          <p className="text-on-surface-variant text-xs">{t("monitoringNotConnectedBody")}</p>
        </div>
      </div>
    ) : null;

  if (routers.length === 0) {
    return (
      <div className="flex flex-col gap-3">
        {notConnected}
        <EmptyState
          icon={<RouterIcon size={24} />}
          title={t("noRouters")}
          description={t("noRoutersBody")}
          action={
            <Link href="/dashboard/network/routers/add" className="text-primary text-sm font-semibold hover:underline">
              {t("addRouter")}
            </Link>
          }
        />
      </div>
    );
  }

  const online = routers.filter((r) => r.status === "online").length;
  const offline = routers.filter((r) => r.status === "offline").length;
  const lastHeartbeat =
    routers
      .map((r) => r.last_seen_at)
      .filter((v): v is string => v !== null)
      .sort()
      .at(-1) ?? null;

  return (
    <div className="flex flex-col gap-2">
      {notConnected}
      <dl className="grid grid-cols-3 gap-2 text-center">
        {[
          { label: t("total"), value: routers.length },
          { label: t("online"), value: online },
          { label: t("offline"), value: offline },
        ].map((stat) => (
          <div key={stat.label} className="bg-surface-container rounded-lg px-2 py-1.5">
            <dt className="text-on-surface-variant text-[11px] font-medium">{stat.label}</dt>
            <dd className="text-on-surface text-base font-semibold tabular-nums">{stat.value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-on-surface-variant text-xs">
        {t("lastHeartbeat")}: {formatLastSeen(lastHeartbeat) ?? t("never")}
      </p>
      {routers.map((router) => (
        <RouterHealthCard
          key={router.id}
          name={router.name}
          status={router.status as RouterStatus}
          stats={[
            { label: t("activeUsers"), value: router.active_users },
            { label: t("latency"), value: router.latency_ms !== null ? `${router.latency_ms}ms` : null },
            { label: t("cpuLoad"), value: router.cpu_load_pct !== null ? `${router.cpu_load_pct}%` : null },
            { label: t("uptime"), value: formatUptime(router.uptime_seconds) },
            { label: t("lastSeen"), value: formatLastSeen(router.last_seen_at) },
          ]}
        />
      ))}
    </div>
  );
}
