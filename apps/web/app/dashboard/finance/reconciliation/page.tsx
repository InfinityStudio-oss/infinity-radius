import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Reconciliation"}
      description={"Cross-checks between provider settlement reports and your ledger."}
      reason={"Reconciliation reports aren't available to tenants yet. Payment statuses are already checked with the provider automatically — see each payment's status."}
      alternative={{ href: "/dashboard/finance/payments", label: "View payments" }}
    />
  );
}
