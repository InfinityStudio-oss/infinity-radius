import { describe, expect, it } from "vitest";
import { smsSegments } from "./sms";

describe("smsSegments (mirrors the API)", () => {
  it("counts GSM-7 messages in 160/153 character parts", () => {
    expect(smsSegments("")).toBe(0);
    expect(smsSegments("a".repeat(160))).toBe(1);
    expect(smsSegments("a".repeat(161))).toBe(2);
    expect(smsSegments("a".repeat(306))).toBe(2);
    expect(smsSegments("a".repeat(307))).toBe(3);
  });

  it("counts extension characters twice", () => {
    expect(smsSegments("€".repeat(80))).toBe(1);
    expect(smsSegments("€".repeat(81))).toBe(2);
  });

  it("falls back to UCS-2, counting UTF-16 units", () => {
    expect(smsSegments("✓".repeat(70))).toBe(1);
    expect(smsSegments("✓".repeat(71))).toBe(2);
    expect(smsSegments("😀".repeat(35))).toBe(1); // 70 code units
    expect(smsSegments("😀".repeat(36))).toBe(2);
  });
});
