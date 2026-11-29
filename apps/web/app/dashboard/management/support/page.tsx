import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Help"}
      description={"Get help with Infinity Billing."}
      reason={"In-app support tickets aren't built yet. You can reach the Infinity Billing team by email or phone in the meantime."}
      alternative={{ href: "/support", label: "Contact support" }}
    />
  );
}
