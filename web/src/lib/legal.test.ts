import { describe, expect, it, vi } from "vitest";

vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));
import { legalValues, termsKeys, TERMS } from "./legal";
import type { Legal } from "./session";

const LEGAL: Legal = {
  version: "2026-10-03",
  editeur: { denomination: "Elies Hariate EI", forme: "entrepreneur individuel", siren: "102 574 902",
             siret: "102 574 902 00015", adresse: "45 rue Léon Gambetta, 59188 Saint-Aubert, France",
             email_contact: "contact@clipy.fr", directeur_publication: "Elies Hariate",
             tva: "TVA non applicable, art. 293 B du CGI" },
  hebergeurs: [{ id: "hostinger", nom: "Hostinger International Ltd", adresse: null, site: "https://www.hostinger.fr" }],
  mediateur: { nom: null, site: null },
};

describe("pages légales", () => {
  it("valeurs : identité de l'éditeur", () => {
    expect(legalValues(LEGAL)).toMatchObject({ name: "Elies Hariate EI", siren: "102 574 902",
      email: "contact@clipy.fr", director: "Elies Hariate", product: "Clipy", site: "clipy.fr" });
  });
  it("médiation affichée seulement quand un médiateur est renseigné", () => {
    expect(termsKeys(LEGAL)).not.toContain("mediation");
    expect(termsKeys({ ...LEGAL, mediateur: { nom: "Médiateur X", site: "https://x.fr" } })).toEqual([...TERMS]);
  });
});
