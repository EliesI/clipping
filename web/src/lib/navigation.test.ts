import { expect, it } from "vitest";
import fr from "../../messages/fr.json";
import en from "../../messages/en.json";
import { activeItem, NAV_ITEMS } from "./navigation";

it("entrée active : la plus précise pour le chemin", () => {
  expect(activeItem("/app/clips/12")?.key).toBe("clips");
  expect(activeItem("/app/clips/[id]")?.key).toBe("clips");
  expect(activeItem("/app")?.key).toBe("dashboard");
  expect(activeItem("/app/settings")?.key).toBe("settings");
  expect(activeItem("/application")).toBeUndefined();
});

it("les entrées « bientôt » n'ont pas d'adresse, les autres en ont une", () => {
  for (const i of NAV_ITEMS) expect(i.soon ? i.href === null : i.href !== null).toBe(true);
});

it.each([["fr", fr], ["en", en]] as const)("chaque entrée a son libellé nav.<key> (%s)", (_l, m) => {
  const nav = m.nav as Record<string, unknown>;
  for (const i of NAV_ITEMS) expect(typeof nav[i.key]).toBe("string");
  const groups = nav.groups as Record<string, unknown>;
  for (const g of new Set(NAV_ITEMS.map((i) => i.group))) expect(typeof groups[g]).toBe("string");
});
