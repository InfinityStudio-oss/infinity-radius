import { getTranslations } from "next-intl/server";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default async function Page() {
  const t = await getTranslations("admin");
  return (
    <ModuleUnavailable
      title={t("modules.radius.title")}
      description={t("modules.radius.description")}
      reason={t("unavailable.network")}
    />
  );
}
