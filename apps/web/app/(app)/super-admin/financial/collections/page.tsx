import { getTranslations } from "next-intl/server";
import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default async function Page() {
  const t = await getTranslations("admin");
  return (
    <ModuleUnavailable
      title={t("modules.payments.title")}
      description={t("modules.payments.description")}
      reason={t("unavailable.payments")}
      alternative={{ href: "/super-admin/financial/payment-infrastructure", label: t("unavailable.openInfrastructure") }}
    />
  );
}
