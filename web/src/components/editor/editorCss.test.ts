// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";

const css = readFileSync(path.join(__dirname, "editor.css"), "utf8");

it("timeline tactile : l'appui long (saisie d'un bloc) ne sélectionne pas de texte et n'ouvre pas de menu", () => {
  const rule = css.match(/\.tl-content\s*\{([^}]*)\}/)?.[1] ?? "";
  expect(rule).toMatch(/(^|[\s;])user-select:\s*none/);
  expect(rule).toMatch(/-webkit-user-select:\s*none/);
  expect(rule).toMatch(/-webkit-touch-callout:\s*none/);
});
