import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Settlements"}
      description={"Batch settlement runs between collections and your wallet."}
      reason={"Settlement batch reports aren't available yet. Every completed payment and withdrawal is already recorded in your ledger."}
      alternative={{ href: "/dashboard/finance/ledger", label: "View your ledger" }}
    />
  );
}
