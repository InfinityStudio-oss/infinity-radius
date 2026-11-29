import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Payments"}
      description={"Customer payments across every tenant."}
      reason={"A cross-tenant payment list isn't available yet. Per-tenant 30-day payment volume and failures are on Payment Infrastructure."}
      alternative={{ href: "/super-admin/financial/payment-infrastructure", label: "Open Payment Infrastructure" }}
    />
  );
}
