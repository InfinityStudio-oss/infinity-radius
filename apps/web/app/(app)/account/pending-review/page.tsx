import { getTranslations } from "next-intl/server";
import { redirect } from "next/navigation";
import { CheckCircle2, Circle } from "lucide-react";
import { AccountStatusShell } from "@/components/account/account-status-shell";
import { getAccountStatus, requireUser } from "@/lib/auth";

const OTHER_STATUS_REDIRECTS: Record<string, string> = {
  MORE_INFORMATION_REQUIRED: "/account/action-required",
  REJECTED: "/account/rejected",
  SUSPENDED: "/account/suspended",
};

function ChecklistRow({ label, complete }: { label: string; complete: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      {complete ? (
        <CheckCircle2 size={16} className="text-success shrink-0" />
      ) : (
        <Circle size={16} className="text-outline shrink-0" />
      )}
      <span className={complete ? "text-on-surface text-sm" : "text-on-surface-variant text-sm"}>
        {label}
      </span>
      <span className="text-on-surface-variant ml-auto text-xs">
        {complete ? "complete" : "pending"}
      </span>
    </div>
  );
}

export default async function PendingReviewPage() {
  const t = await getTranslations("auth.account");
  await requireUser();
  const status = await getAccountStatus();

  if (status === null) {
    redirect("/login");
  }
  if (status.tenant_status === "ACTIVE") {
    redirect("/dashboard");
  }
  const otherRedirect = OTHER_STATUS_REDIRECTS[status.tenant_status];
  if (otherRedirect) {
    redirect(otherRedirect);
  }

  return (
    <AccountStatusShell>
      <h1 className="text-on-surface text-lg font-semibold">{t("pending.title")}</h1>
      <p className="text-on-surface-variant mt-1 text-sm">
        {t("pending.body")}
      </p>

      <div className="mt-6 space-y-3">
        <ChecklistRow label={t("pending.created")} complete />
        <ChecklistRow label={t("pending.emailVerified")} complete={status.email_verified} />
        <ChecklistRow label={t("pending.businessReview")} complete={false} />
        <ChecklistRow label={t("pending.access")} complete={false} />
      </div>

      <p className="text-on-surface-variant mt-6 text-xs">
        {t("support")}
      </p>
    </AccountStatusShell>
  );
}
