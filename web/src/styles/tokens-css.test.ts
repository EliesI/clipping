import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { parseColor } from "./contrast";
import { TOKENS } from "./tokens";

const css = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8");

function declarations(selector: ":root" | ".dark"): Record<string, string> {
  const start = css.indexOf(`\n${selector} {`);
  const body = css.slice(start, css.indexOf("}", start));
  const out: Record<string, string> = {};
  for (const m of body.matchAll(/--([a-z-]+):\s*([^;]+);/g)) out[m[1]] = m[2].trim();
  // alias (« --sidebar: var(--surface) ») : remplacé par la valeur du token visé, déclaré dans le même bloc
  for (const [k, v] of Object.entries(out)) {
    const ref = /^var\(--([a-z-]+)\)$/.exec(v);
    if (ref) out[k] = out[ref[1]];
  }
  return out;
}

describe.each([["light", ":root"], ["dark", ".dark"]] as const)("tokens.ts = globals.css (%s)", (theme, selector) => {
  const decl = declarations(selector);
  const tokens = TOKENS[theme];
  it("mêmes noms de tokens", () => {
    expect(Object.keys(decl).sort()).toEqual(Object.keys(tokens).sort());
  });
  it("les variables de la barre latérale (shadcn) sont des alias de nos tokens", () => {
    for (const k of ["sidebar", "sidebar-foreground", "sidebar-accent", "sidebar-border", "sidebar-ring"]) expect(decl[k]).toBeDefined();
  });
  it.each(Object.keys(tokens))("%s", (name) => {
    expect(parseColor(decl[name])).toEqual(parseColor(tokens[name as keyof typeof tokens]));
  });
});
