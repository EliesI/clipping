// Contrastes de la page d'accueil (WCAG AA) : chaque couple texte / fond qu'elle utilise, dans les deux thèmes.
// Texte courant : 4,5 ; gros titres (≥ 24 px, ou 18,66 px en gras) et éléments graphiques : 3.
import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";
import { TOKENS } from "./tokens";

type Theme = "light" | "dark";
type Pair = { label: string; fg: (t: Theme) => string; bg: (t: Theme) => string; under?: (t: Theme) => string; min: 4.5 | 3 };

const tok = (name: keyof (typeof TOKENS)["light"]) => (t: Theme) => TOKENS[t][name];
const white = () => "#FFFFFF";
/** Fond d'un token à `a` d'opacité, posé sur le fond de page. */
const over = (name: keyof (typeof TOKENS)["light"], a: number) => (t: Theme) => {
  const hex = TOKENS[t][name].replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return `rgba(${r},${g},${b},${a})`;
};

/** Fond composé de plusieurs couches translucides posées l'une sur l'autre (de la plus basse à la plus haute). */
function stack(base: string, ...layers: [string, number][]): string {
  const rgb = (h: string) => [0, 2, 4].map((i) => parseInt(h.replace("#", "").slice(i, i + 2), 16));
  let [r, g, b] = rgb(base);
  for (const [hex, a] of layers) {
    const [r2, g2, b2] = rgb(hex);
    [r, g, b] = [r2 * a + r * (1 - a), g2 * a + g * (1 - a), b2 * a + b * (1 - a)];
  }
  return "#" + [r, g, b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
}
/** Intensités du fond du héros (HeroBackground) par thème : dégradé tournant, taches fuchsia, violette, indigo. */
const HERO_ALPHA = { light: [0.15, 0.1, 0.12, 0.1], dark: [0.5, 0.3, 0.45, 0.35] } as const;
/** Pire cas du fond du héros : dégradé tournant sur sa couleur la plus claire, puis les taches qui peuvent se
 *  croiser derrière le texte, sans le flou ni le vignettage qui ne font que les atténuer. */
const heroWorst = (color: "accent" | "brand-fuchsia" | "brand-indigo") => (t: Theme) => {
  const [c, f, a, i] = HERO_ALPHA[t];
  return stack(TOKENS[t].hero, [TOKENS[t][color], c], [TOKENS[t]["brand-fuchsia"], f], [TOKENS[t].accent, a],
    [TOKENS[t]["brand-indigo"], i]);
};

const PAIRS: Pair[] = [
  // héros sombre (dégradé violet et noir) : titre, mot clé en dégradé, texte, badge, liens, légende du carrousel
  { label: "héros : texte clair sur le fond sombre", fg: tok("hero-ink"), bg: tok("hero"), min: 4.5 },
  { label: "héros : texte secondaire", fg: tok("hero-muted"), bg: tok("hero"), min: 4.5 },
  { label: "héros : mot clé (début du dégradé)", fg: tok("hero-accent"), bg: tok("hero"), min: 4.5 },
  { label: "héros : mot clé (fin du dégradé)", fg: tok("hero-accent-end"), bg: tok("hero"), min: 4.5 },
  { label: "héros : texte secondaire sur une tache violette (accent à 35 %)", fg: tok("hero-muted"), bg: over("accent", 0.35), under: tok("hero"), min: 4.5 },
  { label: "héros : texte clair sur une tache fuchsia (35 %)", fg: tok("hero-ink"), bg: over("brand-fuchsia", 0.35), under: tok("hero"), min: 4.5 },
  // héros, pire cas : couches les plus claires empilées derrière le titre, le texte, les liens et la légende
  ...(["accent", "brand-fuchsia", "brand-indigo"] as const).flatMap((c) => [
    { label: `héros (pire cas, dégradé ${c}) : titre`, fg: tok("hero-ink"), bg: heroWorst(c), min: 4.5 as const },
    { label: `héros (pire cas, dégradé ${c}) : texte, liens, légende`, fg: tok("hero-muted"), bg: heroWorst(c), min: 4.5 as const },
    { label: `héros (pire cas, dégradé ${c}) : mot clé, début`, fg: tok("hero-accent"), bg: heroWorst(c), min: 3 as const },
    { label: `héros (pire cas, dégradé ${c}) : mot clé, fin`, fg: tok("hero-accent-end"), bg: heroWorst(c), min: 3 as const },
    { label: `héros (pire cas, dégradé ${c}) : badge (texte sur voile sombre à 60 %)`, fg: tok("hero-ink"),
      bg: over("hero", 0.6), under: heroWorst(c), min: 4.5 as const },
    { label: `héros (pire cas, dégradé ${c}) : point actif du carrousel`, fg: tok("hero-accent"), bg: heroWorst(c), min: 3 as const },
  ]),
  // barre « Colle ton lien » (sur le héros et sur l'encadré final) et ses boutons
  { label: "barre de lien : texte", fg: tok("ink"), bg: tok("surface"), min: 4.5 },
  { label: "barre de lien : exemple qui s'écrit", fg: tok("ink-faint"), bg: tok("surface"), min: 4.5 },
  { label: "barre de lien : puces", fg: tok("ink-muted"), bg: tok("surface"), min: 4.5 },
  { label: "bouton « Créer »", fg: white, bg: tok("accent"), min: 4.5 },
  { label: "encadré final : barre de lien sur voile sombre", fg: white, bg: tok("scrim"), under: tok("accent-hover"), min: 4.5 },
  // étapes : couleurs des trois étapes (numéros, badges), textes des maquettes
  { label: "étape 1 : blanc sur indigo", fg: white, bg: tok("brand-indigo"), min: 4.5 },
  { label: "étape 2 : blanc sur violet", fg: white, bg: tok("accent"), min: 4.5 },
  { label: "étape 3 : blanc sur fuchsia", fg: white, bg: tok("brand-fuchsia"), min: 4.5 },
  { label: "étapes : texte de badge sur indigo à 10 %", fg: tok("ink"), bg: over("brand-indigo", 0.1), under: tok("surface"), min: 4.5 },
  { label: "étapes : texte de badge sur violet à 10 %", fg: tok("ink"), bg: over("accent", 0.1), under: tok("surface"), min: 4.5 },
  { label: "étapes : texte de badge sur fuchsia à 10 %", fg: tok("ink"), bg: over("brand-fuchsia", 0.1), under: tok("surface"), min: 4.5 },
  { label: "étapes : pastille de la section", fg: tok("accent-ink"), bg: tok("accent-soft"), min: 4.5 },
  { label: "étapes : numéro inactif", fg: tok("ink-muted"), bg: tok("border"), under: tok("surface-raised"), min: 4.5 },
  { label: "étapes : texte secondaire des maquettes", fg: tok("ink-muted"), bg: tok("surface-raised"), min: 4.5 },
  { label: "étapes : étiquette en coin", fg: tok("ink-faint"), bg: tok("surface"), min: 4.5 },
  { label: "étapes : coche « prêt »", fg: tok("success-ink"), bg: tok("surface"), min: 4.5 },
  { label: "étapes : pastille sur vidéo (voile sur vidéo claire)", fg: white, bg: tok("scrim"), under: white, min: 4.5 },
  // bandeau des plateformes (fond surface à 60 % sur la page)
  { label: "bandeau : sur-titre", fg: tok("ink-faint"), bg: over("surface", 0.6), under: tok("canvas"), min: 4.5 },
  { label: "bandeau : nom de plateforme", fg: tok("ink"), bg: tok("surface"), min: 4.5 },
  { label: "bandeau : précision", fg: tok("ink-faint"), bg: tok("surface"), min: 4.5 },
  // bento : badges, onglets de sous-titres, aperçu des styles sur fond sombre
  { label: "bento : icône et badge", fg: tok("accent-ink"), bg: tok("accent-soft"), min: 4.5 },
  { label: "bento : onglet actif", fg: white, bg: tok("accent"), min: 4.5 },
  { label: "bento : aperçu de sous-titre (fond toujours sombre)", fg: tok("night-ink"), bg: tok("night"), min: 4.5 },
  { label: "bento : mot fort du style Impact", fg: tok("night-accent"), bg: tok("night"), min: 4.5 },
  // encadré final violet : tout le texte en blanc plein (translucide, il tombe sous 4,5 sur le violet clair du thème sombre)
  { label: "encadré final : titre sur accent", fg: white, bg: tok("accent"), min: 4.5 },
  { label: "encadré final : titre sur accent-hover", fg: white, bg: tok("accent-hover"), min: 4.5 },
  { label: "encadré final : texte et mention", fg: white, bg: tok("accent-hover"), min: 4.5 },
];

describe.each(["light", "dark"] as const)("contrastes de l'accueil (%s)", (theme) => {
  it.each(PAIRS.map((p) => [p.label, p] as const))("%s", (_label, p) => {
    const ratio = contrastRatio(p.fg(theme), p.bg(theme), p.under ? p.under(theme) : TOKENS[theme].canvas);
    expect(ratio, `${p.label} : ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(p.min);
  });
});
