import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Tenant Plans"}
      description={"Infinity Billing subscription plans for tenants."}
      reason={"Platform subscription plans and billing aren't available yet."}
    />
  );
}
