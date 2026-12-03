"use client";

import { ErrorState, LoadingSkeleton, PageHeader, StatusBadge, formatMoney } from "@infinity-radius/ui";
import { useTranslations } from "next-intl";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { useStatusLabel } from "@/lib/use-status-label";
import { GATEWAY_STATUS, formatDateTime, type GatewayStatus, type ProviderAvailability } from "@/lib/payment-gateways";
import { AvailabilityBadge } from "@/components/dashboard/payment-gateways/provider-catalog";

interface ProviderSummary {
  key: string;
  name: string;
  availability: ProviderAvailability;
  integrations: number;
  verified: number;
  needing_attention: number;
  last_webhook_at: string | null;
}

interface AdminGateway {
  id: string;
  provider_name: string;
  display_name: string;
  environment: string;
  status: GatewayStatus;
  is_enabled: boolean;
  is_default: boolean;
  credential_state: "configured";
  last_verified_at: string | null;
  last_webhook_at: string | null;
}

interface AdminRow {
  tenant_id: string;
  tenant_name: string;
  tenant_status: string;
  settlement_mode: string;
  collection_gateway: "infinity_billing" | "tenant_gateway";
  collection_gateway_explicit: boolean;
  gateways: AdminGateway[];
  completed_payments_30d: number;
  completed_volume_30d_tzs: string;
  failed_payments_30d: number;
  open_withdrawals: number;
}

interface Overview {
  tenants: number;
  tenants_on_own_gateway: number;
  gateways_connected: number;
  gateways_needing_attention: number;
  open_withdrawals: number;
  rows: AdminRow[];
  providers?: ProviderSummary[];
}

/** Infinity Billing's managed gateway plus the closed six-provider catalog —
 * counts only; no tenant credentials ever reach this page. */
