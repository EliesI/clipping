import { expect, it } from "vitest";
import fr from "../../messages/fr.json";
import en from "../../messages/en.json";

function keys(o: Record<string, unknown>, p = ""): string[] {
  return Object.entries(o).flatMap(([k, v]) =>
    v && typeof v === "object" ? keys(v as Record<string, unknown>, `${p}${k}.`) : [`${p}${k}`]);
}
function values(o: Record<string, unknown>): unknown[] {
  return Object.values(o).flatMap((v) => (v && typeof v === "object" ? values(v as Record<string, unknown>) : [v]));
}

it("mêmes clés en FR et en EN", () => expect(keys(en).sort()).toEqual(keys(fr).sort()));
it("aucune valeur vide", () => {
  for (const v of [...values(fr), ...values(en)]) expect(typeof v === "string" && v.trim().length > 0).toBe(true);
});
const NS = ["common", "nav", "landing", "auth", "dashboard", "clips", "clip", "editor", "settings", "help", "errors",
            "status", "billing", "addVideo"];
// les clés feuilles ne voient pas un espace de noms vide ({}) : on compare aussi les espaces de noms eux-mêmes
it.each([["fr", fr], ["en", en]] as const)("tous les espaces de noms existent (%s), et eux seuls", (_l, m) => {
  expect(Object.keys(m).sort()).toEqual([...NS].sort());
});
