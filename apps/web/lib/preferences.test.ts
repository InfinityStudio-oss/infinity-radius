import { describe, expect, it } from "vitest";
import { resolveAccent, resolveAppearance, resolveDensity, resolveThemePreference } from "./preferences";

describe("appearance preferences", () => {
  it("maps each theme to a navigation and workspace tone", () => {
    expect(resolveAppearance("standard", false)).toEqual({ workspace: "light", nav: "dark" });
    expect(resolveAppearance("light", true)).toEqual({ workspace: "light", nav: "light" });
    expect(resolveAppearance("dark", false)).toEqual({ workspace: "dark", nav: "dark" });
    expect(resolveAppearance("system", true)).toEqual({ workspace: "dark", nav: "dark" });
    expect(resolveAppearance("system", false)).toEqual({ workspace: "light", nav: "dark" });
  });

  it("falls back to safe defaults for unknown cookie values", () => {
    expect(resolveThemePreference("neon")).toBe("standard");
    expect(resolveThemePreference(undefined)).toBe("standard");
    expect(resolveAccent("red")).toBe("blue");
    expect(resolveAccent("teal")).toBe("teal");
    expect(resolveDensity("tiny")).toBe("comfortable");
    expect(resolveDensity("compact")).toBe("compact");
  });
});
