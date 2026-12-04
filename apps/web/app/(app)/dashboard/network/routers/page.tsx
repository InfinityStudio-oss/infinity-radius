"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { Info, Router as RouterIcon } from "lucide-react";
import { DataTable, ErrorState, LoadingSkeleton, PageHeader, SearchInput, StatusBadge } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import type { RouterOverview, RouterOverviewRow } from "@/lib/network";
import { InfoBanner, KpiTile, stateVariant } from "@/components/network/network-ui";

export default function RoutersPage() {
  const t = useTranslations("network.routers");
  const tn = useTranslations("network");
  const query = useApiQuery<ApiEnvelope<RouterOverview>>("/api/v1/routers/overview");
  const [search, setSearch] = useState("");
  const data = query.data?.data ?? null;

  const rows = useMemo(() => {
    const items = data?.items ?? [];
    const needle = search.trim().toLowerCase();
    if (!needle) return items;
    return items.filter((r) =>
      [r.name, r.model, r.location_name, r.management_ip].some((v) => v?.toLowerCase().includes(needle)),
    );
  }, [data, search]);

  const label = (value: string) => (tn.has(`state.${value}`) ? tn(`state.${value}`) : value);

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      actions={
        <Link href="/dashboard/network/routers/add" className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold">
          {t("add")}
        </Link>
      }
    />
  );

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

  const { summary } = data;
  return (
    <div className="flex flex-col gap-5">
      {header}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        <KpiTile label={t("kpi.total")} value={summary.total} />
        <KpiTile label={t("kpi.online")} value={summary.online} tone="success" />
        <KpiTile label={t("kpi.offline")} value={summary.offline} tone={summary.offline ? "danger" : "default"} />
        <KpiTile label={t("kpi.unknown")} value={summary.unknown} />
        <KpiTile
          label={t("kpi.setupIncomplete")}
          value={summary.setup_incomplete}
          tone={summary.setup_incomplete ? "warning" : "default"}
        />
      </div>

      {!summary.network_agent_configured && <InfoBanner icon={<Info size={16} />}>{t("agentNotConfigured")}</InfoBanner>}
      {!summary.accounting_connected && summary.total > 0 && (
        <InfoBanner icon={<Info size={16} />}>{t("accountingNotConnected")}</InfoBanner>
      )}

      <SearchInput
        placeholder={t("searchPlaceholder")}
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        containerClassName="max-w-md"
      />

      <DataTable<RouterOverviewRow>
        rows={rows}
        state={rows.length === 0 ? "empty" : "success"}
        emptyState={{ icon: <RouterIcon size={28} />, title: t("empty"), description: search ? undefined : t("emptyBody") }}
        columns={[
          {
            key: "name",
            header: t("columns.router"),
            render: (r) => (
              <Link href={`/dashboard/network/routers/${r.id}`} className="group block min-w-0">
                <span className="text-on-surface group-hover:text-primary font-semibold">{r.name}</span>
                <span className="text-on-surface-variant block font-mono text-xs">
                  {[r.model, r.management_ip].filter(Boolean).join(" · ") || "—"}
                </span>
              </Link>
            ),
          },
          { key: "site", header: t("columns.site"), render: (r) => r.location_name ?? "—" },
          {
            key: "status",
            header: t("columns.status"),
            render: (r) => <StatusBadge variant={stateVariant(r.status)} label={label(r.status)} />,
          },
          {
            key: "sessions",
            header: t("columns.sessions"),
            align: "right",
            render: (r) =>
              r.active_sessions === null ? (
                <span className="text-on-surface-variant text-xs">{tn("common.notConnected")}</span>
              ) : (
                r.active_sessions
              ),
          },
          {
            key: "radius",
            header: t("columns.radius"),
            render: (r) => <StatusBadge variant={stateVariant(r.radius_state)} label={label(r.radius_state)} />,
          },
          {
            key: "hotspot",
            header: t("columns.hotspot"),
            render: (r) => <StatusBadge variant={stateVariant(r.hotspot_state)} label={label(r.hotspot_state)} />,
          },
          {
            key: "agent",
            header: t("columns.agent"),
            render: (r) => (
              <StatusBadge variant={stateVariant(r.network_agent_state)} label={label(r.network_agent_state)} />
            ),
          },
          { key: "aps", header: t("columns.aps"), align: "right", render: (r) => r.access_point_count },
          {
            key: "last_seen_at",
            header: t("columns.lastSeen"),
            render: (r) => formatDateTime(r.last_seen_at, tn("common.never")),
          },
        ]}
      />
    </div>
  );
}
