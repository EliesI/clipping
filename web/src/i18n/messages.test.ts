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
const NS = ["common", "seo", "nav", "landing", "auth", "dashboard", "clips", "clip", "editor", "settings", "help", "errors",
            "status", "billing", "addVideo", "moments", "progress", "legal", "scoring", "changelog", "affiliate", "tiktok",
            "captionPage"];
// les clés feuilles ne voient pas un espace de noms vide ({}) : on compare aussi les espaces de noms eux-mêmes
it.each([["fr", fr], ["en", en]] as const)("tous les espaces de noms existent (%s), et eux seuls", (_l, m) => {
  expect(Object.keys(m).sort()).toEqual([...NS].sort());
});
// codes renvoyés par les routes d'ajout de vidéo (clipfactory/api/videos.py) : chacun a son message
const ADD_VIDEO_CODES = ["bad_url", "private", "unavailable", "playlist", "no_duration", "bad_format", "too_big",
  "unreadable", "missing_parts", "bad_range", "too_many", "insufficient_credits", "unknown_upload", "sub_only", "youtube_unavailable",
  "upload_incomplete", "bad_profile", "bad_part", "upload_complete"];
it.each([["fr", fr], ["en", en]] as const)("chaque code d'erreur de l'ajout de vidéo est traduit (%s)", (_l, m) => {
  for (const code of ADD_VIDEO_CODES) expect(Object.keys(m.addVideo.errors)).toContain(code);
});
