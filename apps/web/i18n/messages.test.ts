import { describe, expect, it } from "vitest";
import { CATALOGUE, leafKeys, messagesFor, type Messages } from "./messages";

function placeholders(text: string): string[] {
  // Top-level ICU argument names only ({count}, {name}); plural bodies use #.
  return [...text.matchAll(/\{(\w+)[,}]/g)].map((m) => m[1] ?? "").sort();
}

function valueAt(messages: Messages, path: string): unknown {
  return path.split(".").reduce<unknown>((node, key) => (node as Messages | undefined)?.[key], messages);
}

describe("translation catalogue", () => {
  const english = leafKeys(CATALOGUE.en);

  it("has every English key in Kiswahili — nothing silently falls back", () => {
    const swahili = new Set(leafKeys(CATALOGUE.sw));
    expect(english.filter((key) => !swahili.has(key))).toEqual([]);
  });

  it("has no Kiswahili keys that English lacks", () => {
    const en = new Set(english);
    expect(leafKeys(CATALOGUE.sw).filter((key) => !en.has(key))).toEqual([]);
  });

  it("uses the same placeholders in both languages", () => {
    const mismatched = english.filter((key) => {
      const en = valueAt(CATALOGUE.en, key);
      const sw = valueAt(CATALOGUE.sw, key);
      return typeof en === "string" && typeof sw === "string" && placeholders(en).join() !== placeholders(sw).join();
    });
    expect(mismatched).toEqual([]);
  });

  it("never contains an empty translation", () => {
    for (const locale of ["en", "sw"] as const) {
      const empty = leafKeys(CATALOGUE[locale]).filter((key) => {
        const value = valueAt(CATALOGUE[locale], key);
        return typeof value !== "string" || value.trim() === "";
      });
      expect(empty).toEqual([]);
    }
  });

  it("falls back to English for a key missing from a translation", () => {
    const original = CATALOGUE.sw.common as Messages;
    const { retry: _removed, ...withoutRetry } = original;
    CATALOGUE.sw.common = withoutRetry;
    try {
      expect(valueAt(messagesFor("sw"), "common.retry")).toBe("Try again");
      expect(valueAt(messagesFor("sw"), "common.cancel")).toBe("Ghairi");
    } finally {
      CATALOGUE.sw.common = original;
    }
  });
});
