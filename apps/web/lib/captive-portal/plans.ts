/**
 * Plan-card logic for the customer portal.
 *
 * Marketing labels are computed, never invented:
 *  - "Popular" appears only on the package the TENANT chose to feature.
 *  - "Best value" and "Save X%" compare price per minute ONLY between
 *    packages that are otherwise the same product (same speed and same data
 *    allowance) — a 1-day 2 Mbps plan is not "cheaper" than a 1-hour
 *    20 Mbps one in any honest sense.
 *  - Savings are rounded DOWN and shown only from 5%, so the label never
 *    overstates what the customer saves.
 */

import { fill, type PortalCopy } from "@/lib/captive-portal/portal-i18n";

/** Mirrors CaptivePortalPackageRead in apps/api/app/schemas/captive_portal.py. */
export interface PortalPackage {
  id: string;
  name: string;
  description: string | null;
  price_tzs: string;
  duration_minutes: number | null;
  bytes_limit?: number | null;
  download_speed_kbps: number | null;
  upload_speed_kbps: number | null;
  device_limit: number;
}

export interface PlanBadges {
  popular: boolean;
  bestValue: boolean;
  savePercent: number | null;
}

const MIN_SAVING = 5;

function comparableKey(p: PortalPackage): string {
  return `${p.download_speed_kbps ?? "x"}|${p.bytes_limit ?? "x"}`;
}

function perMinute(p: PortalPackage): number | null {
  const price = Number(p.price_tzs);
  if (!p.duration_minutes || p.duration_minutes <= 0 || !(price > 0)) return null;
  return price / p.duration_minutes;
}

export function computeBadges(
  packages: readonly PortalPackage[],
  featuredId: string | null | undefined,
): Record<string, PlanBadges> {
  const out: Record<string, PlanBadges> = {};
  for (const p of packages) {
    out[p.id] = { popular: featuredId === p.id, bestValue: false, savePercent: null };
  }

  const groups = new Map<string, PortalPackage[]>();
  for (const p of packages) {
    if (perMinute(p) === null) continue;
    const key = comparableKey(p);
    groups.set(key, [...(groups.get(key) ?? []), p]);
  }

  for (const group of groups.values()) {
    if (group.length < 2) continue;
    const rates = group.map((p) => perMinute(p) as number);
    const min = Math.min(...rates);
    const max = Math.max(...rates);
    if (min === max) continue;

    const cheapest = group.filter((p) => perMinute(p) === min);
    const only = cheapest.length === 1 ? cheapest[0] : undefined;
    if (only) out[only.id] = { ...(out[only.id] as PlanBadges), bestValue: true };

    // Baseline: the shortest plan in the group (what you'd pay by buying
    // the smallest unit repeatedly).
    const base = [...group].sort((a, b) => (a.duration_minutes ?? 0) - (b.duration_minutes ?? 0))[0];
    if (!base) continue;
    const baseRate = perMinute(base) as number;
    for (const p of group) {
      if (p.id === base.id) continue;
      const saving = Math.floor((1 - (perMinute(p) as number) / baseRate) * 100);
      if (saving >= MIN_SAVING) out[p.id] = { ...(out[p.id] as PlanBadges), savePercent: saving };
    }
  }
  return out;
}

export function formatValidity(minutes: number | null | undefined, copy: PortalCopy): string {
  if (!minutes || minutes <= 0) return copy.noTimeLimit;
  if (minutes % 1440 === 0) {
    const n = minutes / 1440;
    return fill(n === 1 ? copy.days : copy.daysPlural, { n });
  }
  if (minutes % 60 === 0) {
    const n = minutes / 60;
    return fill(n === 1 ? copy.hours : copy.hoursPlural, { n });
  }
  return fill(copy.minutes, { n: minutes });
}

export function formatSpeedLabel(kbps: number | null | undefined): string | null {
  if (!kbps || kbps <= 0) return null;
  if (kbps >= 1024) {
    const mbps = kbps / 1024;
    return `${Number.isInteger(mbps) ? mbps : mbps.toFixed(1)} Mbps`;
  }
  return `${kbps} kbps`;
}

export function formatDataLabel(bytes: number | null | undefined, copy: PortalCopy): string {
  if (!bytes || bytes <= 0) return copy.unlimitedData;
  const gb = bytes / 1024 ** 3;
  if (gb >= 1) return `${Number.isInteger(gb) ? gb : gb.toFixed(1)} GB`;
  return `${Math.round(bytes / 1024 ** 2)} MB`;
}

export function formatPrice(amount: string | number | null | undefined): string {
  const value = Number(amount);
  if (amount === null || amount === undefined || Number.isNaN(value)) return "—";
  return `TZS ${new Intl.NumberFormat("en-TZ", { maximumFractionDigits: 0 }).format(value)}`;
}

/**
 * Tanzanian mobile number normalization, mirroring apps/api/app/core/phone.py
 * for instant feedback ONLY. The server re-normalizes and is the authority.
 */
export function normalizeTzPhone(raw: string): string | null {
  const cleaned = raw.replace(/[\s\-()]/g, "");
  const local = /^0([67]\d{8})$/.exec(cleaned);
  if (local) return `255${local[1]}`;
  const intl = /^\+?255([67]\d{8})$/.exec(cleaned);
  if (intl) return `255${intl[1]}`;
  return null;
}
