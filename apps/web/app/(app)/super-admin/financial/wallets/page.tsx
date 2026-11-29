import { getTranslations } from "next-intl/server";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default async function Page() {
  const t = await getTranslations("admin");
  return (
    <ModuleUnavailable
      title={t("modules.wallets.title")}
      description={t("modules.wallets.description")}
      reason={t("unavailable.wallets")}
      alternative={{ href: "/super-admin/financial/payment-infrastructure", label: t("unavailable.openInfrastructure") }}
    />
  );
}
