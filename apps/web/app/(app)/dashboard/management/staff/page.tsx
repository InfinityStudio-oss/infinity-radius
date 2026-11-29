"use client";

import { useTranslations } from "next-intl";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  const t = useTranslations("lists.unavailable");
  const tNav = useTranslations("nav.items");
  return (
    <ModuleUnavailable
      title={tNav("team")}
      description={t("teamDescription")}
      reason={t("team")}
    />
  );
}
