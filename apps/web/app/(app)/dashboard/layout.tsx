import { redirect } from "next/navigation";
import { getPlatformSubscription, requireActiveTenantUser } from "@/lib/auth";
import { SessionPersistenceGuard } from "@/components/auth/session-persistence-guard";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { PlatformTrialBanner } from "@/components/subscription/platform-trial-banner";
import { PAYWALL_PATH } from "@/lib/platform-subscription";

export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  await requireActiveTenantUser();
  // Trial or subscription ended: the full-page subscription gate. The API
  // refuses operational requests either way; this only avoids a dashboard
  // full of errors.
  const subscription = await getPlatformSubscription();
  if (subscription?.billing_enabled && !subscription.access_allowed) {
    redirect(PAYWALL_PATH);
  }
  return (
    <DashboardShell>
      <SessionPersistenceGuard />
      {subscription && <PlatformTrialBanner subscription={subscription} />}
      {children}
    </DashboardShell>
  );
}
