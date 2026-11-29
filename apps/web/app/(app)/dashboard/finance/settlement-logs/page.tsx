"use client";

import { useTranslations } from "next-intl";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  const t = useTranslations("lists.unavailable");
  const tNav = useTranslations("nav.items");
  return (
    <ModuleUnavailable
      title={tNav("settlements")}
      description={t("settlementsDescription")}
      reason={t("settlements")}
      alternative={{ href: "/dashboard/finance/ledger", label: t("viewLedger") }}
    />
  );
}