function ProviderMonitor({ overview }: { overview: Overview }) {
  const t = useTranslations("admin.infrastructure.providers");
  const managed = overview.rows.filter((r) => r.collection_gateway !== "tenant_gateway").length;
  return (
    <section aria-labelledby="provider-monitor" className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-4">
      <h2 id="provider-monitor" className="text-on-surface font-semibold">
        {t("title")}
      </h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[560px] text-left text-sm">
          <thead>
            <tr className="text-on-surface-variant border-outline-variant/60 border-b text-[11px] font-semibold uppercase tracking-wider">
              <th className="py-2 pr-3">{t("provider")}</th>
              <th className="py-2 pr-3">{t("status")}</th>
              <th className="py-2 pr-3 text-right">{t("integrations")}</th>
              <th className="py-2 pr-3 text-right">{t("verified")}</th>
              <th className="py-2 pr-3 text-right">{t("attention")}</th>
              <th className="py-2">{t("lastWebhook")}</th>
            </tr>
          </thead>
          <tbody className="divide-outline-variant/40 divide-y">
            <tr>
              <td className="text-on-surface py-2 pr-3 font-medium">{t("managed")}</td>
              <td className="py-2 pr-3 text-xs text-on-surface-variant">{t("managedStatus")}</td>
              <td className="py-2 pr-3 text-right tabular-nums">{t("tenantsUsing", { count: managed })}</td>
              <td className="py-2 pr-3 text-right">—</td>
              <td className="py-2 pr-3 text-right">—</td>
              <td className="py-2">—</td>
            </tr>
            {(overview.providers ?? []).map((p) => (
              <tr key={p.key}>
                <td className="text-on-surface py-2 pr-3 font-medium">{p.name}</td>
                <td className="py-2 pr-3">
                  <AvailabilityBadge availability={p.availability} />
                </td>
                <td className="py-2 pr-3 text-right tabular-nums">{p.integrations}</td>
                <td className="py-2 pr-3 text-right tabular-nums">{p.verified}</td>
                <td className={`py-2 pr-3 text-right tabular-nums ${p.needing_attention > 0 ? "text-warning font-semibold" : ""}`}>
                  {p.needing_attention}
                </td>
                <td className="text-on-surface-variant py-2 text-xs">{formatDateTime(p.last_webhook_at, t("never"))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Tile({ label, value, tone }: { label: string; value: number; tone?: "warning" }) {
  return (
    <div className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-4">
      <p className="text-on-surface-variant text-xs font-medium uppercase tracking-wide">{label}</p>
      <p className={`mt-1 text-2xl font-bold ${tone === "warning" && value > 0 ? "text-warning" : "text-on-surface"}`}>
        {value}
      </p>
    </div>
  );
}

function GatewayList({ gateways }: { gateways: AdminGateway[] }) {
  const t = useTranslations("admin.infrastructure");
  const statusLabel = useStatusLabel();
  if (gateways.length === 0) return <span className="text-on-surface-variant">{t("none")}</span>;
  return (
    <ul className="flex flex-col gap-1.5">
      {gateways.map((g) => {
        const status = GATEWAY_STATUS[g.status] ?? GATEWAY_STATUS.unverified;
        return (
          <li key={g.id} className="flex flex-wrap items-center gap-1.5">
            <span className="text-on-surface font-medium">{g.display_name}</span>
            <span className="text-on-surface-variant text-xs">
              {g.provider_name} · {g.environment}
              {g.is_default ? t("default") : ""}
              {!g.is_enabled ? t("disabled") : ""}
            </span>
            <StatusBadge variant={status.variant} label={statusLabel("gateway", g.status)} />
            <span className="text-on-surface-variant text-xs">
              {t("configured", { when: formatDateTime(g.last_verified_at) })}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export default function PaymentInfrastructurePage() {
  const t = useTranslations("admin.infrastructure");
  const ta = useTranslations("admin.paymentInfrastructure");
  const statusLabel = useStatusLabel();
  const { state, data, error, refetch } = useApiQuery<{ data: Overview }>("/api/v1/super-admin/payment-infrastructure");
  const header = (
    <PageHeader
      title={ta("title")}
      description={ta("description")}
    />
  );

  if (state === "loading") {
    return (
      <div className="flex flex-col gap-5">
        {header}
        <LoadingSkeleton className="h-40 w-full rounded-2xl" />
      </div>
    );
  }
  if (state === "error" || !data) {
    return (
      <div className="flex flex-col gap-5">
        {header}
        <ErrorState title={t("loadError")} description={error?.message} onRetry={refetch} />
      </div>
    );
  }

  const overview = data.data;
  return (
    <div className="flex flex-col gap-5">
      {header}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Tile label={t("tiles.tenants")} value={overview.tenants} />
        <Tile label={t("tiles.ownGateway")} value={overview.tenants_on_own_gateway} />
        <Tile label={t("tiles.connected")} value={overview.gateways_connected} />
        <Tile label={t("tiles.attention")} value={overview.gateways_needing_attention} tone="warning" />
        <Tile label={t("tiles.openWithdrawals")} value={overview.open_withdrawals} tone="warning" />
      </div>

      <ProviderMonitor overview={overview} />

      {overview.rows.length === 0 ? (
        <p className="text-on-surface-variant text-sm">{t("noTenants")}</p>
      ) : (
        <ul className="flex flex-col gap-3" aria-label={t("tenantsLabel")}>
          {overview.rows.map((row) => (
            <li
              key={row.tenant_id}
              className="bg-surface-container-low border-outline-variant/60 grid grid-cols-1 gap-3 rounded-2xl border p-4 text-sm lg:grid-cols-[1.2fr_1fr_2fr_1fr]"
            >
              <div>
                <p className="text-on-surface font-semibold">{row.tenant_name}</p>
                <p className="text-on-surface-variant text-xs">{statusLabel("tenant", row.tenant_status)}</p>
              </div>
              <div>
                <p className="text-on-surface">
                  {row.collection_gateway === "tenant_gateway" ? t("ownGateway") : t("infinityGateway")}
                  {!row.collection_gateway_explicit && (
                    <span className="text-on-surface-variant text-xs">{t("notChosen")}</span>
                  )}
                </p>
                <p className="text-on-surface-variant text-xs">{t.has(`modes.${row.settlement_mode}`) ? t(`modes.${row.settlement_mode}`) : row.settlement_mode}</p>
              </div>
              <GatewayList gateways={row.gateways} />
              <div className="text-on-surface-variant text-xs lg:text-right">
                <p>
                  <span className="text-on-surface font-semibold">
                    {formatMoney(row.completed_volume_30d_tzs) ?? `TZS ${row.completed_volume_30d_tzs}`}
                  </span>{" "}
                  {t("paid30", { count: row.completed_payments_30d })}
                </p>
                <p>{t("failed30", { count: row.failed_payments_30d })}</p>
                <p>{t("openCount", { count: row.open_withdrawals })}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
