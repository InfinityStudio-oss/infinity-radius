import { ModuleUnavailable } from "@/components/shell/module-unavailable";

export default function Page() {
  return (
    <ModuleUnavailable
      title={"Routers"}
      description={"MikroTik routers across every tenant."}
      reason={"Cross-tenant network views need the network service (Network Agent and FreeRADIUS), which isn't connected yet."}
    />
  );
}
