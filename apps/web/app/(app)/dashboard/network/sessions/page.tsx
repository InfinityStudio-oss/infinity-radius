"use client";

import { Activity } from "lucide-react";
import { useTranslations } from "next-intl";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useSessionColumns, type SessionRow } from "@/lib/session-columns";

export default function SessionsPage() {
  const t = useTranslations("lists.sessions");
  const columns = useSessionColumns();
  return (
    <ApiListPage<SessionRow>
      title={t("title")}
      description={t("description")}
      apiPath="/api/v1/sessions"
      searchPlaceholder={t("search")}
      columns={columns}
      emptyIcon={<Activity size={28} />}
      emptyTitle={t("empty")}
      emptyDescription={t("sourceNote")}
    />
  );
}
