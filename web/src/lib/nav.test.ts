import { describe, expect, it } from "vitest";
import { loginUrl, safeNext } from "./nav";

describe("safeNext", () => {
  it.each(["/app/clips/3", "/clips/3/edit", "/app?x=1#y"])("garde le chemin interne %s",
    (v) => expect(safeNext(v)).toBe(v));
  it.each([null, undefined, "", "//evil.com", "https://evil.com", "/\\evil.com", "javascript:alert(1)", "app",
    "/\t/evil.com", "/\n/evil.com", "/\r/evil.com", "/ /evil.com",
    "/app\\..\\evil", "/\x00/evil.com"])(
    "refuse %s", (v) => expect(safeNext(v as string | null | undefined)).toBe("/app"));
});

it("loginUrl encode le chemin de retour", () => {
  expect(loginUrl("/clips/3/edit")).toBe("/connexion?suite=%2Fclips%2F3%2Fedit");
});
