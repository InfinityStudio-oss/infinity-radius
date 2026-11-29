"use client";

import Link from "next/link";
import { Info, Router as RouterIcon } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useTranslations } from "next-intl";
import { statusVariant } from "@/lib/format";
import { useStatusLabel } from "@/lib/use-status-label";
import { formatDateTime } from "@/lib/payment-gateways";

interface RouterRow {
  id: string;
  name: string;
  model: string | null;
  management_ip: string | null;
  status: string;
  last_seen_at: string | null;
  provisioning_status: string | null;
  wireguard_tunnel_ip: string | null;
}

export default function RoutersPage() {
  const t = useTranslations("lists.routers");
  const tc = useTranslations("common");
  const status = useStatusLabel();
  return (
    <ApiListPage<RouterRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/routers"
      searchPlaceholder={t("search")}
      actions={
        <Link
          href="/dashboard/network/routers/add"
          className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold"
        >
          {t("add")}
        </Link>
      }
      columns={[
        { key: "name", header: t("router"), render: (r) => <span className="font-medium">{r.name}</span> },
        { key: "model", header: t("model"), render: (r) => r.model ?? "—" },
        {
          key: "management_ip",
          header: t("managementIp"),
          render: (r) => <span className="font-mono text-xs">{r.management_ip ?? "—"}</span>,
        },
        {
          key: "wireguard_tunnel_ip",
          header: t("tunnelIp"),
          render: (r) => <span className="font-mono text-xs">{r.wireguard_tunnel_ip ?? "—"}</span>,
        },
        { key: "provisioning_status", header: t("setup"), render: (r) => status("generic", r.provisioning_status) },
        {
          key: "status",
          header: t("status"),
          render: (r) => <StatusBadge variant={statusVariant(r.status)} label={status("generic", r.status)} />,
        },
        {
          key: "last_seen_at",
          header: t("lastSeen"),
          render: (r) => (r.last_seen_at ? formatDateTime(r.last_seen_at) : tc("never")),
        },
      ]}
      emptyIcon={<RouterIcon size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("emptyBody")}
    >
      <p className="bg-surface-container-low border-outline-variant/60 text-on-surface-variant flex items-start gap-2 rounded-xl border px-4 py-3 text-sm">
        <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
        {t("monitoringNote")}
      </p>
    </ApiListPage>
  );
}
