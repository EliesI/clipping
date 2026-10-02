import { afterEach, describe, expect, it, vi } from "vitest";
import { previousPage, trackPage } from "./lastPage";

afterEach(() => { sessionStorage.clear(); vi.restoreAllMocks(); });

describe("page précédente du backoffice (navigation client : document.referrer ne change pas)", () => {
  it("mémorise la page quittée à chaque changement d'adresse", () => {
    trackPage("/fr/app/clips/7");
    expect(previousPage("/fr/app/help")).toBeNull();
    trackPage("/fr/app/help");
    expect(previousPage("/fr/app/help")).toBe("/fr/app/clips/7");
  });

  it("un nouveau rendu de la même page ne remplace pas la page précédente", () => {
    trackPage("/fr/app");
    trackPage("/fr/app/help");
    trackPage("/fr/app/help");
    expect(previousPage("/fr/app/help")).toBe("/fr/app");
  });

  it("ignore la page courante et toute valeur qui n'est pas un chemin du backoffice", () => {
    sessionStorage.setItem("clipy:previous-page", "/fr/app/help");
    expect(previousPage("/fr/app/help")).toBeNull();
    sessionStorage.setItem("clipy:previous-page", "https://evil.example/x");
    expect(previousPage("/fr/app/help")).toBeNull();
  });

  it("stockage indisponible (navigation privée) : aucune erreur", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("bloqué"); });
    expect(() => trackPage("/fr/app")).not.toThrow();
    expect(previousPage("/fr/app/help")).toBeNull();
  });
});
