import { getTranslations } from "next-intl/server";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default async function Page() {
  const t = await getTranslations("admin");
  return (
    <ModuleUnavailable
      title={t("modules.systemLogs.title")}
      description={t("modules.systemLogs.description")}
      reason={t("unavailable.systemLogs")}
      alternative={{ href: "/super-admin/operations/audit-logs", label: t("unavailable.openAuditLogs") }}
    />
  );
}
