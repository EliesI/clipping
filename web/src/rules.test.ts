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
  "lib/og.tsx": "image d'aperçu des liens : couleurs de marque en dur (rendu hors CSS, pas de variables)",
  "components/app/auth/GoogleButton.tsx": "logo et bouton Google : couleurs imposées par la charte de Google",
};
/** Fond autorisé sous un `text-white` (frontière stricte : pas `bg-accent-soft`, `bg-accent-hover`, `bg-accent/10`). */
// bg-brand-indigo / bg-brand-fuchsia : couleurs des étapes de l'accueil (contraste vérifié par landing-contrast.test.ts)
const WHITE_TEXT_OK = /(?<![\w-])(?:bg-accent|bg-danger-solid|bg-scrim|bg-brand-indigo|bg-brand-fuchsia)(?![\w/-])|(?<![\w-])from-accent(?![\w-])/;
const WHITE_TEXT = /(?<![\w-])text-white(?![\w-])/;
/** Fond blanc/noir : jamais, sauf le visuel décoratif d'AuthVisual (voiles blancs sur le dégradé accent) et l'aperçu vidéo. */
const WHITE_BLACK_BG_ALLOWED = ["components/app/AuthVisual.tsx", "components/editor/editor.css",
  "components/app/auth/GoogleButton.tsx"];   // bouton Google : fond blanc/noir imposé par la charte de Google

/** Retire les commentaires (`//`, `/* *\/`, y compris JSX `{/* *\/}`) en respectant les chaînes : une apostrophe de
 *  commentaire ne doit pas ouvrir une fausse chaîne. `css` : seuls les `/* *\/` sont des commentaires. */
export function stripComments(text: string, css = false): string {
  let out = "";
  let i = 0;
  while (i < text.length) {
    const c = text[i], n = text[i + 1];
    if (c === "/" && n === "*") {
      const end = text.indexOf("*/", i + 2);
      i = end < 0 ? text.length : end + 2;
    } else if (!css && c === "/" && n === "/" && text[i - 1] !== ":") {
      while (i < text.length && text[i] !== "\n") i++;
    } else if (!css && (c === '"' || c === "'" || c === "`")) {
      let k = i + 1;
      while (k < text.length && text[k] !== c) k += text[k] === "\\" ? 2 : 1;
      out += text.slice(i, k + 1);
      i = k + 1;
    } else {
      out += c;
      i++;
    }
  }
  return out;
}

/** Chaînes de classes (littéraux) d'un fichier, commentaires retirés. */
export function classStrings(text: string, css = false): string[] {
  const code = stripComments(text, css);
  return [...code.matchAll(/(["'`])((?:\\.|(?!\1)[\s\S])*?)\1/g)].map((m) => m[2]);
}

/** Chaînes où `text-white` n'est pas posé sur un fond autorisé. */
export function badWhiteText(text: string): string[] {
  return classStrings(text).filter((c) => WHITE_TEXT.test(c) && !WHITE_TEXT_OK.test(c));
}

describe("détection du texte blanc (fixtures)", () => {
  it.each([
    'bg-accent text-white', 'hover:bg-accent-hover bg-accent text-white', 'bg-danger-solid text-white',
    'bg-scrim px-2 text-white', 'bg-linear-to-br from-accent to-accent-hover text-white',
    "x selection:bg-accent selection:text-white", "data-[state=checked]:bg-accent data-[state=checked]:text-white",
  ])("autorisé : %s", (c) => expect(badWhiteText(`<a className="${c}" />`)).toEqual([]));

  it.each([
    'bg-accent-soft text-white', 'hover:bg-accent-hover text-white', 'bg-accent/10 text-white', 'bg-danger text-white',
    'bg-danger-solid-x text-white', 'text-white', 'bg-scrimmed text-white', 'from-accent-soft text-white',
  ])("refusé : %s", (c) => expect(badWhiteText(`<a className="${c}" />`)).toHaveLength(1));

  it("une apostrophe de commentaire n'en masque pas un className fautif", () => {
    const src = `// garde d'accès au backoffice\nexport const A = () => <p className="text-white">x</p>;\n/* l'écran */`;
    expect(badWhiteText(src)).toEqual(['text-white']);
    expect(badWhiteText(`{/* d'abord */}<p className="text-white" />`)).toEqual(['text-white']);
  });

  it("un text-white commenté n'est pas signalé ; une adresse http:// n'est pas un commentaire", () => {
    expect(badWhiteText('// className="text-white"\nconst a = 1;')).toEqual([]);
    expect(badWhiteText('const u = "http://x"; const c = "text-white";')).toEqual(['text-white']);
  });
});

describe("règles de l'interface", () => {
  it("aucune couleur hexadécimale hors tokens", () => {
    const bad = SOURCES.filter((s) => !(s.file in HEX_ALLOWED) && /#[0-9a-fA-F]{3,8}\b/.test(s.text.replace(/&#\d+;/g, ""))).map((s) => s.file);
    expect(bad).toEqual([]);
  });

  it("pas de text-white hors fond accent / danger-solid / scrim", () => {
    const bad = SOURCES.filter((s) => !WHITE_BLACK_BG_ALLOWED.includes(s.file) && !s.file.endsWith(".css"))
      .flatMap((s) => badWhiteText(s.text).map((c) => `${s.file}: ${c.slice(0, 80)}`));
    expect(bad).toEqual([]);
  });

  it("pas de bg-white, bg-black ni fond noir/blanc en dur", () => {
    const bad = SOURCES.filter((s) => !WHITE_BLACK_BG_ALLOWED.includes(s.file)
      && (/(?<![\w-])bg-(white|black)(?![\w-])/.test(stripComments(s.text, s.file.endsWith(".css")))
        || /background(-color)?:\s*(black|white)\b/.test(stripComments(s.text, true)))).map((s) => s.file);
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

  it("session expirée en navigation client : chaque page du backoffice lit l'API par apiGet ou sessionUser", () => {
    // Next ne réexécute pas la mise en page commune (et sa garde) lors d'une navigation client
    // une page qui ne fait que rediriger (ancienne adresse) ne lit rien : la page d'arrivée fait la vérification
    const redirectOnly = (t: string) => /\bredirect\(/.test(t) && !/\b(fetch|api[A-Z]\w*)\s*[<(]/.test(t);
    const pages = SOURCES.filter((s) => s.file.startsWith("app/[locale]/app/") && /\/page\.tsx$/.test(s.file)
      && !redirectOnly(s.text));
    expect(pages.filter((s) => !/\b(apiGet|sessionUser)\s*[<(]/.test(s.text)).map((s) => s.file)).toEqual([]);
  });
});
