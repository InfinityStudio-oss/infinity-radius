"use client";

import { useTranslations } from "next-intl";
import { Stethoscope } from "lucide-react";
import { EmptyState, PageHeader } from "@infinity-radius/ui";

export default function DiagnosticsPage() {
  const t = useTranslations("lists.diagnostics");
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
      />
      <EmptyState
        icon={<Stethoscope size={28} />}
        title={t("emptyTitle")}
        description={t("emptyBody")}
      />
    </div>
  );
}
