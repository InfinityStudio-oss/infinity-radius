/** Mirrors apps/api/app/schemas/access_points.py and network_ops.py. */

export type Availability = "supported" | "setup_required" | "coming_soon";

export interface AccessPoint {
  id: string;
  name: string;
  vendor: "mikrotik" | "tp_link_omada" | "other";
  model: string | null;
  management_type: "router_managed" | "controller_managed" | "standalone";
  mac_address: string | null;
  ip_address: string | null;
  location_id: string | null;
  location_name: string | null;
  router_id: string | null;
  router_name: string | null;
  radius_state: "configured" | "not_configured" | "no_router";
  status: string;
  status_source: string | null;
  last_seen_at: string | null;
  client_count: number | null;
  sync_state: string;
  notes: string | null;
  created_at: string;
}

export interface VendorSupport {
  vendor: string;
  name: string;
  inventory: Availability;
  live_status: Availability;
  live_status_source: string | null;
  note: string;
}

export interface AccessPointOverview {
  summary: {
    total: number;
    online: number;
    offline: number;
    unknown: number;
    active_clients: number | null;
    pending_sync: number;
  };
  items: AccessPoint[];
  vendors: VendorSupport[];
  can_manage: boolean;
}

/** Which management types the API accepts for each vendor (catalog.py). */
export const ALLOWED_MANAGEMENT: Record<AccessPoint["vendor"], AccessPoint["management_type"][]> = {
  mikrotik: ["router_managed", "standalone"],
  tp_link_omada: ["controller_managed", "standalone"],
  other: ["standalone"],
};

export interface RouterOverviewRow {
  id: string;
  name: string;
  model: string | null;
  firmware_version: string | null;
  location_id: string | null;
  location_name: string | null;
  management_ip: string | null;
  status: string;
  last_seen_at: string | null;
  provisioning_status: string;
  active_sessions: number | null;
  radius_state: "configured" | "not_configured";
  hotspot_state: "configured" | "not_configured";
  network_agent_state: "not_configured" | "setup_required" | "provisioned";
  access_point_count: number;
}

export interface RouterOverview {
  summary: {
    total: number;
    online: number;
    offline: number;
    unknown: number;
    setup_incomplete: number;
    network_agent_configured: boolean;
    accounting_connected: boolean;
  };
  items: RouterOverviewRow[];
}

export interface RouterDetail {
  router: RouterOverviewRow;
  serial_number: string | null;
  mac_address: string | null;
  hotspot_network_cidr: string | null;
  hotspot_gateway_ip: string | null;
  hotspot_dns_servers: string | null;
  wireguard_tunnel_ip: string | null;
  wireguard_public_key: string | null;
  created_at: string;
  customers_served: number;
  accounting_connected: boolean;
  activity: { action: string; created_at: string; metadata: Record<string, unknown> | null }[];
}

export interface LiveSessionRow {
  id: string;
  state: string;
  customer_id: string | null;
  customer_name: string | null;
  customer_phone: string | null;
  username: string | null;
  package_name: string | null;
  router_id: string | null;
  router_name: string | null;
  site_name: string | null;
  ip_address: string | null;
  mac_address: string | null;
  started_at: string | null;
  ended_at: string | null;
  duration_seconds: number | null;
  bytes_in: number;
  bytes_out: number;
  bytes_total: number;
}

export interface LiveSessionPage {
  summary: { active: number; closed: number; accounting_connected: boolean; data_source: string };
  items: LiveSessionRow[];
  total: number;
  page: number;
  page_size: number;
}

export function formatSessionDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || seconds < 0) return "—";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h >= 24) return `${Math.floor(h / 24)}d ${h % 24}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

/** Builds a query string from defined, non-empty values only. */
export function queryString(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}
