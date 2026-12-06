"use client";

import { useMemo, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Info, PlugZap, RefreshCw, ServerCog, TriangleAlert } from "lucide-react";
import {
  ConfirmationDialog,
  DataTable,
  ErrorState,
  FilterBar,
  FilterPill,
  LoadingSkeleton,
  SearchInput,
} from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatBytes } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";
import {
  disconnectTarget,
  formatSessionDuration,
  type UnifiedLiveSessions as Live,
  type UnifiedSessionRow as Row,
} from "@/lib/network";
import { InfoBanner, KpiTile, Modal, NoticeBar, fieldClass } from "@/components/network/network-ui";

const PAGE_SIZE = 25;

function TypeChip({ type }: { type: Row["access_type"] }) {
  const t = useTranslations("network.unified.type");
  return (
    <span
      className={`inline-flex rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold ${
        type === "pppoe" ? "bg-secondary/10 text-secondary" : "bg-primary/10 text-primary"
      }`}
    >
      {t(type)}
    </span>
  );
}

function traffic(row: Row, notReported: string): string {
  if (row.bytes_in === null && row.bytes_out === null) return notReported;
  return `↓ ${formatBytes(row.bytes_in ?? 0)} · ↑ ${formatBytes(row.bytes_out ?? 0)}`;
}

function SessionDetail({ row, fetchedAt, onClose }: { row: Row; fetchedAt: string; onClose: () => void }) {
  const t = useTranslations("network.unified");
  const tc = useTranslations("common");
  const dash = "—";
  const rows: [string, ReactNode][] = [
    [t("detail.authSource"), t("detail.authSourceValue", { router: row.router_name })],
    [t("detail.dataSource"), t("detail.dataSourceValue", { router: row.router_name })],
    [t("detail.nas"), row.router_name],
    [t("detail.site"), row.site_name ?? dash],
    [t("detail.customer"), row.customer_name ?? (row.customer_id ? dash : t("unknownCustomer"))],
    [t("detail.phone"), row.customer_phone ?? dash],
    [t("col.username"), <span key="u" className="font-mono">{row.username}</span>],
    [t("detail.package"), row.package_name ?? t("detail.none")],
    [
      row.access_type === "pppoe" ? t("detail.account") : t("detail.subscription"),
      row.subscription_status ?? t("detail.none"),
    ],
    [t("detail.expires"), row.expires_at ? formatDateTime(row.expires_at) : dash],
    [t("detail.ip"), row.ip_address ? <span key="ip" className="font-mono">{row.ip_address}</span> : dash],
    [t("detail.mac"), row.mac_address ? <span key="mac" className="font-mono">{row.mac_address}</span> : dash],
    [t("detail.started"), row.started_at ? formatDateTime(row.started_at) : dash],
    [t("detail.uptime"), row.uptime ?? dash],
    [t("detail.lastUpdate"), formatDateTime(fetchedAt)],
    [
      t("detail.accounting"),
      row.access_type === "pppoe" ? t("detail.pppoeTraffic") : traffic(row, t("notReported")),
    ],
  ];
  return (
    <Modal open title={t("detail.title")} onClose={onClose} closeLabel={tc("close")}>
      <dl className="divide-outline-variant/30 flex flex-col divide-y text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="flex flex-col gap-0.5 py-2 sm:flex-row sm:justify-between sm:gap-4">
            <dt className="text-on-surface-variant shrink-0">{label}</dt>
            <dd className="text-on-surface font-medium sm:text-right">{value}</dd>
          </div>
        ))}
      </dl>
    </Modal>
  );
}

/**
 * Hotspot and PPPoE sessions as the tenant's routers report them right
 * now (through the Network Agent). Without the agent this says what is
 * missing instead of showing an empty list that looks like "nobody online".
 */
