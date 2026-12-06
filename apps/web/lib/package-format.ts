/**
 * Human package units. Packages are stored as whole minutes and whole
 * kbps (apps/api/app/core/units.py); MikroTik reads "k" as 1,000 bit/s,
 * so 1 Mbps is 1,000 kbps here, never 1,024.
 */

export type ValidityUnit = "minutes" | "hours" | "days" | "weeks" | "months";
export type SpeedUnit = "kbps" | "mbps" | "gbps";
export type AccessType = "hotspot" | "voucher" | "pppoe";

export const ACCESS_TYPES: AccessType[] = ["hotspot", "voucher", "pppoe"];
export const VALIDITY_UNITS: ValidityUnit[] = ["minutes", "hours", "days", "weeks", "months"];
export const SPEED_UNITS: SpeedUnit[] = ["kbps", "mbps", "gbps"];

const MINUTES_PER: Record<ValidityUnit, number> = {
  minutes: 1,
  hours: 60,
  days: 1440,
  weeks: 10080,
  months: 43200,
};
const KBPS_PER: Record<SpeedUnit, number> = { kbps: 1, mbps: 1000, gbps: 1_000_000 };

/** How a validity is SHOWN: days, hours or minutes — "30 Days", never 43200. */
export function validityDisplay(minutes: number | null | undefined): { count: number; unit: "minutes" | "hours" | "days" } | null {
  if (!minutes || minutes <= 0) return null;
  if (minutes % 1440 === 0) return { count: minutes / 1440, unit: "days" };
  if (minutes % 60 === 0) return { count: minutes / 60, unit: "hours" };
  return { count: minutes, unit: "minutes" };
}

/** How a validity is EDITED: the largest unit that divides it exactly. */
export function validityForForm(minutes: number | null | undefined): { value: string; unit: ValidityUnit } {
  if (!minutes || minutes <= 0) return { value: "", unit: "days" };
  for (const unit of ["months", "weeks", "days", "hours"] as const) {
    if (minutes % MINUTES_PER[unit] === 0) return { value: String(minutes / MINUTES_PER[unit]), unit };
  }
  return { value: String(minutes), unit: "minutes" };
}

export function speedForForm(kbps: number | null | undefined): { value: string; unit: SpeedUnit } {
  if (!kbps || kbps <= 0) return { value: "", unit: "mbps" };
  if (kbps % 1_000_000 === 0) return { value: String(kbps / 1_000_000), unit: "gbps" };
  if (kbps % 1000 === 0 || kbps >= 1000) return { value: trim(kbps / 1000), unit: "mbps" };
  return { value: String(kbps), unit: "kbps" };
}

export function toMinutes(value: number, unit: ValidityUnit): number {
  return value * MINUTES_PER[unit];
}

export function toKbps(value: number, unit: SpeedUnit): number {
  return Math.round(value * KBPS_PER[unit]);
}

function trim(n: number): string {
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(3)));
}

/** "5 Mbps", "1.5 Mbps", "512 Kbps", "1 Gbps" — or null when uncapped. */
export function speedDisplay(kbps: number | null | undefined): string | null {
  if (!kbps || kbps <= 0) return null;
  if (kbps >= 1_000_000) return `${trim(Number((kbps / 1_000_000).toFixed(2)))} Gbps`;
  if (kbps >= 1000) return `${trim(Number((kbps / 1000).toFixed(1)))} Mbps`;
  return `${kbps} Kbps`;
}

/** Data limits are shown in binary GB/MB, like the captive portal. */
export function dataForForm(bytes: number | null | undefined): { value: string; unit: "mb" | "gb" } {
  if (!bytes || bytes <= 0) return { value: "", unit: "gb" };
  const gb = bytes / 1024 ** 3;
  if (gb >= 1) return { value: trim(Number(gb.toFixed(3))), unit: "gb" };
  return { value: String(Math.round(bytes / 1024 ** 2)), unit: "mb" };
}

export function toBytes(value: number, unit: "mb" | "gb"): number {
  return Math.round(value * (unit === "gb" ? 1024 ** 3 : 1024 ** 2));
}
