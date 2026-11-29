"use client";

import { Radio } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { formatDate, humanize, statusVariant } from "@/lib/format";

interface LocationRow {
  id: string;
  name: string;
  region: string | null;
  city: string | null;
  address: string | null;
  status: string;
  created_at: string;
}

export default function HotspotSitesPage() {
  return (
    <ApiListPage<LocationRow>
      title="Hotspot Sites"
      description="The physical locations where your WiFi hotspots run."
      apiPath="/api/v1/locations"
      searchPlaceholder="Search name, region, city or address…"
      columns={[
        { key: "name", header: "Site", render: (r) => <span className="font-medium">{r.name}</span> },
        { key: "region", header: "Region", render: (r) => r.region ?? "—" },
        { key: "city", header: "City", render: (r) => r.city ?? "—" },
        { key: "address", header: "Address", render: (r) => r.address ?? "—" },
        { key: "status", header: "Status", render: (r) => <StatusBadge variant={statusVariant(r.status)} label={humanize(r.status)} /> },
        { key: "created_at", header: "Added", render: (r) => formatDate(r.created_at) },
      ]}
      emptyIcon={<Radio size={28} />}
      emptyTitle="No hotspot sites yet"
      emptyDescription="Sites are created when you add a router and assign it to a location."
    />
  );
}
