import { describe, expect, it } from "vitest";
import { guardPath, loginUrl, safeNext, withLocale } from "./nav";

describe("safeNext", () => {
  it("garde un chemin interne avec langue", () => expect(safeNext("/en/app/clips/3", "fr")).toBe("/en/app/clips/3"));
  it("préfixe un chemin sans langue", () => expect(safeNext("/app/clips/3", "en")).toBe("/en/app/clips/3"));
  it("garde la query et l'ancre", () => expect(safeNext("/fr/app?x=1#y", "fr")).toBe("/fr/app?x=1#y"));
  it("tableau de paramètres → défaut", () => expect(safeNext(["/app", "/x"], "fr")).toBe("/fr/app"));
  it.each([null, undefined, "", "//evil.com", "https://evil.com", "/\\evil.com", "/\t/evil.com", "/\n/evil.com",
           "/\r/evil.com", "/ /evil.com", "javascript:alert(1)", "app", "/app\\..\\evil", "/\x00/evil.com"])(
    "refuse %j", (v) => expect(safeNext(v as string | null | undefined, "fr")).toBe("/fr/app"));
});

it("loginUrl selon la langue", () => {
  expect(loginUrl("/fr/app/clips/3/edit", "fr")).toBe("/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F3%2Fedit");
  expect(loginUrl("/en/app", "en")).toBe("/en/login?suite=%2Fen%2Fapp");
});

it("withLocale remplace la langue d'un chemin interne", () => {
  expect(withLocale("/fr/app/clips/3?x=1", "en")).toBe("/en/app/clips/3?x=1");
  expect(withLocale("/en/app", "en")).toBe("/en/app");
  expect(withLocale("/fr", "en")).toBe("/en");
  expect(withLocale("/app", "en")).toBe("/en/app");
  expect(withLocale("//evil.com", "en")).toBe("/en/app");
});

describe("guardPath (x-pathname lu par la garde : l'en-tête peut venir du client)", () => {
  it.each([
    ["/fr/app/clips/3?etat=ready", "fr", "/fr/app/clips/3?etat=ready"],
    ["/en/app", "en", "/en/app"],
    ["/fr/app/help", "fr", "/fr/app/help"],
  ])("garde %j", (raw, locale, expected) => expect(guardPath(raw, locale as "fr" | "en")).toBe(expected));
  it.each([null, "", "//evil.com", "https://evil.com/fr/app", "/fr/app\\..\\evil", "/en/app", "/fr/connexion",
           "/fr/application", "/fr/app/\t/x", "/fr"])(
    "refuse %j → accueil du backoffice", (raw) => expect(guardPath(raw, "fr")).toBe("/fr/app"));
});
