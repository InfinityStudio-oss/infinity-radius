import { getTranslations } from "next-intl/server";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default async function Page() {
  const t = await getTranslations("admin");
  return (
    <ModuleUnavailable
      title={t("modules.tenantPlans.title")}
      description={t("modules.tenantPlans.description")}
      reason={t("unavailable.tenantPlans")}
    />
  );
}
