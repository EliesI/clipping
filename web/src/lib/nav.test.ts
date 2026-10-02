import { describe, expect, it } from "vitest";
import { loginUrl, safeNext } from "./nav";

describe("safeNext", () => {
  it("garde un chemin interne", () => expect(safeNext("/app/clips/3")).toBe("/app/clips/3"));
  it.each([null, undefined, "", "//evil.com", "https://evil.com", "/\\evil.com", "javascript:alert(1)", "app"])(
    "refuse %s", (v) => expect(safeNext(v as string | null | undefined)).toBe("/app"));
});

it("loginUrl encode le chemin de retour", () => {
  expect(loginUrl("/clips/3/edit")).toBe("/connexion?suite=%2Fclips%2F3%2Fedit");
});
