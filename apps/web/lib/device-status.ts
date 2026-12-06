import type { AccessPoint, RouterOverviewRow } from "@/lib/network";

/**
 * One status model for every network device. A device is ONLINE only when
 * something real (the Network Agent, a controller) reported it — never
 * because its database row exists.
 */
export type DeviceStatus =
  | "ONLINE"
  | "OFFLINE"
  | "PROVISIONING"
  | "SYNC_PENDING"
  | "SETUP_REQUIRED"
  | "UNKNOWN"
  | "DEGRADED";

export function routerStatus(router: RouterOverviewRow, agentConfigured: boolean): DeviceStatus {
  if (router.provisioning_status !== "completed") return "PROVISIONING";
  if (!agentConfigured || router.network_agent_state !== "provisioned") return "SETUP_REQUIRED";
  return reported(router.status);
}

export function accessPointStatus(ap: AccessPoint, liveStatusSupported: boolean): DeviceStatus {
  if (ap.sync_state === "pending") return "SYNC_PENDING";
  if (!liveStatusSupported) return ap.status === "online" || ap.status === "offline" ? reported(ap.status) : "SETUP_REQUIRED";
  return reported(ap.status);
}

function reported(status: string | null | undefined): DeviceStatus {
  switch (status) {
    case "online":
      return "ONLINE";
    case "offline":
      return "OFFLINE";
    case "degraded":
      return "DEGRADED";
    default:
      return "UNKNOWN";
  }
}
