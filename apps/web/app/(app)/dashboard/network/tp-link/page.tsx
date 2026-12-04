"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { Clock, Lock, RadioTower } from "lucide-react";
import { DataTable, ErrorState, LoadingSkeleton, PageHeader, StatusBadge } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import type { AccessPoint, AccessPointOverview } from "@/lib/network";
import { InfoBanner, stateVariant } from "@/components/network/network-ui";

/** Mirrors ControllerCapability in apps/api/app/network_controllers/base.py. */
const CAPABILITIES = [
  "verify_controller",
  "list_sites",
  "list_access_points",
  "get_ap_status",
  "list_clients",
] as const;

export default function TpLinkEapsPage() {
  const t = useTranslations("network.tplink");
  const tn = useTranslations("network");
  const query = useApiQuery<ApiEnvelope<AccessPointOverview>>("/api/v1/access-points?vendor=tp_link_omada");
  const data = query.data?.data ?? null;
  const omada = data?.vendors.find((v) => v.vendor === "tp_link_omada") ?? null;
  const liveStatus = omada?.live_status ?? "coming_soon";

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={<StatusBadge variant={stateVariant(liveStatus)} label={tn(`availability.${liveStatus}`)} />}
      />

      {liveStatus !== "supported" && (
        <div className="bg-surface-container-lowest border-outline-variant/30 grid gap-5 rounded-2xl border p-5 md:grid-cols-[minmax(0,1fr)_minmax(0,18rem)]">
          <div className="flex flex-col gap-2">
            <h2 className="text-on-surface flex items-center gap-2 text-base font-bold">
              <Clock size={18} className="text-warning" /> {t("comingSoonTitle")}
            </h2>
            <p className="text-on-surface-variant text-sm">{t("comingSoonBody")}</p>
            <p className="text-on-surface-variant mt-1 flex items-start gap-2 text-xs">
              <Lock size={14} className="mt-0.5 shrink-0" /> {t("security")}
            </p>
          </div>
          <div>
            <p className="text-on-surface mb-2 text-sm font-semibold">{t("capabilities")}</p>
            <ul className="flex flex-col gap-1.5">
              {CAPABILITIES.map((c) => (
                <li key={c} className="flex items-center justify-between gap-2 text-sm">
                  <span className="text-on-surface-variant">{t(`capability.${c}`)}</span>
                  <StatusBadge variant="neutral" label={tn("availability.coming_soon")} />
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <section className="flex flex-col gap-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-on-surface text-sm font-bold">{t("inventory")}</h2>
          {data?.can_manage && (
            <Link href="/dashboard/network/access-points" className="text-primary text-sm font-semibold">
              {t("addEap")} →
            </Link>
          )}
        </div>
        {!data ? (
          query.state === "error" ? (
            <ErrorState
              title={tn("common.loadError")}
              description={query.error?.status === 403 ? tn("common.noAccess") : query.error?.message}
              onRetry={query.refetch}
            />
          ) : (
            <LoadingSkeleton className="h-48 w-full rounded-2xl" />
          )
        ) : (
          <DataTable<AccessPoint>
            rows={data.items}
            state={data.items.length === 0 ? "empty" : "success"}
            emptyState={{ icon: <RadioTower size={28} />, title: t("emptyTitle"), description: t("emptyBody") }}
            columns={[
              {
                key: "name",
                header: tn("accessPoints.columns.name"),
                render: (ap) => (
                  <div>
                    <p className="text-on-surface font-semibold">{ap.name}</p>
                    <p className="text-on-surface-variant font-mono text-xs">
                      {[ap.model, ap.mac_address].filter(Boolean).join(" · ") || "—"}
                    </p>
                  </div>
                ),
              },
              {
                key: "management",
                header: tn("accessPoints.columns.management"),
                render: (ap) => tn(`accessPoints.management.${ap.management_type}`),
              },
              { key: "location", header: tn("accessPoints.columns.location"), render: (ap) => ap.location_name ?? "—" },
              {
                key: "sync",
                header: tn("accessPoints.columns.sync"),
                render: (ap) => (
                  <StatusBadge
                    variant={stateVariant(ap.sync_state)}
                    label={tn.has(`state.${ap.sync_state}`) ? tn(`state.${ap.sync_state}`) : ap.sync_state}
                  />
                ),
              },
              {
                key: "status",
                header: tn("accessPoints.columns.status"),
                render: (ap) => (
                  <StatusBadge
                    variant={stateVariant(ap.status)}
                    label={tn.has(`state.${ap.status}`) ? tn(`state.${ap.status}`) : ap.status}
                  />
                ),
              },
              {
                key: "last_seen_at",
                header: tn("accessPoints.columns.lastSeen"),
                render: (ap) => formatDateTime(ap.last_seen_at, tn("common.never")),
              },
            ]}
          />
        )}
        {data && data.items.length > 0 && (
          <InfoBanner>{tn("accessPoints.statusNote")}</InfoBanner>
        )}
      </section>
    </div>
  );
}