export function UnifiedLiveSessions() {
  const t = useTranslations("network.unified");
  const tn = useTranslations("network");
  const { token } = useAccessToken();
  const query = useApiQuery<ApiEnvelope<Live>>("/api/v1/sessions/unified");
  const [type, setType] = useState<"" | Row["access_type"]>("");
  const [router, setRouter] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<Row | null>(null);
  const [confirming, setConfirming] = useState<Row | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const data = query.data?.data ?? null;

  const routers = useMemo(
    () => [...new Map((data?.items ?? []).map((r) => [r.router_id, r.router_name])).entries()],
    [data],
  );
  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (data?.items ?? []).filter(
      (r) =>
        (!type || r.access_type === type) &&
        (!router || r.router_id === router) &&
        (!needle ||
          [r.username, r.customer_name, r.customer_phone, r.ip_address, r.mac_address, r.package_name].some((v) =>
            (v ?? "").toLowerCase().includes(needle),
          )),
    );
  }, [data, type, router, search]);
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const visible = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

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

  if (data.state === "setup_required") {
    return (
      <InfoBanner tone="warning" icon={<ServerCog size={16} />} title={t("setupTitle")}>
        <ul className="mt-1 list-disc pl-4">
          {data.missing.map((m) => (
            <li key={m}>{t(`missing.${m}`)}</li>
          ))}
        </ul>
      </InfoBanner>
    );
  }

  async function disconnect() {
    const row = confirming;
    const target = row ? disconnectTarget(row) : null;
    if (!row || !target) return;
    setBusy(true);
    try {
      const result = await apiMutate<ApiEnvelope<{ disconnected: boolean }>>(target.path, {
        accessToken: token,
        body: target.body,
      });
      setNotice(
        result.data.disconnected
          ? { tone: "success", text: t("disconnected") }
          : { tone: "error", text: t("notConnected") },
      );
      query.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError && err.message ? err.message : t("disconnectError") });
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <NoticeBar notice={notice} />
      {data.unreachable_routers.length > 0 && (
        <InfoBanner tone="warning" icon={<TriangleAlert size={16} />}>
          {t("unreachable", { routers: data.unreachable_routers.join(", ") })}
        </InfoBanner>
      )}

      <div className="grid grid-cols-3 gap-3">
        <KpiTile label={t("kpi.total")} value={data.summary.total} />
        <KpiTile label={t("kpi.hotspot")} value={data.summary.hotspot} />
        <KpiTile label={t("kpi.pppoe")} value={data.summary.pppoe} />
      </div>

      <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
        <FilterBar>
          {(["", "hotspot", "pppoe"] as const).map((v) => (
            <FilterPill
              key={v || "all"}
              active={type === v}
              onClick={() => {
                setType(v);
                setPage(1);
              }}
            >
              {v ? t(`type.${v}`) : t("filterAll")}
            </FilterPill>
          ))}
        </FilterBar>
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          {routers.length > 1 && (
            <select
              aria-label={t("col.router")}
              className={`${fieldClass} sm:w-44`}
              value={router}
              onChange={(e) => {
                setRouter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">{t("allRouters")}</option>
              {routers.map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          )}
          <SearchInput
            aria-label={t("search")}
            placeholder={t("search")}
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            containerClassName="sm:w-72"
          />
          <button
            type="button"
            onClick={query.refetch}
            className="text-on-surface-variant hover:text-on-surface inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2 py-2 text-xs font-semibold"
          >
            <RefreshCw size={14} aria-hidden /> {t("updated", { time: formatDateTime(data.fetched_at) })}
          </button>
        </div>
      </div>

      <DataTable<Row>
        rows={visible}
        state={visible.length === 0 ? "empty" : "success"}
        emptyState={
          data.items.length === 0
            ? { icon: <Info size={24} />, title: t("empty"), description: t("emptyBody") }
            : { title: t("noMatch") }
        }
        columns={[
          {
            key: "customer",
            header: t("col.customer"),
            render: (r) =>
              r.customer_id ? (
                <span className="flex flex-col">
                  <span className="font-medium">{r.customer_name ?? r.customer_phone}</span>
                  {r.customer_name && <span className="text-on-surface-variant text-xs">{r.customer_phone}</span>}
                </span>
              ) : (
                <span className="text-on-surface-variant">{t("unknownCustomer")}</span>
              ),
          },
          { key: "username", header: t("col.username"), render: (r) => <span className="font-mono text-xs">{r.username}</span> },
          { key: "type", header: t("col.type"), render: (r) => <TypeChip type={r.access_type} /> },
          { key: "package", header: t("col.package"), render: (r) => r.package_name ?? "—" },
          {
            key: "router",
            header: t("col.router"),
            render: (r) => (
              <span className="flex flex-col">
                <span>{r.router_name}</span>
                {r.site_name && <span className="text-on-surface-variant text-xs">{r.site_name}</span>}
              </span>
            ),
          },
          { key: "ip", header: t("col.ip"), render: (r) => <span className="font-mono text-xs">{r.ip_address ?? "—"}</span> },
          { key: "mac", header: t("col.mac"), render: (r) => <span className="font-mono text-xs">{r.mac_address ?? "—"}</span> },
          { key: "started", header: t("col.started"), render: (r) => (r.started_at ? formatDateTime(r.started_at) : "—") },
          { key: "duration", header: t("col.duration"), render: (r) => formatSessionDuration(r.duration_seconds) },
          { key: "traffic", header: t("col.traffic"), render: (r) => traffic(r, t("notReported")) },
          {
            key: "state",
            header: t("col.state"),
            render: () => (
              <span className="bg-success/10 text-success inline-flex rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold">
                {t("active")}
              </span>
            ),
          },
          {
            key: "actions",
            header: t("col.actions"),
            align: "right",
            render: (r) => {
              const can = data.can_disconnect && disconnectTarget(r) !== null;
              return (
                <span className="inline-flex items-center gap-3">
                  <button type="button" onClick={() => setDetail(r)} className="text-primary text-sm font-semibold">
                    {t("details")}
                  </button>
                  <button
                    type="button"
                    disabled={!can}
                    title={can ? undefined : t("controlUnavailable")}
                    aria-label={`${t("disconnect")} ${r.username}`}
                    onClick={() => setConfirming(r)}
                    className="text-danger inline-flex items-center gap-1 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <PlugZap size={14} aria-hidden /> {t("disconnect")}
                  </button>
                </span>
              );
            },
          },
        ]}
      />

      {pages > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded-lg px-3 py-1.5 font-semibold disabled:opacity-40">
            {tn("common.previous")}
          </button>
          <span className="text-on-surface-variant">{tn("common.pageOf", { page, pages })}</span>
          <button type="button" disabled={page >= pages} onClick={() => setPage(page + 1)} className="rounded-lg px-3 py-1.5 font-semibold disabled:opacity-40">
            {tn("common.next")}
          </button>
        </div>
      )}

      {detail && <SessionDetail row={detail} fetchedAt={data.fetched_at} onClose={() => setDetail(null)} />}
      <ConfirmationDialog
        open={confirming !== null}
        onOpenChange={(open) => !open && setConfirming(null)}
        title={t("disconnectTitle")}
        description={confirming ? t("disconnectBody", { user: confirming.customer_name ?? confirming.username, router: confirming.router_name }) : undefined}
        confirmLabel={t("disconnect")}
        destructive
        busy={busy}
        onConfirm={disconnect}
      />
    </div>
  );
}
