"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowRight, Lock, Plus, Router as RouterIcon, ServerCog, ShieldCheck, Wifi } from "lucide-react";
import { DataTable, EmptyState, LoadingSkeleton, PageHeader } from "@infinity-radius/ui";
import type { ApiEnvelope, ApiListEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import type { AccessPointOverview, LiveSessionPage, RouterOverview } from "@/lib/network";
import { accessPointStatus, routerStatus, type DeviceStatus } from "@/lib/device-status";
import { InfoBanner, KpiTile } from "@/components/network/network-ui";
import { DeviceStatusBadge } from "@/components/network/device-status-badge";

interface DeviceRow {
  id: string;
  href: string;
  name: string;
  kind: "router" | "mikrotik" | "tp_link_omada" | "other";
  site: string | null;
  status: DeviceStatus;
  lastSeen: string | null;
}

export default function NetworkOverviewPage() {
  const t = useTranslations("network.overview");
  const tn = useTranslations("network");
  const routers = useApiQuery<ApiEnvelope<RouterOverview>>("/api/v1/routers/overview");
  const aps = useApiQuery<ApiEnvelope<AccessPointOverview>>("/api/v1/access-points");
  const sessions = useApiQuery<ApiEnvelope<LiveSessionPage>>("/api/v1/sessions/live?page_size=1");
  const pppoe = useApiQuery<ApiListEnvelope<{ id: string }>>("/api/v1/pppoe?page_size=1");

  const r = routers.data?.data ?? null;
  const a = aps.data?.data ?? null;
  const s = sessions.data?.data ?? null;
  const agent = r?.summary.network_agent_configured ?? false;
  const accounting = r?.summary.accounting_connected ?? s?.summary.accounting_connected ?? false;
  const apLive = new Map((a?.vendors ?? []).map((v) => [v.vendor, v.live_status === "supported"]));

  const devices: DeviceRow[] = [
    ...(r?.items ?? []).map<DeviceRow>((row) => ({
      id: `r-${row.id}`,
      href: `/dashboard/network/routers/${row.id}`,
      name: row.name,
      kind: "router",
      site: row.location_name,
      status: routerStatus(row, agent),
      lastSeen: row.last_seen_at,
    })),
    ...(a?.items ?? []).map<DeviceRow>((ap) => ({
      id: `a-${ap.id}`,
      href: "/dashboard/network/access-points",
      name: ap.name,
      kind: ap.vendor,
      site: ap.location_name,
      status: accessPointStatus(ap, apLive.get(ap.vendor) ?? false),
      lastSeen: ap.last_seen_at,
    })),
  ];

  const loading = routers.state === "loading" && !r;
  const dash = "—";

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <Link
            href="/dashboard/network/devices/add"
            className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold"
          >
            <Plus size={16} aria-hidden /> {t("addDevice")}
          </Link>
        }
      />

      {r && (!agent || !accounting) && (
        <InfoBanner tone="warning" icon={<ServerCog size={16} />} title={t("infraMissingTitle")}>
          {t("infraMissingBody")}
        </InfoBanner>
      )}

      <section aria-label={t("title")} className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <KpiTile label={t("kpi.routers")} value={r ? r.summary.total : dash} />
        <KpiTile
          label={t("kpi.onlineRouters")}
          value={r ? (agent ? r.summary.online : t("unavailable")) : dash}
          tone={r && !agent ? "muted" : "default"}
          hint={r && !agent ? t("needsAgent") : undefined}
        />
        <KpiTile label={t("kpi.accessPoints")} value={a ? a.summary.total : dash} />
        <KpiTile
          label={t("kpi.onlineAps")}
          value={a ? (a.summary.total > 0 && a.summary.unknown === a.summary.total ? t("unavailable") : a.summary.online) : dash}
          tone={a && a.summary.total > 0 && a.summary.unknown === a.summary.total ? "muted" : "default"}
        />
        <KpiTile
          label={t("kpi.activeSessions")}
          value={s ? (s.summary.accounting_connected ? s.summary.active : t("unavailable")) : dash}
          tone={s && !s.summary.accounting_connected ? "muted" : "default"}
          hint={s && !s.summary.accounting_connected ? t("needsAccounting") : undefined}
        />
        <KpiTile label={t("kpi.pppoeUsers")} value={pppoe.data ? pppoe.data.meta.total : dash} />
        <KpiTile
          label={t("kpi.radius")}
          value={r ? (accounting ? t("connected") : t("setupRequired")) : dash}
          tone={r ? (accounting ? "success" : "warning") : "default"}
        />
        <KpiTile
          label={t("kpi.agent")}
          value={r ? (agent ? t("connected") : t("setupRequired")) : dash}
          tone={r ? (agent ? "success" : "warning") : "default"}
        />
      </section>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <section className="bg-surface-container-lowest border-outline-variant/30 flex min-w-0 flex-col gap-3 rounded-2xl border p-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-on-surface text-sm font-bold">{t("devicesTitle")}</h2>
            <Link href="/dashboard/network/routers" className="text-primary inline-flex items-center gap-1 text-xs font-semibold">
              {t("viewAll")} <ArrowRight size={14} aria-hidden />
            </Link>
          </div>
          {loading ? (
            <LoadingSkeleton className="h-40 w-full rounded-xl" />
          ) : devices.length === 0 ? (
            <EmptyState icon={<RouterIcon size={24} />} title={t("emptyTitle")} description={t("emptyBody")} />
          ) : (
            <DataTable<DeviceRow>
              rows={devices.slice(0, 12)}
              state="success"
              emptyState={{ title: t("emptyTitle") }}
              columns={[
                {
                  key: "name",
                  header: t("col.device"),
                  render: (d) => (
                    <Link href={d.href} className="text-on-surface inline-flex items-center gap-2 font-medium hover:underline">
                      {d.kind === "router" ? <RouterIcon size={14} aria-hidden /> : <Wifi size={14} aria-hidden />}
                      {d.name}
                    </Link>
                  ),
                },
                { key: "kind", header: t("col.type"), render: (d) => t(`type.${d.kind}`) },
                { key: "site", header: t("col.site"), render: (d) => d.site ?? dash },
                { key: "status", header: t("col.status"), render: (d) => <DeviceStatusBadge status={d.status} /> },
                {
                  key: "lastSeen",
                  header: t("col.lastSeen"),
                  render: (d) => (d.lastSeen ? formatDateTime(d.lastSeen) : tn("common.never")),
                },
              ]}
            />
          )}
        </section>

        <aside className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-4">
          <h2 className="text-on-surface flex items-center gap-2 text-sm font-bold">
            <ShieldCheck size={16} className="text-success" aria-hidden /> {t("topologyTitle")}
          </h2>
          <ol className="flex flex-col gap-1.5 text-sm" aria-label={t("topologyTitle")}>
            {(["platform", "agent", "tunnel", "devices"] as const).map((step, i) => (
              <li key={step} className="flex items-center gap-2">
                <span className="bg-surface-container-high text-on-surface-variant flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[0.65rem] font-bold">
                  {i + 1}
                </span>
                <span className="text-on-surface font-medium">{t(`topology.${step}`)}</span>
              </li>
            ))}
          </ol>
          <p className="text-on-surface-variant flex items-start gap-2 text-xs">
            <Lock size={13} className="mt-0.5 shrink-0" aria-hidden /> {t("topologyBody")}
          </p>
        </aside>
      </div>
    </div>
  );
}
