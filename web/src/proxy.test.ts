// @vitest-environment node
import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import proxy, { countable, legacyRedirect, preferredLocale, refOf, sourceOf } from "./proxy";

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

// L'éditeur est servi sous [locale] comme les autres pages : plus de réécriture vers une ancienne route.
it("éditeur : passe par next-intl avec x-pathname, sans réécriture vers une route sans langue", () => {
  const r = proxy(req("/en/app/clips/12/edit"));
  expect(r.headers.get("x-middleware-request-x-pathname")).toBe("/en/app/clips/12/edit");
  expect(r.headers.get("x-middleware-rewrite") ?? "").not.toMatch(/^https?:\/\/[^/]+\/clips\//);
});

// next-intl pose NEXT_LOCALE en cookie de session par défaut : il écraserait le cookie d'un an posé à la connexion.
it("cookie de langue conservé un an (pas un cookie de session)", () => {
  const r = proxy(req("/en/app", { "accept-language": "fr" }));
  const cookie = r.headers.get("set-cookie") ?? "";
  expect(cookie).toMatch(/NEXT_LOCALE=en/);
  expect(cookie).toMatch(/Max-Age=31536000/i);
});

it("un x-pathname envoyé par le client est remplacé par le chemin réel", () => {
  const r = proxy(req("/fr/app/clips", { "x-pathname": "//evil.com" }));
  expect(r.headers.get("x-middleware-request-x-pathname")).toBe("/fr/app/clips");
});

describe("lien d'affiliation", () => {
  it("pose le cookie, compte le clic et retire ref de l'adresse", async () => {
    const waited: Promise<unknown>[] = [];
    const calls: [string, RequestInit][] = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = (async (url: string, init: RequestInit) => { calls.push([url, init]); return new Response(null, { status: 204 }); }) as typeof fetch;
    try {
      const res = proxy(req("/fr?ref=Toto&x=1", { "x-forwarded-for": "203.0.113.9" }),
        { waitUntil: (p: Promise<unknown>) => waited.push(p) } as never);
      await Promise.all(waited);
      expect(res.status).toBe(307);
      expect(res.headers.get("location")).toBe("http://localhost:3000/fr?x=1");
      const cookie = res.headers.get("set-cookie") ?? "";
      expect(cookie).toContain("clipy_ref=toto");
      expect(cookie.toLowerCase()).toContain("max-age=5184000");
      expect(calls[0][0]).toMatch(/\/affiliate\/click$/);
      expect(JSON.parse(calls[0][1].body as string)).toEqual({ slug: "toto" });
    } finally {
      globalThis.fetch = realFetch;
    }
  });

  it("ref invalide : adresse nettoyée, ni cookie ni clic", () => {
    const res = proxy(req("/fr?ref=%3Cscript%3E"), { waitUntil: () => { throw new Error("pas de clic"); } } as never);
    expect(res.status).toBe(307);
    expect(res.headers.get("set-cookie")).toBeNull();
    expect(refOf(new URLSearchParams("ref=a"))).toBeNull();
  });
});

describe("mesure d'audience", () => {
  const doc = { "sec-fetch-dest": "document", "user-agent": "Mozilla/5.0 Chrome/149", "cf-connecting-ip": "203.0.113.9",
                "cf-ipcountry": "FR" };

  it("utm_source : cookie de provenance posé et page comptée avec la nouvelle source", async () => {
    const waited: Promise<unknown>[] = [];
    const calls: [string, RequestInit][] = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = (async (url: string, init: RequestInit) => { calls.push([url, init]); return new Response(null, { status: 204 }); }) as typeof fetch;
    try {
      const res = proxy(req("/fr?utm_source=TikTok&utm_campaign=lancement", doc),
        { waitUntil: (p: Promise<unknown>) => waited.push(p) } as never);
      await Promise.all(waited);
      expect(res.headers.get("set-cookie")).toContain("clipy_src=TikTok%7Clancement");
      expect(calls[0][0]).toMatch(/\/visit$/);
      expect(JSON.parse(calls[0][1].body as string)).toMatchObject(
        { path: "/fr", ip: "203.0.113.9", source: "TikTok|lancement", country: "FR" });
    } finally {
      globalThis.fetch = realFetch;
    }
  });

  it("site d'origine retenu seulement sans provenance connue", () => {
    const q = new URLSearchParams();
    expect(sourceOf(q, "https://www.google.com/", undefined)).toBe("@www.google.com");
    expect(sourceOf(q, "https://www.google.com/", "tiktok|")).toBeNull();
    expect(sourceOf(q, "https://www.clipy.fr/fr", undefined)).toBeNull();
    expect(sourceOf(new URLSearchParams("utm_source=insta"), null, "tiktok|")).toBe("insta|");
  });

  it("ni robot, ni préchargement, ni compte connecté", () => {
    expect(countable(req("/fr", doc))).toBe(true);
    expect(countable(req("/fr", { ...doc, "user-agent": "Googlebot/2.1" }))).toBe(false);
    expect(countable(req("/fr", { ...doc, "next-router-prefetch": "1" }))).toBe(false);
    expect(countable(req("/fr", { ...doc, "sec-fetch-dest": "empty" }))).toBe(false);
    expect(countable(req("/fr", { ...doc, cookie: "cf_session=x" }))).toBe(false);
  });
});
