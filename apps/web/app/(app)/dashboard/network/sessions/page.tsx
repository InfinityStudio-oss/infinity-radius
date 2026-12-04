"use client";

import { useTranslations } from "next-intl";
import { PageHeader } from "@infinity-radius/ui";
import { LiveSessionsTable } from "@/components/network/live-sessions-table";

export default function LiveSessionsPage() {
  const t = useTranslations("network.sessions");
  return (
    <div className="flex flex-col gap-5">
      <PageHeader title={t("title")} description={t("description")} />
      <LiveSessionsTable />
    </div>
  );
}
