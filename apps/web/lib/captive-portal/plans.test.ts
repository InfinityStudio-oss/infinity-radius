import { describe, expect, it } from "vitest";
import { computeBadges, formatDataLabel, formatValidity, normalizeTzPhone, type PortalPackage } from "./plans";
import { PORTAL_COPY } from "./portal-i18n";

function pkg(id: string, price: string, minutes: number | null, speed: number | null = 2048, bytes: number | null = null): PortalPackage {
  return {
    id,
    name: id,
    description: null,
    price_tzs: price,
    duration_minutes: minutes,
    bytes_limit: bytes,
    download_speed_kbps: speed,
    upload_speed_kbps: null,
    device_limit: 1,
  };
}

describe("computeBadges", () => {
  it("marks Popular only on the tenant's featured package", () => {
    const badges = computeBadges([pkg("a", "500", 60), pkg("b", "1000", 1440)], "a");
    expect(badges.a?.popular).toBe(true);
    expect(badges.b?.popular).toBe(false);
    expect(computeBadges([pkg("a", "500", 60)], null).a?.popular).toBe(false);
  });

  it("computes savings against the shortest plan of the same product, rounded down", () => {
    // 1h = 500 (8.33/min); 1 day = 1000 (0.69/min) -> 91.67% cheaper -> 91.
    const badges = computeBadges([pkg("hour", "500", 60), pkg("day", "1000", 1440)], null);
    expect(badges.day?.savePercent).toBe(91);
    expect(badges.day?.bestValue).toBe(true);
    expect(badges.hour?.savePercent).toBeNull();
    expect(badges.hour?.bestValue).toBe(false);
  });

  it("never compares different products (speed or data cap)", () => {
    const badges = computeBadges([pkg("fast-hour", "500", 60, 20480), pkg("slow-day", "1000", 1440, 1024)], null);
    expect(badges["fast-hour"]).toEqual({ popular: false, bestValue: false, savePercent: null });
    expect(badges["slow-day"]).toEqual({ popular: false, bestValue: false, savePercent: null });
  });

  it("hides savings under 5% and ties for best value", () => {
    const small = computeBadges([pkg("a", "100", 60), pkg("b", "196", 120)], null);
    expect(small.b?.savePercent).toBeNull(); // 2% saving is not advertised
    const tie = computeBadges([pkg("a", "100", 60), pkg("b", "100", 60)], null);
    expect(tie.a?.bestValue).toBe(false);
    expect(tie.b?.bestValue).toBe(false);
  });

  it("ignores free and unlimited-duration packages", () => {
    const badges = computeBadges([pkg("free", "0", 60), pkg("forever", "5000", null), pkg("day", "1000", 1440)], null);
    expect(Object.values(badges).every((b) => !b.bestValue && b.savePercent === null)).toBe(true);
  });
});

describe("formatting", () => {
  it("formats validity in both languages", () => {
    expect(formatValidity(1440, PORTAL_COPY.en)).toBe("1 day");
    expect(formatValidity(4320, PORTAL_COPY.sw)).toBe("Siku 3");
    expect(formatValidity(180, PORTAL_COPY.en)).toBe("3 hrs");
    expect(formatValidity(45, PORTAL_COPY.en)).toBe("45 min");
    expect(formatValidity(null, PORTAL_COPY.en)).toBe("No time limit");
  });

  it("formats data caps", () => {
    expect(formatDataLabel(null, PORTAL_COPY.en)).toBe("Unlimited data");
    expect(formatDataLabel(1024 ** 3, PORTAL_COPY.en)).toBe("1 GB");
    expect(formatDataLabel(500 * 1024 ** 2, PORTAL_COPY.en)).toBe("500 MB");
  });
});

describe("normalizeTzPhone", () => {
  it.each([
    ["0712 345 678", "255712345678"],
    ["+255 754-000-111", "255754000111"],
    ["255612345678", "255612345678"],
  ])("normalizes %s", (raw, expected) => {
    expect(normalizeTzPhone(raw)).toBe(expected);
  });

  it.each(["12345", "0812345678", "+254712345678", "07123456789"])("rejects %s", (raw) => {
    expect(normalizeTzPhone(raw)).toBeNull();
  });
});
