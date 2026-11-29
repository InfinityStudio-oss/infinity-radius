import type { DataTableColumn } from "@infinity-radius/ui";
import { StatusBadge } from "@infinity-radius/ui";
import { formatBytes, humanize, statusVariant } from "@/lib/format";
import { formatDateTime } from "@/lib/payment-gateways";

export interface SessionRow {
  id: string;
  session_identifier: string | null;
  ip_address: string | null;
  bytes_in: number | null;
  bytes_out: number | null;
  started_at: string | null;
  ended_at: string | null;
  status: string;
}

export const SESSION_COLUMNS: DataTableColumn<SessionRow>[] = [
  { key: "session_identifier", header: "Session", render: (r) => <span className="font-mono text-xs">{r.session_identifier ?? "—"}</span> },
  { key: "ip_address", header: "IP address", render: (r) => <span className="font-mono text-xs">{r.ip_address ?? "—"}</span> },
  { key: "bytes_in", header: "Download", align: "right", render: (r) => formatBytes(r.bytes_in) },
  { key: "bytes_out", header: "Upload", align: "right", render: (r) => formatBytes(r.bytes_out) },
  { key: "started_at", header: "Started", render: (r) => formatDateTime(r.started_at) },
  { key: "ended_at", header: "Ended", render: (r) => (r.ended_at ? formatDateTime(r.ended_at) : "—") },
  { key: "status", header: "Status", render: (r) => <StatusBadge variant={statusVariant(r.status)} label={humanize(r.status)} /> },
];

/** Sessions are written by the RADIUS accounting path (Network Agent +
 * FreeRADIUS); without that infrastructure no new sessions are recorded. */
export const SESSION_SOURCE_NOTE =
  "Sessions are recorded from your routers through the network service. If no routers are connected, this list stays empty.";
