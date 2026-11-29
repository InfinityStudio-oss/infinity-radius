"use client";

import { Package } from "lucide-react";
import { MoneyDisplay, StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useTranslations } from "next-intl";
import { formatBytes, formatDuration, formatSpeed, statusVariant } from "@/lib/format";
import { useStatusLabel } from "@/lib/use-status-label";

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
  const t = useTranslations("lists.packages");
  const tc = useTranslations("common");
  const status = useStatusLabel();
  return (
    <ApiListPage<PackageRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/packages"
      searchPlaceholder={t("search")}
      columns={[
        { key: "name", header: t("package"), render: (r) => <span className="font-medium">{r.name}</span> },
        { key: "price_tzs", header: t("price"), align: "right", render: (r) => <MoneyDisplay amount={r.price_tzs} /> },
        { key: "duration_minutes", header: t("duration"), render: (r) => formatDuration(r.duration_minutes) },
        {
          key: "speed",
          header: t("speed"),
          render: (r) => `${formatSpeed(r.download_speed_kbps)} / ${formatSpeed(r.upload_speed_kbps)}`,
        },
        {
          key: "bytes_limit",
          header: t("data"),
          render: (r) => (r.bytes_limit ? formatBytes(r.bytes_limit) : tc("unlimited")),
        },
        {
          key: "simultaneous_sessions",
          header: t("devices"),
          align: "right",
          render: (r) => r.simultaneous_sessions ?? "—",
        },
        {
          key: "activation_type",
          header: t("starts"),
          render: (r) => (r.activation_type === "first_use" ? t("onFirstUse") : t("immediately")),
        },
        {
          key: "status",
          header: t("status"),
          render: (r) => <StatusBadge variant={statusVariant(r.status)} label={status("generic", r.status)} />,
        },
      ]}
      emptyIcon={<Package size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("emptyBody")}
    />
  );
}
