import { afterEach, expect, it, vi } from "vitest";
import {
  applyCleanUsername, cleanUsernameInput, displayNameSchema, fetchAvailability, initials, isUsername, shownName, usernameSchema,
} from "./username";

afterEach(() => vi.unstubAllGlobals());

it.each([
  ["abc", true], ["elies_hariate", true], ["a1_b2", true], ["x".repeat(24), true],
  ["ab", false], ["x".repeat(25), false], ["_abc", false], ["abc_", false], ["a__b", false], ["Abc", false],
  ["é_lie", false], ["ab-c", false], ["a b c", false],
])("format du pseudo %j → %s (mêmes règles que l'API)", (s, ok) => {
  expect(isUsername(s)).toBe(ok);
});

it("schéma : met en minuscules avant de valider", () => {
  expect(usernameSchema.parse(" Elies_H ")).toBe("elies_h");
  expect(usernameSchema.safeParse("a__b").error?.issues[0].message).toBe("usernameInvalid");
});

it("saisie : minuscules, sans @ ni espaces", () => {
  expect(cleanUsernameInput("@Elies H")).toBe("eliesh");
});

it("nom affiché : 50 caractères max, pas de caractère de contrôle, vide accepté", () => {
  expect(displayNameSchema.parse("  Elies  ")).toBe("Elies");
  expect(displayNameSchema.parse("   ")).toBe("");
  expect(displayNameSchema.safeParse("x".repeat(51)).error?.issues[0].message).toBe("displayNameTooLong");
  expect(displayNameSchema.safeParse("a\u0007b").error?.issues[0].message).toBe("displayNameInvalid");
});

it("nom montré et initiales : nom affiché, sinon pseudo", () => {
  expect(shownName({ username: "elies", display_name: "Elies H." })).toBe("Elies H.");
  expect(shownName({ username: "elies", display_name: null })).toBe("@elies");
  expect(initials({ username: "x", display_name: "Jean Dupont" })).toBe("JD");
  expect(initials({ username: "x", display_name: "élodie" })).toBe("ÉL");
  expect(initials({ username: "jean_dupont", display_name: null })).toBe("JD");
  expect(initials({ username: "elieshariate", display_name: "" })).toBe("EL");
});

it.each([
  [{ available: true, reason: null }, "available"],
  [{ available: false, reason: "taken" }, "taken"],
  [{ available: false, reason: "reserved" }, "reserved"],
  [{ available: false, reason: "invalid" }, "invalid"],
])("disponibilité %j → %s", async (body, expected) => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  expect(await fetchAvailability("moi")).toBe(expected);
  expect(fetchMock.mock.calls[0][0]).toBe("/backend/auth/username-available?username=moi");
});

it("disponibilité : API en erreur ou injoignable → null", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("", { status: 500 })));
  expect(await fetchAvailability("moi")).toBeNull();
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("réseau")));
  expect(await fetchAvailability("moi")).toBeNull();
});

it("nettoyage en place : le curseur reste là où il était", () => {
  const input = document.createElement("input");
  document.body.append(input);
  input.value = "abXcd";
  input.setSelectionRange(3, 3); // juste après le « X » tapé
  applyCleanUsername(input);
  expect(input.value).toBe("abxcd");
  expect(input.selectionStart).toBe(3);
  input.value = "ab cd"; // espace tapé au milieu : retiré, curseur recalé
  input.setSelectionRange(3, 3);
  applyCleanUsername(input);
  expect(input.value).toBe("abcd");
  expect(input.selectionStart).toBe(2);
  input.remove();
});
