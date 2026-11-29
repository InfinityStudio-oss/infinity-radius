"use client";

import { useTranslations } from "next-intl";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  const t = useTranslations("lists.unavailable");
  const tNav = useTranslations("nav.items");
  return (
    <ModuleUnavailable
      title={tNav("reconciliation")}
      description={t("reconciliationDescription")}
      reason={t("reconciliation")}
      alternative={{ href: "/dashboard/finance/payments", label: t("viewPayments") }}
    />
  );
}
