"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Activity, Info } from "lucide-react";
import {
  DataTable,
  ErrorState,
  FilterBar,
  FilterPill,
  LoadingSkeleton,
  SearchInput,
  StatusBadge,
} from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatBytes } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";
import {
  formatSessionDuration,
  queryString,
  type LiveSessionPage,
  type LiveSessionRow,
  type RouterOverview,
} from "@/lib/network";
import { InfoBanner, KpiTile, stateVariant } from "@/components/network/network-ui";

const PAGE_SIZE = 25;

/**
 * Sessions from RADIUS accounting. Until accounting has written a single
 * row for the tenant the API says so (`accounting_connected: false`) and
 * this shows a "not connected" state — never a table of zeros pretending
 * nobody is online.
 */
export function LiveSessionsTable({
  routerId,
  compact = false,
  emptyTitle,
}: {
  routerId?: string;
  compact?: boolean;
  emptyTitle?: string;
}) {
  const t = useTranslations("network.sessions");
  const tn = useTranslations("network");
  const [state, setState] = useState<"" | "active" | "closed">("active");
  const [routerFilter, setRouterFilter] = useState(routerId ?? "");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);

  const query = useApiQuery<ApiEnvelope<LiveSessionPage>>(
    `/api/v1/sessions/live${queryString({
      state,
      router_id: routerId ?? routerFilter,
      search: search.trim(),
      page,
      page_size: PAGE_SIZE,
    })}`,
  );
  const routers = useApiQuery<ApiEnvelope<RouterOverview>>(routerId ? null : "/api/v1/routers/overview");
  const data = query.data?.data ?? null;

  if (!data) {
    return query.state === "error" ? (
      <ErrorState
        title={tn("common.loadError")}
        description={query.error?.status === 403 ? tn("common.noAccess") : query.error?.message}
        onRetry={query.refetch}
      />
    ) : (
      <LoadingSkeleton className="h-60 w-full rounded-2xl" />
    );
  }

  if (!data.summary.accounting_connected) {
    return (
      <InfoBanner icon={<Info size={16} />} title={t("notConnectedTitle")}>
        {t("notConnectedBody")}
      </InfoBanner>
    );
  }

  const pages = Math.max(1, Math.ceil(data.total / data.page_size));

  return (
    <div className="flex flex-col gap-4">
      {!compact && (
        <div className="grid grid-cols-2 gap-3 sm:max-w-md">
          <KpiTile label={t("kpi.active")} value={data.summary.active} tone="success" />
          <KpiTile label={t("kpi.closed")} value={data.summary.closed} />
        </div>
      )}
      <div className="flex flex-col gap-3">
        <SearchInput
          placeholder={t("searchPlaceholder")}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          containerClassName="max-w-md"
        />
        <FilterBar>
          <span className="text-on-surface-variant text-xs font-semibold">{t("filters.state")}</span>
          {(["active", "closed", ""] as const).map((s) => (
            <FilterPill
              key={s || "all"}
              active={state === s}
              onClick={() => {
                setState(s);
                setPage(1);
              }}
            >
              {s ? tn(`state.${s}`) : tn("common.all")}
            </FilterPill>
          ))}
          {!routerId && (routers.data?.data.items.length ?? 0) > 1 && (
            <select
              aria-label={t("filters.router")}
              value={routerFilter}
              onChange={(e) => {
                setRouterFilter(e.target.value);
                setPage(1);
              }}
              className="bg-surface-container-low border-outline-variant/50 text-on-surface ml-2 rounded-full border px-3 py-1 text-xs font-semibold"
            >
              <option value="">
                {t("filters.router")}: {tn("common.all")}
              </option>
              {routers.data?.data.items.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          )}
        </FilterBar>
      </div>

      <DataTable<LiveSessionRow>
        rows={data.items}
        state={data.items.length === 0 ? "empty" : "success"}
        emptyState={{ icon: <Activity size={28} />, title: emptyTitle ?? t("empty"), description: t("emptyBody") }}
        columns={[
          {
            key: "customer",
            header: t("columns.customer"),
            render: (s) => (
              <div className="min-w-0">
                <p className="text-on-surface font-semibold">{s.customer_name ?? s.username ?? "—"}</p>
                <p className="text-on-surface-variant font-mono text-xs">{s.customer_phone ?? s.username ?? ""}</p>
              </div>
            ),
          },
          { key: "package", header: t("columns.package"), render: (s) => s.package_name ?? "—" },
          ...(routerId
            ? []
            : [
                {
                  key: "router",
                  header: t("columns.router"),
                  render: (s: LiveSessionRow) => (
                    <div className="text-sm">
                      <p>{s.router_name ?? "—"}</p>
                      <p className="text-on-surface-variant text-xs">{s.site_name ?? ""}</p>
                    </div>
                  ),
                },
              ]),
          {
            key: "ip",
            header: t("columns.ip"),
            render: (s) => (
              <div className="font-mono text-xs">
                <p>{s.ip_address ?? "—"}</p>
                <p className="text-on-surface-variant">{s.mac_address ?? ""}</p>
              </div>
            ),
          },
          { key: "started", header: t("columns.started"), render: (s) => formatDateTime(s.started_at, "—") },
          { key: "duration", header: t("columns.duration"), render: (s) => formatSessionDuration(s.duration_seconds) },
          {
            key: "data",
            header: t("columns.data"),
            align: "right",
            render: (s) => (
              <span title={`↓ ${formatBytes(s.bytes_in)} · ↑ ${formatBytes(s.bytes_out)}`}>{formatBytes(s.bytes_total)}</span>
            ),
          },
          {
            key: "state",
            header: t("columns.state"),
            render: (s) => (
              <StatusBadge variant={stateVariant(s.state)} label={tn.has(`state.${s.state}`) ? tn(`state.${s.state}`) : s.state} />
            ),
          },
        ]}
      />

      {pages > 1 && (
        <div className="flex items-center justify-end gap-3 text-sm">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            className="border-outline-variant/60 rounded-lg border px-3 py-1.5 font-semibold disabled:opacity-40"
          >
            {tn("common.previous")}
          </button>
          <span className="text-on-surface-variant">{tn("common.pageOf", { page, pages })}</span>
          <button
            type="button"
            disabled={page >= pages}
            onClick={() => setPage((p) => p + 1)}
            className="border-outline-variant/60 rounded-lg border px-3 py-1.5 font-semibold disabled:opacity-40"
          >
            {tn("common.next")}
          </button>
        </div>
      )}
    </div>
  );
}
