import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Network Agents"}
      description={"Network Agent services connecting the platform to routers."}
      reason={"Cross-tenant network views need the network service (Network Agent and FreeRADIUS), which isn't connected yet."}
    />
  );
}
