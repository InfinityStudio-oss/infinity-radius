import { requireActiveTenantUser } from "@/lib/auth";
import { SessionPersistenceGuard } from "@/components/auth/session-persistence-guard";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";

export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  await requireActiveTenantUser();
  return (
    <DashboardShell>
      <SessionPersistenceGuard />
      {children}
    </DashboardShell>
  );
}
