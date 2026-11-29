import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"System Logs"}
      description={"Infrastructure logs."}
      reason={"System log viewing isn't available yet. Platform actions are recorded in the audit log."}
      alternative={{ href: "/super-admin/operations/audit-logs", label: "Open Audit Logs" }}
    />
  );
}
