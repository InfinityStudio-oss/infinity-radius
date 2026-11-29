import { getTranslations } from "next-intl/server";
import { redirect } from "next/navigation";
import { AlertTriangle } from "lucide-react";
import { AccountStatusShell } from "@/components/account/account-status-shell";
import { getAccountStatus, requireUser } from "@/lib/auth";

export default async function ActionRequiredPage() {
  const t = await getTranslations("auth.account");
  await requireUser();
  const status = await getAccountStatus();

  if (status === null) {
    redirect("/login");
  }
  if (status.tenant_status !== "MORE_INFORMATION_REQUIRED") {
    redirect("/account/pending-review");
  }

  const message = status.verification?.more_information_message;

  return (
    <AccountStatusShell>
      <div className="flex flex-col items-center text-center">
        <span className="bg-warning/15 text-warning flex h-12 w-12 items-center justify-center rounded-full">
          <AlertTriangle size={22} />
        </span>
        <h1 className="text-on-surface mt-4 text-lg font-semibold">
          {t("actionRequired.title")}
        </h1>
        <p className="text-on-surface-variant mt-2 text-sm leading-relaxed">
          {t("actionRequired.body")}
        </p>

        {message && (
          <div className="border-outline-variant/40 bg-surface-container-lowest mt-4 w-full rounded-lg border p-4 text-left">
            <p className="text-on-surface-variant text-xs font-semibold uppercase tracking-wide">
              {t("actionRequired.message")}
            </p>
            <p className="text-on-surface mt-1.5 text-sm">{message}</p>
          </div>
        )}

        <p className="text-on-surface-variant mt-4 text-sm leading-relaxed">
          {t("actionRequired.selfService")}
        </p>

        <p className="text-on-surface-variant mt-6 text-xs">
          {t("support")}
        </p>
      </div>
    </AccountStatusShell>
  );
}
