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
it("tous les espaces de noms existent", () => {
  const ns = ["common", "nav", "landing", "auth", "dashboard", "clips", "clip", "editor", "settings", "help", "errors",
              "status"];
  expect(Object.keys(fr).sort()).toEqual([...ns].sort());
});
