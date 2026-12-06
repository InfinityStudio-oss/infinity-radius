/** Mirrors AccessPointSetupGuide in apps/api/app/schemas/access_points.py. */
export type SetupCheckKey = "router_linked" | "router_hotspot" | "router_radius" | "network_agent" | "mac_recorded";

export interface AccessPointSetupGuide {
  access_point_id: string;
  name: string;
  vendor: "mikrotik" | "tp_link_omada" | "other";
  management_type: "router_managed" | "controller_managed" | "standalone";
  mac_address: string | null;
  ready: boolean;
  checks: { key: SetupCheckKey; ok: boolean; blocking: boolean }[];
  uplink: {
    router_id: string;
    router_name: string;
    bridge_interface: string;
    client_network: string | null;
    gateway_ip: string | null;
    dns_servers: string | null;
  } | null;
  authentication: {
    mode: "router_hotspot_radius";
    nas_router_name: string | null;
    nas_address: string | null;
    auth_port: number;
    accounting_port: number;
    shared_secret: "configured" | "not_configured";
  };
  captive_portal_url: string | null;
  walled_garden_domains: string[];
  router_commands: string | null;
}

/** Which localized step list fits this device. */
export function stepSet(guide: Pick<AccessPointSetupGuide, "vendor" | "management_type">):
  | { key: "mikrotik" | "tp_link_omada" | "other"; count: 4 }
  | { key: "controller"; count: 3 } {
  if (guide.management_type === "controller_managed") return { key: "controller", count: 3 };
  return { key: guide.vendor, count: 4 };
}
