import { requireSuperAdmin } from "@/lib/auth";
import { SessionPersistenceGuard } from "@/components/auth/session-persistence-guard";
import { SuperAdminShell } from "@/components/super-admin/super-admin-shell";

export default async function SuperAdminLayout({ children }: { children: React.ReactNode }) {
  await requireSuperAdmin();
  return (
    <SuperAdminShell>
      <SessionPersistenceGuard />
      {children}
    </SuperAdminShell>
  );
}
