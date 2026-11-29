import { getTranslations } from "next-intl/server";
import { redirect } from "next/navigation";
import { ShieldOff } from "lucide-react";
import { AccountStatusShell } from "@/components/account/account-status-shell";
import { getAccountStatus, requireUser } from "@/lib/auth";

export default async function SuspendedPage() {
  const t = await getTranslations("auth.account");
  await requireUser();
  const status = await getAccountStatus();

  if (status === null) {
    redirect("/login");
  }
  if (status.tenant_status !== "SUSPENDED") {
    redirect("/account/pending-review");
  }

  return (
    <AccountStatusShell>
      <div className="flex flex-col items-center text-center">
        <span className="bg-error/15 text-error flex h-12 w-12 items-center justify-center rounded-full">
          <ShieldOff size={22} />
        </span>
        <h1 className="text-on-surface mt-4 text-lg font-semibold">{t("suspended.title")}</h1>
        <p className="text-on-surface-variant mt-2 text-sm leading-relaxed">
          {t("suspended.body")}
        </p>
        <p className="text-on-surface-variant mt-6 text-xs">
          {t("support")}
        </p>
      </div>
    </AccountStatusShell>
  );
}
