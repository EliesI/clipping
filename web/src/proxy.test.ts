import { expect, it } from "vitest";
import { legacyRedirect, transitionRewrite } from "./proxy";

it.each([
  ["/connexion", "?suite=%2Fapp", "fr", "/fr/connexion?suite=%2Fapp"],
  ["/connexion", "", "en", "/en/login"],
  ["/inscription", "", "en", "/en/signup"],
  ["/app", "", "fr", "/fr/app"],
  ["/app/clips/12", "", "en", "/en/app/clips/12"],
  ["/clips/12/edit", "", "fr", "/fr/app/clips/12/edit"],
])("%s%s (%s) → %s", (path, search, locale, expected) => {
  expect(legacyRedirect(path, search, locale as "fr" | "en")).toBe(expected);
});

it("ignore les adresses déjà localisées", () => {
  expect(legacyRedirect("/fr/app", "", "fr")).toBeNull();
  expect(legacyRedirect("/backend/clips/1/render", "", "fr")).toBeNull();
});

// Transition (tâches 5 à 7) : les pages pas encore migrées sous [locale] sont servies par leur ancienne route.
it.each([
  ["/fr", "/"],
  ["/en/", "/"],
  ["/fr/app", "/app"],
  ["/en/app/clips/12", "/app/clips/12"],
  ["/fr/app/clips/12/edit", "/clips/12/edit"],
])("transition : %s → %s", (path, expected) => expect(transitionRewrite(path)).toBe(expected));

it("transition : laisse passer les pages déjà migrées", () => {
  expect(transitionRewrite("/fr/connexion")).toBeNull();
  expect(transitionRewrite("/en/login")).toBeNull();
  expect(transitionRewrite("/fr/application")).toBeNull();
});
