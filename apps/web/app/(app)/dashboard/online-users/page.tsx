"use client";

import { UserRoundCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { ApiListPage } from "@/components/shell/api-list-page";
import { useSessionColumns, type SessionRow } from "@/lib/session-columns";

const ACTIVE = { status: "active" };

export default function ActiveUsersPage() {
  const t = useTranslations("lists.sessions");
  const columns = useSessionColumns({ includeEnded: false });
  return (
    <ApiListPage<SessionRow>
      title={t("activeTitle")}
      description={t("activeDescription")}
      apiPath="/api/v1/sessions"
      query={ACTIVE}
      searchPlaceholder={t("search")}
      columns={columns}
      emptyIcon={<UserRoundCheck size={28} />}
      emptyTitle={t("activeEmpty")}
      emptyDescription={t("sourceNote")}
    />
  );
}
