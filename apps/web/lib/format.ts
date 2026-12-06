import type { StatusVariant } from "@infinity-radius/ui";
import { speedDisplay } from "@/lib/package-format";

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value < 1024) return `${value} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let size = value / 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(size < 10 ? 1 : 0)} ${units[unit]}`;
}

export function formatDuration(minutes: number | null | undefined): string {
  if (!minutes) return "—";
  if (minutes % 1440 === 0) return `${minutes / 1440} day${minutes === 1440 ? "" : "s"}`;
  if (minutes % 60 === 0) return `${minutes / 60} hour${minutes === 60 ? "" : "s"}`;
  return `${minutes} min`;
}

/** MikroTik rate limits read "k" as 1,000 bit/s: 1 Mbps = 1,000 kbps. */
export function formatSpeed(kbps: number | null | undefined): string {
  return speedDisplay(kbps) ?? "—";
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" }).format(new Date(value));
}

export function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value.replace(/_/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Generic status -> badge colour for list pages (packages, customers, routers, ...). */
export function statusVariant(status: string | null | undefined): StatusVariant {
  switch ((status ?? "").toLowerCase()) {
    case "active":
    case "online":
    case "unused":
    case "completed":
      return "success";
    case "pending":
    case "draft":
    case "provisioning":
      return "pending";
    case "degraded":
    case "suspended":
    case "quota_exceeded":
      return "warning";
    case "offline":
    case "void":
    case "failed":
    case "cancelled":
      return "danger";
    default:
      return "neutral";
  }
}
