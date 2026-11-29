import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Support"}
      description={"Tenant support tickets."}
      reason={"Support ticketing isn't available yet."}
    />
  );
}
