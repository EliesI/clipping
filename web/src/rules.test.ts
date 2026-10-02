// Règles de l'interface (docs/design.md § Règles) vérifiées sur les sources de web/src.
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const SRC = path.resolve(__dirname);
const rel = (f: string) => path.relative(SRC, f).split(path.sep).join("/");

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const f = path.join(dir, n);
    return statSync(f).isDirectory() ? walk(f) : [f];
  });
}
const isTest = (f: string) => /\.test\.tsx?$/.test(f) || f.includes("/test/");
const SOURCES = walk(SRC).filter((f) => /\.(tsx?|css)$/.test(f) && !isTest(f)).map((f) => ({ file: rel(f), text: readFileSync(f, "utf8") }));

/** Fichiers où une couleur hexadécimale est légitime, avec la raison (données de montage vidéo, pas des couleurs d'interface). */
const HEX_ALLOWED: Record<string, string> = {
  "styles/tokens.ts": "miroir des tokens",
  "app/globals.css": "définition des tokens",
  "styles/contrast.ts": "blanc de référence du calcul de contraste",
  "lib/panels.ts": "couleurs par défaut des éléments du montage (rendues dans la vidéo)",
  "lib/draw.ts": "fond noir du canevas d'aperçu vidéo",
};
/** `text-white` : seulement sur un fond accent, danger-solid ou scrim (paires testées dans contrast.test.ts). */
const WHITE_TEXT_OK = /(?:^|[\s"'`:\]])(?:[a-z-]+:)*(?:bg-accent|bg-danger-solid|bg-scrim|selection:bg-accent|data-\[state=checked\]:bg-accent)\b|from-accent/;
/** Fond blanc/noir : jamais, sauf le visuel décoratif d'AuthVisual (voiles blancs sur le dégradé accent) et l'aperçu vidéo. */
const WHITE_BLACK_BG_ALLOWED = ["components/app/AuthVisual.tsx", "components/editor/editor.css"];

const classNameStrings = (text: string) => [...text.matchAll(/(["'`])((?:\\.|(?!\1)[\s\S])*?)\1/g)].map((m) => m[2]);

describe("règles de l'interface", () => {
  it("aucune couleur hexadécimale hors tokens", () => {
    const bad = SOURCES.filter((s) => !(s.file in HEX_ALLOWED) && /#[0-9a-fA-F]{3,8}\b/.test(s.text.replace(/&#\d+;/g, ""))).map((s) => s.file);
    expect(bad).toEqual([]);
  });

  it("pas de text-white hors fond accent / danger-solid / scrim", () => {
    const bad: string[] = [];
    for (const s of SOURCES) {
      if (WHITE_BLACK_BG_ALLOWED.includes(s.file)) continue;
      for (const c of classNameStrings(s.text)) {
        if (/(^|[\s:])text-white\b/.test(c) && !WHITE_TEXT_OK.test(c)) bad.push(`${s.file}: ${c.slice(0, 80)}`);
      }
    }
    expect(bad).toEqual([]);
  });

  it("pas de bg-white, bg-black ni fond noir/blanc en dur", () => {
    const bad = SOURCES.filter((s) => !WHITE_BLACK_BG_ALLOWED.includes(s.file)
      && (/(^|[\s"'`:])bg-(white|black)\b/.test(s.text) || /background(-color)?:\s*(black|white)\b/.test(s.text))).map((s) => s.file);
    expect(bad).toEqual([]);
  });

  it("pas d'overflow-x masqué, ni d'overflow masqué sur html/body", () => {
    const bad: string[] = [];
    for (const s of SOURCES) {
      if (/overflow-x-hidden|overflow-x:\s*hidden/.test(s.text)) bad.push(`${s.file}: overflow-x masqué`);
      if (/<(html|body)\b[^>]*overflow/.test(s.text)) bad.push(`${s.file}: overflow sur html/body`);
      if (s.file.endsWith(".css") && /(^|[}\s,])(html|body)\b[^{}]*\{[^}]*overflow[^}]*:\s*hidden/.test(s.text)) bad.push(`${s.file}: overflow sur html/body (css)`);
      if (/@apply[^;]*overflow-(x-)?hidden/.test(s.text)) bad.push(`${s.file}: @apply overflow masqué`);
    }
    expect(bad).toEqual([]);
  });

  it("next/link n'est importé que par i18n/navigation.ts", () => {
    const bad = SOURCES.filter((s) => /from\s+["']next\/link["']/.test(s.text) && s.file !== "i18n/navigation.ts").map((s) => s.file);
    expect(bad).toEqual([]);
  });

  it("garde d'accès : les pages du backoffice n'importent pas requireUser, la mise en page l'appelle", () => {
    const base = "app/[locale]/app/";
    const pages = SOURCES.filter((s) => s.file.startsWith(base) && /\/page\.tsx$/.test(s.file));
    expect(pages.length).toBeGreaterThan(0);
    expect(pages.filter((s) => /import[^;]*\brequireUser\b/.test(s.text)).map((s) => s.file)).toEqual([]);
    const layout = SOURCES.find((s) => s.file === `${base}layout.tsx`);
    expect(layout?.text).toMatch(/\brequireUser\(/);
  });
});
