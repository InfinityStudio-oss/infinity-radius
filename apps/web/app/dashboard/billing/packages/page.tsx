"use client";

import { Package } from "lucide-react";
import { MoneyDisplay, StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { formatBytes, formatDuration, formatSpeed, humanize, statusVariant } from "@/lib/format";

interface PackageRow {
  id: string;
  name: string;
  price_tzs: string;
  duration_minutes: number | null;
  bytes_limit: number | null;
  download_speed_kbps: number | null;
  upload_speed_kbps: number | null;
  simultaneous_sessions: number | null;
  activation_type: string;
  status: string;
}

export default function PackagesPage() {
  return (
    <ApiListPage<PackageRow>
      title="Packages"
      description="WiFi access plans customers can purchase on the captive portal."
      apiPath="/api/v1/packages"
      searchPlaceholder="Search packages…"
      columns={[
        { key: "name", header: "Package", render: (r) => <span className="font-medium">{r.name}</span> },
        { key: "price_tzs", header: "Price", align: "right", render: (r) => <MoneyDisplay amount={r.price_tzs} /> },
        { key: "duration_minutes", header: "Duration", render: (r) => formatDuration(r.duration_minutes) },
        {
          key: "speed",
          header: "Speed (down / up)",
          render: (r) => `${formatSpeed(r.download_speed_kbps)} / ${formatSpeed(r.upload_speed_kbps)}`,
        },
        {
          key: "bytes_limit",
          header: "Data",
          render: (r) => (r.bytes_limit ? formatBytes(r.bytes_limit) : "Unlimited"),
        },
        {
          key: "simultaneous_sessions",
          header: "Devices",
          align: "right",
          render: (r) => r.simultaneous_sessions ?? "—",
        },
        {
          key: "activation_type",
          header: "Starts",
          render: (r) => (r.activation_type === "first_use" ? "On first use" : "Immediately"),
        },
        {
          key: "status",
          header: "Status",
          render: (r) => <StatusBadge variant={statusVariant(r.status)} label={humanize(r.status)} />,
        },
      ]}
      emptyIcon={<Package size={28} />}
      emptyTitle="No packages yet"
      emptyDescription="Packages define the price, duration and speed of the access you sell."
    />
  );
}
