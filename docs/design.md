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

| sidebar, sidebar-foreground | = surface, = ink | = surface, = ink |
| sidebar-accent, sidebar-accent-foreground | = surface-raised, = ink | idem |
| sidebar-primary, sidebar-primary-foreground | = accent, #FFFFFF | idem |
| sidebar-border, sidebar-ring | = border, = focus | idem |

Les variables `--sidebar-*` (composant `sidebar` de shadcn) sont des **alias** de nos tokens (`var(--surface)`…) dans
`globals.css` ; `tokens.ts` les dérive des mêmes valeurs et `tokens-css.test.ts` résout les alias pour vérifier la parité.

Classes : `bg-canvas`, `text-ink`, `border-border`, `bg-accent hover:bg-accent-hover`, `ring-focus`, etc.

## Paires de contraste

Testées dans `web/src/styles/contrast.test.ts` (clair et sombre) à partir de `CONTRAST_PAIRS` :

- 4,5:1 : ink, ink-muted, ink-faint sur canvas, surface, surface-raised ; accent-ink sur canvas, surface,
  accent-soft ; blanc sur accent, accent-hover, danger-solid ; canvas sur ink (infobulle) ; blanc sur scrim composé sur blanc (pastille de durée) ; `*-ink` sur son fond (success, warning, danger, info).
- 3:1 : border-strong et focus sur canvas et surface.
- Barre latérale : sidebar-foreground, ink-muted et ink-faint sur sidebar ; sidebar-accent-foreground et ink-muted sur
  sidebar-accent (entrée active, badge « Bientôt ») ; sidebar-primary-foreground sur sidebar-primary ; sidebar-ring
  sur sidebar (3:1).

Le test fait foi : si une paire échoue, on corrige le token (tokens.ts, globals.css, spec) dans le même commit.

## Marque

- Nom du produit : **un seul endroit**, `web/src/config/brand.ts` (`BRAND.name`, « Clipy »). Titres des pages
  (`[locale]/layout.tsx`), logo, accueil, pages d'auth, 404 ; les messages le reçoivent par la variable ICU `{product}`.
  `GET /landing` ne renvoie plus de nom de produit.
- Logo (`components/app/Logo.tsx`) : le mot « Clipy » seul, sans pictogramme, en **Unbounded** extra-gras
  (`font-brand`) ; taille réglable par `className` ; `compact` : l'initiale « C » (`role="img"`, `aria-label` = nom).
- Icône d'onglet : `web/src/app/icon.svg`, « C » Unbounded blanc (contour vectorisé) sur fond accent arrondi.

## Connexion et inscription

Blocs officiels shadcn `login-04` / `signup-04` (`AuthScreen` + `AuthForm`, composant `ui/field.tsx` aux tokens) :
carte en deux colonnes dès 768 px (formulaire ; `AuthVisual`, dégradé accent, mot-logo et vignette 9:16 en CSS,
décoratif), une seule colonne en dessous (mot-logo en tête du formulaire), mentions en petit sous la carte. Pas de
sélecteur de langue. Le formulaire est en `method="post"` sans `action` et son bouton reste désactivé jusqu'à
l'hydratation : jamais d'identifiants dans l'adresse. Pseudo : `UsernameField` (préfixe @, minuscules, disponibilité
vérifiée 400 ms après la frappe), règles dans `lib/username.ts` (miroir de `clipfactory/usernames.py`).

## Cadre du backoffice

Composant officiel shadcn/ui `sidebar` (`components/ui/sidebar.tsx`, adapté : tokens, textes traduits fournis par
l'appelant, cibles de 40 px sous 768 px) et structure du bloc `sidebar-07` : `SidebarProvider` → `AppSidebar`
(`Sidebar collapsible="icon"`, marque, groupes générés depuis `NAV_ITEMS`, `NavUser` en pied, `SidebarRail`) →
`SidebarInset` (en-tête `AppTopbar` de 4 rem : repli, fil d'Ariane, thème ; puis `<main>`). Repli : Ctrl/Cmd+B,
cookie `sidebar_state` lu côté serveur (`defaultOpen`) ; sous 768 px, tiroir (`Sheet`). La langue se change dans
Paramètres > Profil (pas de sélecteur dans le backoffice). Tableau de bord dans l'esprit de `dashboard-01` (cartes de
chiffres `StatCard`, « Derniers clips » en tableau, cartes compactes sous 768 px).

## Polices, rayons, ombres

- `font-brand` : Unbounded (mot-logo uniquement).
- `font-heading` : Space Grotesk ; `font-body` : Inter (fichiers woff2 locaux dans `web/src/fonts/`, chargés par
  `web/src/lib/fonts.ts`).
- Rayons : `rounded-sm` 0,5 rem, `rounded-md` 0,75 rem, `rounded-lg` 1 rem.
- Ombres : `shadow-soft`, `shadow-overlay`.

## Thème

Classe `dark` sur `<html>`, choix `light | dark | system` dans le cookie `theme` (`web/src/lib/theme.ts`) ;
`THEME_SCRIPT` l'applique avant le rendu pour éviter le flash. `[locale]/layout.tsx` pose aussi `dark` côté serveur
quand le cookie vaut `dark`, et `ThemeSync` la repose après chaque navigation (thème « système ») : changer de langue
remonte cette mise en page et React remplace les attributs de `<html>`.

## Règles

- Aucune couleur en dur dans un composant : uniquement les tokens. Exceptions (fichiers listés dans
  `src/rules.test.ts`) : miroir et définition des tokens, couleurs par défaut des éléments du montage (`lib/panels.ts`,
  rendues dans la vidéo), fond noir du canevas d'aperçu (`lib/draw.ts`), blanc de référence du calcul de contraste.
- Pas de `bg-white`, `bg-black` ni fond noir/blanc en dur. `text-white` seulement sur `bg-accent`, `bg-danger-solid` ou
  `bg-scrim` (paires testées). Exceptions : fond noir de l'aperçu vidéo (`editor.css`) et visuel décoratif d'`AuthVisual`
  (voiles blancs translucides et texte blanc sur son dégradé accent, sans information).
- Pas d'import de `next/link` hors `i18n/navigation.ts`. Les pages du backoffice n'importent pas `requireUser` (la garde
  est dans `[locale]/app/layout.tsx`) et lisent l'API par `apiGet` ou `sessionUser` (redirection sur session expirée). Toutes ces règles sont vérifiées par `web/src/rules.test.ts`.
- Pas de `overflow-x: hidden` sur `html`, `body` ou un conteneur de page ; un conteneur qui défile volontairement en
  horizontal porte `data-scroll-x` et `overflow-x: auto`.
- Chaque clé de texte existe dans `messages/fr.json` ET `messages/en.json`.
- Cibles tactiles ≥ 40 px sous 768 px ; largeurs de référence 360, 390, 768, 1024, 1440 px.
