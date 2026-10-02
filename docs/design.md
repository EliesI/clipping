# Système de design

Source de vérité : `web/src/app/globals.css` (variables CSS + `@theme inline` Tailwind 4), miroir TypeScript dans
`web/src/styles/tokens.ts`. Spec : `docs/superpowers/specs/2026-10-03-fondations-ui-design.md` §3.1.

## Tokens de couleur

| Token | Clair | Sombre |
|---|---|---|
| canvas | #FAFAFC | #0B0B10 |
| surface | #FFFFFF | #13131A |
| surface-raised | #F3F2F8 | #1B1B24 |
| ink | #14121F | #F4F3FA |
| ink-muted | #4B4860 | #B4B1C6 |
| ink-faint | #625E78 | #9592A8 |
| border | #E2E0EC | rgb(255 255 255 / 0.08) |
| border-strong | #8D89A5 | #6E6A85 |
| accent | #7C3AED | #7C3AED |
| accent-hover | #6D28D9 | #8754F4 |
| accent-ink | #6D28D9 | #A78BFA |
| accent-soft | #EDE9FE | #2A1F47 |
| focus | #7C3AED | #A78BFA |
| danger-solid | #991B1B | #991B1B |
| scrim | rgb(0 0 0 / 0.6) | rgb(0 0 0 / 0.6) |
| success / success-ink | #DCFCE7 / #166534 | #0F2E1B / #4ADE80 |
| warning / warning-ink | #FEF3C7 / #92400E | #33260A / #FBBF24 |
| danger / danger-ink | #FEE2E2 / #991B1B | #3A1414 / #F87171 |
| info / info-ink | #DBEAFE / #1E40AF | #0F1F3D / #60A5FA |

Classes : `bg-canvas`, `text-ink`, `border-border`, `bg-accent hover:bg-accent-hover`, `ring-focus`, etc.

## Paires de contraste

Testées dans `web/src/styles/contrast.test.ts` (clair et sombre) à partir de `CONTRAST_PAIRS` :

- 4,5:1 : ink, ink-muted, ink-faint sur canvas, surface, surface-raised ; accent-ink sur canvas, surface,
  accent-soft ; blanc sur accent, accent-hover, danger-solid ; canvas sur ink (infobulle) ; blanc sur scrim composé sur blanc (pastille de durée) ; `*-ink` sur son fond (success, warning, danger, info).
- 3:1 : border-strong et focus sur canvas et surface.

Le test fait foi : si une paire échoue, on corrige le token (tokens.ts, globals.css, spec) dans le même commit.

## Polices, rayons, ombres

- `font-heading` : Space Grotesk ; `font-body` : Inter (fichiers woff2 locaux dans `web/src/fonts/`, chargés par
  `web/src/lib/fonts.ts`).
- Rayons : `rounded-sm` 0,5 rem, `rounded-md` 0,75 rem, `rounded-lg` 1 rem.
- Ombres : `shadow-soft`, `shadow-overlay`.

## Thème

Classe `dark` sur `<html>`, choix `light | dark | system` dans le cookie `theme` (`web/src/lib/theme.ts`) ;
`THEME_SCRIPT` l'applique avant le rendu pour éviter le flash.

## Règles

- Aucune couleur en dur dans un composant : uniquement les tokens.
- Pas de `overflow-x: hidden` sur `html`, `body` ou un conteneur de page ; un conteneur qui défile volontairement en
  horizontal porte `data-scroll-x` et `overflow-x: auto`.
- Chaque clé de texte existe dans `messages/fr.json` ET `messages/en.json`.
- Cibles tactiles ≥ 40 px sous 768 px ; largeurs de référence 360, 390, 768, 1024, 1440 px.
