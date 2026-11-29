"use client";

import Link from "next/link";
import { Info, Router as RouterIcon } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { humanize, statusVariant } from "@/lib/format";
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
  return (
    <ApiListPage<RouterRow>
      title="MikroTik Routers"
      description="The MikroTik routers running your hotspots."
      apiPath="/api/v1/routers"
      searchPlaceholder="Search name, serial, IP or MAC…"
      actions={
        <Link
          href="/dashboard/network/routers/add"
          className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold"
        >
          Add Router
        </Link>
      }
      columns={[
        { key: "name", header: "Router", render: (r) => <span className="font-medium">{r.name}</span> },
        { key: "model", header: "Model", render: (r) => r.model ?? "—" },
        {
          key: "management_ip",
          header: "Management IP",
          render: (r) => <span className="font-mono text-xs">{r.management_ip ?? "—"}</span>,
        },
        {
          key: "wireguard_tunnel_ip",
          header: "Tunnel IP",
          render: (r) => <span className="font-mono text-xs">{r.wireguard_tunnel_ip ?? "—"}</span>,
        },
        { key: "provisioning_status", header: "Setup", render: (r) => humanize(r.provisioning_status) },
        {
          key: "status",
          header: "Last known status",
          render: (r) => <StatusBadge variant={statusVariant(r.status)} label={humanize(r.status)} />,
        },
        {
          key: "last_seen_at",
          header: "Last seen",
          render: (r) => (r.last_seen_at ? formatDateTime(r.last_seen_at) : "Never"),
        },
      ]}
      emptyIcon={<RouterIcon size={28} />}
      emptyTitle="No routers yet"
      emptyDescription="Add your first MikroTik router to start selling WiFi access."
    >
      <p className="bg-surface-container-low border-outline-variant/60 text-on-surface-variant flex items-start gap-2 rounded-xl border px-4 py-3 text-sm">
        <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
        Live router monitoring needs the network service, which isn&apos;t connected yet. Status shows the
        last known state and when each router was last seen.
      </p>
    </ApiListPage>
  );
}
