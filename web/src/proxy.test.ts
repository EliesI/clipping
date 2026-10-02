// @vitest-environment node
import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import proxy, { legacyRedirect, preferredLocale, transitionRewrite } from "./proxy";

const req = (url: string, headers: Record<string, string> = {}) =>
  new NextRequest(new URL(url, "http://localhost:3000"), { headers });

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

describe("preferredLocale (même négociation que next-intl)", () => {
  it.each([
    ["de,en;q=0.9", "en"],
    ["en-US,en;q=0.9", "en"],
    ["fr-FR,fr;q=0.9,en;q=0.8", "fr"],
    ["de;q=0.9,en;q=0.5,fr;q=0.8", "fr"],
    ["en;q=0.2,fr;q=0.1", "en"],
    ["es,de", "fr"],
    ["", "fr"],
    ["en;q=0", "fr"],
  ])("Accept-Language %j → %s", (accept, expected) => {
    expect(preferredLocale(req("/connexion", { "accept-language": accept }))).toBe(expected);
  });

  it("le cookie NEXT_LOCALE prime", () => {
    expect(preferredLocale(req("/", { "accept-language": "en", cookie: "NEXT_LOCALE=fr" }))).toBe("fr");
  });
});

it("ancienne adresse : 307 vers la langue négociée, query conservée", () => {
  const r = proxy(req("/connexion?suite=%2Fapp", { "accept-language": "de,en;q=0.9" }));
  expect(r.status).toBe(307);
  expect(r.headers.get("location")).toBe("http://localhost:3000/en/login?suite=%2Fapp");
});

it("/ et /connexion détectent la même langue", () => {
  const h = { "accept-language": "de,en;q=0.9" };
  expect(proxy(req("/", h)).headers.get("location")).toMatch(/\/en$/);
  expect(proxy(req("/connexion", h)).headers.get("location")).toMatch(/\/en\/login$/);
});

// En-tête lu par les gardes serveur (tâche 5) : Next transmet à la requête en aval les en-têtes listés dans
// x-middleware-override-headers, avec leur valeur dans x-middleware-request-<nom>.
it.each(["/fr/connexion?suite=%2Ffr%2Fapp&x=1", "/en/app/clips/3?etat=ready"])(
  "transmet x-pathname (chemin et query) à la requête en aval : %s", (url) => {
    const r = proxy(req(url));
    expect(r.headers.get("x-middleware-override-headers")?.split(",")).toContain("x-pathname");
    expect(r.headers.get("x-middleware-request-x-pathname")).toBe(url);
  });

// Transition (tâche 7) : les pages pas encore migrées sous [locale] sont servies par leur ancienne route.
it.each([
  ["/fr/app/clips/12/edit", "/clips/12/edit"],
])("transition : %s → %s", (path, expected) => expect(transitionRewrite(path)).toBe(expected));

it("transition : laisse passer les pages déjà migrées", () => {
  expect(transitionRewrite("/fr")).toBeNull();
  expect(transitionRewrite("/en/")).toBeNull();
  expect(transitionRewrite("/fr/connexion")).toBeNull();
  expect(transitionRewrite("/en/login")).toBeNull();
  expect(transitionRewrite("/fr/application")).toBeNull();
  expect(transitionRewrite("/fr/app")).toBeNull();
  expect(transitionRewrite("/en/app/clips/12")).toBeNull();
  expect(transitionRewrite("/fr/app/clips?etat=ready")).toBeNull();
});
