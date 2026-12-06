"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowRight, Cable, RadioTower, Router as RouterIcon, ServerCog, Wifi } from "lucide-react";
import { PageHeader } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import type { AccessPointOverview, RouterOverview } from "@/lib/network";
import { InfoBanner } from "@/components/network/network-ui";

type Badge = "available" | "comingSoon" | "setupRequired";

interface Choice {
  key: "mikrotik" | "accessPoint" | "omada" | "nas";
  icon: React.ReactNode;
  href: string;
  badge: Badge;
  /** Omada: inventory can be recorded, but controller sync is not built. */
  secondary?: { href: string };
}

const BADGE_CLASS: Record<Badge, string> = {
  available: "bg-success/10 text-success",
  comingSoon: "bg-surface-container-high text-on-surface-variant",
  setupRequired: "bg-warning/10 text-warning",
};

/**
 * One entry point for every device. Each card hands off to that device's
 * own guided flow; nothing here creates a device by itself.
 */
export default function AddDevicePage() {
  const t = useTranslations("network.addDevice");
  const routers = useApiQuery<ApiEnvelope<RouterOverview>>("/api/v1/routers/overview");
  const aps = useApiQuery<ApiEnvelope<AccessPointOverview>>("/api/v1/access-points");
  const agent = routers.data?.data.summary.network_agent_configured ?? null;
  const omada = aps.data?.data.vendors.find((v) => v.vendor === "tp_link_omada");
  const omadaLive = omada?.live_status === "supported";

  const networkBadge: Badge = agent === false ? "setupRequired" : "available";
  const choices: Choice[] = [
    { key: "mikrotik", icon: <RouterIcon size={22} />, href: "/dashboard/network/routers/add", badge: networkBadge },
    { key: "accessPoint", icon: <Wifi size={22} />, href: "/dashboard/network/access-points?add=1", badge: "available" },
    {
      key: "omada",
      icon: <RadioTower size={22} />,
      href: "/dashboard/network/tp-link",
      badge: omadaLive ? "available" : "comingSoon",
      secondary: { href: "/dashboard/network/access-points?add=tp_link_omada" },
    },
    { key: "nas", icon: <Cable size={22} />, href: "/dashboard/network/routers/add", badge: networkBadge },
  ];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={t("description")} />

      {agent === false && (
        <InfoBanner tone="warning" icon={<ServerCog size={16} />}>
          {t("agentNote")}
        </InfoBanner>
      )}

      <ul className="grid gap-3 sm:grid-cols-2">
        {choices.map((c) => (
          <li key={c.key}>
            <div className="bg-surface-container-lowest border-outline-variant/30 hover:border-primary/50 flex h-full flex-col gap-3 rounded-2xl border p-4 transition-colors">
              <div className="flex items-start justify-between gap-3">
                <span className="bg-primary/10 text-primary flex h-10 w-10 shrink-0 items-center justify-center rounded-xl" aria-hidden>
                  {c.icon}
                </span>
                <span className={`rounded-full px-2 py-0.5 text-[0.6875rem] font-semibold ${BADGE_CLASS[c.badge]}`}>
                  {t(`badge.${c.badge}`)}
                </span>
              </div>
              <div className="flex flex-col gap-1">
                <h2 className="text-on-surface text-base font-bold">{t(`types.${c.key}.title`)}</h2>
                <p className="text-on-surface-variant text-sm">{t(`types.${c.key}.body`)}</p>
              </div>
              <div className="mt-auto flex flex-wrap items-center gap-2 pt-1">
                <Link
                  href={c.badge === "comingSoon" && c.secondary ? c.secondary.href : c.href}
                  className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold"
                >
                  {t("start")} <ArrowRight size={14} aria-hidden />
                </Link>
                {c.secondary && c.badge === "comingSoon" && (
                  <Link href={c.href} className="text-primary text-sm font-semibold hover:underline">
                    {t("details")}
                  </Link>
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
