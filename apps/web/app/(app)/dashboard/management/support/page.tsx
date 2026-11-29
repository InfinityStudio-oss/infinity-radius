"use client";

import { useTranslations } from "next-intl";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  const t = useTranslations("lists.unavailable");
  const tNav = useTranslations("nav.items");
  return (
    <ModuleUnavailable
      title={tNav("help")}
      description={t("helpDescription")}
      reason={t("help")}
      alternative={{ href: "/support", label: t("contactSupport") }}
    />
  );
}
