"use client";

import { ErrorState, LoadingSkeleton, PageHeader, StatusBadge, formatMoney } from "@infinity-radius/ui";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { GATEWAY_STATUS, formatDateTime, type GatewayStatus } from "@/lib/payment-gateways";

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
}

const MODE_LABEL: Record<string, string> = {
  direct_merchant_settlement: "Direct settlement",
  platform_managed_wallet: "Platform-managed wallet",
};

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
  if (gateways.length === 0) return <span className="text-on-surface-variant">None</span>;
  return (
    <ul className="flex flex-col gap-1.5">
      {gateways.map((g) => {
        const status = GATEWAY_STATUS[g.status] ?? GATEWAY_STATUS.unverified;
        return (
          <li key={g.id} className="flex flex-wrap items-center gap-1.5">
            <span className="text-on-surface font-medium">{g.display_name}</span>
            <span className="text-on-surface-variant text-xs">
              {g.provider_name} · {g.environment}
              {g.is_default ? " · default" : ""}
              {!g.is_enabled ? " · disabled" : ""}
            </span>
            <StatusBadge variant={status.variant} label={status.label} />
            <span className="text-on-surface-variant text-xs">
              Credentials configured · verified {formatDateTime(g.last_verified_at)}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export default function PaymentInfrastructurePage() {
  const { state, data, error, refetch } = useApiQuery<{ data: Overview }>("/api/v1/super-admin/payment-infrastructure");
  const header = (
    <PageHeader
      title="Payment Infrastructure"
      description="How every tenant collects payments, the health of their gateways, and open withdrawals. Tenant credentials are never shown here."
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
        <ErrorState title="Unable to load payment infrastructure" description={error?.message} onRetry={refetch} />
      </div>
    );
  }

  const overview = data.data;
  return (
    <div className="flex flex-col gap-5">
      {header}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Tile label="Tenants" value={overview.tenants} />
        <Tile label="On own gateway" value={overview.tenants_on_own_gateway} />
        <Tile label="Gateways connected" value={overview.gateways_connected} />
        <Tile label="Need attention" value={overview.gateways_needing_attention} tone="warning" />
        <Tile label="Open withdrawals" value={overview.open_withdrawals} tone="warning" />
      </div>

      {overview.rows.length === 0 ? (
        <p className="text-on-surface-variant text-sm">No tenants yet.</p>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Tenants">
          {overview.rows.map((row) => (
            <li
              key={row.tenant_id}
              className="bg-surface-container-low border-outline-variant/60 grid grid-cols-1 gap-3 rounded-2xl border p-4 text-sm lg:grid-cols-[1.2fr_1fr_2fr_1fr]"
            >
              <div>
                <p className="text-on-surface font-semibold">{row.tenant_name}</p>
                <p className="text-on-surface-variant text-xs">{row.tenant_status}</p>
              </div>
              <div>
                <p className="text-on-surface">
                  {row.collection_gateway === "tenant_gateway" ? "Own gateway" : "Infinity Billing Gateway"}
                  {!row.collection_gateway_explicit && (
                    <span className="text-on-surface-variant text-xs"> (not chosen)</span>
                  )}
                </p>
                <p className="text-on-surface-variant text-xs">{MODE_LABEL[row.settlement_mode] ?? row.settlement_mode}</p>
              </div>
              <GatewayList gateways={row.gateways} />
              <div className="text-on-surface-variant text-xs lg:text-right">
                <p>
                  <span className="text-on-surface font-semibold">
                    {formatMoney(row.completed_volume_30d_tzs) ?? `TZS ${row.completed_volume_30d_tzs}`}
                  </span>{" "}
                  · {row.completed_payments_30d} paid (30d)
                </p>
                <p>{row.failed_payments_30d} failed (30d)</p>
                <p>{row.open_withdrawals} open withdrawals</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
