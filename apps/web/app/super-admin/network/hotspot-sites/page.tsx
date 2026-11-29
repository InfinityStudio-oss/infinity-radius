import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Hotspot Sites"}
      description={"Hotspot sites across every tenant."}
      reason={"A cross-tenant site list isn't available yet."}
    />
  );
}
