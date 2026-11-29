import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Team & Roles"}
      description={"Team members with access to this tenant's dashboard."}
      reason={"Managing team members and their roles from the dashboard isn't available yet."}
    />
  );
}
