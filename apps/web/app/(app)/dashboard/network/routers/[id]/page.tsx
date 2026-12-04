"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { ArrowLeft, Info, Loader2 } from "lucide-react";
import { ErrorState, LoadingSkeleton, PageHeader, StatusBadge, cn } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { humanize } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";
import type { RouterDetail } from "@/lib/network";
import { InfoBanner, stateVariant } from "@/components/network/network-ui";
import { LiveSessionsTable } from "@/components/network/live-sessions-table";

const TABS = ["overview", "sessions", "hotspot", "radius", "diagnostics", "activity"] as const;
type Tab = (typeof TABS)[number];

interface TestResult {
  reachable: boolean;
  latency_ms: number | null;
  detail: string | null;
}

export default function RouterDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const t = useTranslations("network.routers.detail");
  const tn = useTranslations("network");
  const { token } = useAccessToken();
  const query = useApiQuery<ApiEnvelope<RouterDetail>>(id ? `/api/v1/routers/${encodeURIComponent(id)}/detail` : null);
  const [tab, setTab] = useState<Tab>("overview");
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<TestResult | { error: string } | null>(null);
  const data = query.data?.data ?? null;
  const label = (value: string) => (tn.has(`state.${value}`) ? tn(`state.${value}`) : humanize(value));

  async function runTest() {
    setTesting(true);
    setTest(null);
    try {
      const result = await apiMutate<ApiEnvelope<TestResult>>(
        `/api/v1/routers/${encodeURIComponent(id)}/test-connection`,
        { accessToken: token },
      );
      setTest(result.data);
    } catch (err) {
      setTest({ error: err instanceof ApiClientError ? err.message : tn("common.genericError") });
    } finally {
      setTesting(false);
    }
  }

  const back = (
    <Link href="/dashboard/network/routers" className="text-on-surface-variant hover:text-on-surface flex items-center gap-1 text-sm">
      <ArrowLeft size={14} /> {t("back")}
    </Link>
  );

  if (!data) {
    return (
      <div className="flex flex-col gap-4">
        {back}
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

  const r = data.router;
  return (
    <div className="flex flex-col gap-5">
      {back}
      <PageHeader
        title={r.name}
        description={[r.model, r.location_name].filter(Boolean).join(" · ") || undefined}
        actions={<StatusBadge variant={stateVariant(r.status)} label={label(r.status)} />}
      />

      <div role="tablist" className="border-outline-variant/40 flex gap-1 overflow-x-auto border-b">
        {TABS.map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            onClick={() => setTab(key)}
            className={cn(
              "-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-semibold",
              tab === key ? "border-primary text-primary" : "text-on-surface-variant border-transparent",
            )}
          >
            {t(`tabs.${key}`)}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <Card>
          <Facts
            rows={[
              [t("model"), r.model],
              [t("firmware"), r.firmware_version],
              [t("managementIp"), r.management_ip, true],
              [t("tunnelIp"), data.wireguard_tunnel_ip, true],
              [t("serial"), data.serial_number, true],
              [t("mac"), data.mac_address, true],
              [t("setup"), label(r.provisioning_status)],
              [tn("routers.columns.agent"), label(r.network_agent_state)],
              [tn("routers.columns.lastSeen"), formatDateTime(r.last_seen_at, tn("common.never"))],
              [t("customers"), String(data.customers_served)],
              [t("accessPoints"), String(r.access_point_count)],
              [t("created"), formatDateTime(data.created_at)],
            ]}
          />
        </Card>
      )}

      {tab === "sessions" && (
        <LiveSessionsTable routerId={r.id} compact emptyTitle={t("noSessions")} />
      )}

      {tab === "hotspot" && (
        <Card>
          {r.hotspot_state === "configured" ? (
            <Facts
              rows={[
                [t("network"), data.hotspot_network_cidr, true],
                [t("gateway"), data.hotspot_gateway_ip, true],
                [t("dns"), data.hotspot_dns_servers, true],
              ]}
            />
          ) : (
            <InfoBanner icon={<Info size={16} />} tone="warning">
              {t("hotspotNotConfigured")}
            </InfoBanner>
          )}
        </Card>
      )}

      {tab === "radius" && (
        <Card>
          <div className="flex items-start gap-3">
            <StatusBadge variant={stateVariant(r.radius_state)} label={label(r.radius_state)} />
            <p className="text-on-surface-variant text-sm">
              {r.radius_state === "configured" ? t("radiusConfigured") : t("radiusNotConfigured")}
            </p>
          </div>
          {!data.accounting_connected && (
            <p className="text-on-surface-variant mt-3 text-xs">{tn("routers.accountingNotConnected")}</p>
          )}
        </Card>
      )}

      {tab === "diagnostics" && (
        <Card>
          <div className="flex flex-col gap-3">
            <p className="text-on-surface-variant text-sm">{t("diagnosticsNote")}</p>
            <div>
              <button
                type="button"
                onClick={() => void runTest()}
                disabled={testing}
                className="bg-primary text-on-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
              >
                {testing && <Loader2 size={14} className="animate-spin" />}
                {testing ? t("testing") : t("testConnection")}
              </button>
            </div>
            {test &&
              ("error" in test ? (
                <p className="text-sm text-red-600">{test.error}</p>
              ) : (
                <div className="flex flex-wrap items-center gap-3 text-sm">
                  <StatusBadge
                    variant={test.reachable ? "success" : "danger"}
                    label={test.reachable ? t("reachable") : t("unreachable")}
                  />
                  {test.latency_ms !== null && <span>{t("latency", { ms: Math.round(test.latency_ms) })}</span>}
                  {test.detail && <span className="text-on-surface-variant">{test.detail}</span>}
                </div>
              ))}
          </div>
        </Card>
      )}

      {tab === "activity" && (
        <Card>
          {data.activity.length === 0 ? (
            <p className="text-on-surface-variant text-sm">{t("noActivity")}</p>
          ) : (
            <ol className="divide-outline-variant/30 divide-y">
              {data.activity.map((a, index) => (
                <li key={`${a.created_at}-${index}`} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                  <span className="text-on-surface font-medium">{humanize(a.action.replace(/^router\./, ""))}</span>
                  <span className="text-on-surface-variant text-xs">{formatDateTime(a.created_at)}</span>
                </li>
              ))}
            </ol>
          )}
        </Card>
      )}
    </div>
  );
}

function Card({ children }: { children: ReactNode }) {
  return <div className="bg-surface-container-lowest border-outline-variant/30 rounded-2xl border p-5">{children}</div>;
}

function Facts({ rows }: { rows: [string, string | null, boolean?][] }) {
  return (
    <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-2">
      {rows.map(([label, value, mono]) => (
        <div key={label} className="flex flex-col gap-0.5">
          <dt className="text-on-surface-variant text-xs font-semibold">{label}</dt>
          <dd className={cn("text-on-surface text-sm", mono && "font-mono")}>{value || "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
