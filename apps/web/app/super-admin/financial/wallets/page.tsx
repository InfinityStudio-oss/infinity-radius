import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Wallets"}
      description={"Tenant wallet balances."}
      reason={"A cross-tenant wallet list isn't available yet. Each tenant's custody mode and open withdrawals are on Payment Infrastructure."}
      alternative={{ href: "/super-admin/financial/payment-infrastructure", label: "Open Payment Infrastructure" }}
    />
  );
}
