import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"RADIUS"}
      description={"RADIUS servers authenticating hotspot customers."}
      reason={"Cross-tenant network views need the network service (Network Agent and FreeRADIUS), which isn't connected yet."}
    />
  );
}
