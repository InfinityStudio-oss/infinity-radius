import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"RADIUS Users"}
      description={"Authentication identities for customers on your routers."}
      reason={"RADIUS user listing needs the network service, which isn't connected yet. Customer access is shown on their subscriptions."}
      alternative={{ href: "/dashboard/billing/subscriptions", label: "View subscriptions" }}
    />
  );
}
