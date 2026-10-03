import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";
import { CONTRAST_PAIRS, TOKENS } from "./tokens";

describe("contrastRatio", () => {
  it("noir sur blanc = 21", () => expect(contrastRatio("#000000", "#FFFFFF")).toBeCloseTo(21, 1));
  it("identique = 1", () => expect(contrastRatio("#7C3AED", "#7C3AED")).toBeCloseTo(1, 5));
  it("compose le rgba sur le fond", () =>
    expect(contrastRatio("rgba(255,255,255,0.08)", "#0B0B10", "#0B0B10")).toBeLessThan(1.5));
});

describe.each(["light", "dark"] as const)("paires de contraste (%s)", (theme) => {
  it.each(CONTRAST_PAIRS.map((p) => [p.label, p] as const))("%s", (_label, p) => {
    const fg = p.fg === "white" ? "#FFFFFF" : TOKENS[theme][p.fg];
    const bg = TOKENS[theme][p.bg];
    expect(contrastRatio(fg, bg, p.under ?? TOKENS[theme].canvas)).toBeGreaterThanOrEqual(p.min);
  });
});
