"use client";

import { Radio } from "lucide-react";
import { StatusBadge } from "@infinity-radius/ui";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useTranslations } from "next-intl";
import { formatDate, statusVariant } from "@/lib/format";
import { useStatusLabel } from "@/lib/use-status-label";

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
  const t = useTranslations("lists.sites");
  const status = useStatusLabel();
  return (
    <ApiListPage<LocationRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/locations"
      searchPlaceholder={t("search")}
      columns={[
        { key: "name", header: t("site"), render: (r) => <span className="font-medium">{r.name}</span> },
        { key: "region", header: t("region"), render: (r) => r.region ?? "—" },
        { key: "city", header: t("city"), render: (r) => r.city ?? "—" },
        { key: "address", header: t("address"), render: (r) => r.address ?? "—" },
        { key: "status", header: t("status"), render: (r) => <StatusBadge variant={statusVariant(r.status)} label={status("generic", r.status)} /> },
        { key: "created_at", header: t("added"), render: (r) => formatDate(r.created_at) },
      ]}
      emptyIcon={<Radio size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("emptyBody")}
    />
  );
}
