import { afterEach, describe, expect, it } from "vitest";
import { THEME_COOKIE, applyTheme } from "./theme";

const matchMediaOrigine = window.matchMedia;
afterEach(() => { window.matchMedia = matchMediaOrigine; document.documentElement.className = ""; document.cookie = `${THEME_COOKIE}=; max-age=0; path=/`; });

describe("applyTheme", () => {
  it("dark met la classe et le cookie", () => {
    applyTheme("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.cookie).toContain("theme=dark");
  });
  it("light enlève la classe", () => {
    document.documentElement.classList.add("dark");
    applyTheme("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });
  it("system suit prefers-color-scheme", () => {
    window.matchMedia = ((q: string) => ({ matches: q.includes("dark"), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    applyTheme("system");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.cookie).toContain("theme=system");
  });
});
