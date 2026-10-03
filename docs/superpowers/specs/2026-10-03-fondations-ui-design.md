# Fondations UI : identité visuelle, i18n FR/EN, backoffice SaaS, responsive — conception

Date : 2026-10-03 · Branche : `feat/fondations-ui` (tirée de `saas` une fois `feat/comptes-backoffice` fusionnée)

## 1. Intention

Poser dès maintenant les bases d'un SaaS pensé pour une grosse communauté, sur le modèle du projet
`../saas-etsy` (Etscale) :
- une **identité visuelle définie** (tokens de couleur, typo, formes), soignée à égalité en clair et en sombre ;
- un **contraste qui passe Lighthouse/axe** partout (SEO et performance hors sujet pour l'instant) ;
- une **UI/UX de backoffice de SaaS** où ajouter une fonctionnalité est simple et uniforme ;
- l'**i18n dès maintenant** : français et anglais, la page d'accueil passe sur `/fr` et `/en` (plus sur `/`) ;
- un site **entièrement responsive, sans aucun débordement**, et **tout testé**.

Ce que l'utilisateur a choisi :
- ambiance : clair et sombre à égalité (suit le système, bouton pour basculer) ;
- accent : violet électrique ;
- approche technique : Tailwind + shadcn/ui (composants copiés dans le dépôt, fondés sur Radix) + next-intl ;
- sections du backoffice dès maintenant : tableau de bord, compte/paramètres, aide/signaler un bug, et entrées
  « bientôt » montrant la feuille de route ;
- éditeur de montage intégré complètement (nouvelle adresse, textes FR/EN, identité, responsive).

Nom du produit : « Clipy » (marque). Réglage unique : `BRAND.name` dans `web/src/config/brand.ts`, jamais écrit en
dur ailleurs (le pseudo `clipy` est réservé côté API) ; le logo est un mot-logo généré à partir de ce nom (§3.5).
Changer le nom = une ligne.

Critères de réussite :
1. `/` redirige vers `/fr` ou `/en` ; toutes les pages existent dans les deux langues, sans clé manquante.
2. Aucune violation axe (WCAG 2.1 AA, contraste compris) ni aucun débordement horizontal, sur chaque page, dans
   les 2 langues × 2 thèmes × 5 largeurs (360, 390, 768, 1024, 1440 px).
3. Lighthouse (accessibilité) : contraste sans faute et score ≥ 95 sur l'accueil, la connexion, le tableau de bord
   et l'éditeur, en clair et en sombre.
4. Ajouter une section au backoffice = une page + une entrée de navigation + des clés FR/EN (guide
   `docs/backoffice.md`).
5. Les parcours existants (inscription, connexion, backoffice, éditeur, rendu) fonctionnent sous les nouvelles
   adresses ; les anciennes adresses redirigent.

Hors périmètre : nom définitif et logo dessiné, SEO, performance, paiement et crédits réels, import de vidéo,
e-mails, traduction des textes générés par l'IA (titres/descriptions/hashtags des clips, qui restent dans la
langue de la vidéo), codes d'erreur traduisibles pour la validation détaillée du montage (§4.5).

## 2. Architecture technique

- **Next.js 16 (App Router)** dans `web/`, comme aujourd'hui.
- **Tailwind CSS 4** (configuration CSS-first : `@theme` dans `web/src/app/globals.css`) ; les couleurs sont des
  variables CSS (§3.1) exposées en classes utilitaires (`bg-canvas`, `bg-surface`, `text-ink`, `text-ink-muted`,
  `border-border`, `bg-accent`, …).
- **shadcn/ui** : composants copiés dans `web/src/components/ui/` (style `cva` + `cn` = `clsx` + `tailwind-merge`,
  comme Etscale), fondés sur les primitives **Radix** pour les éléments interactifs complexes.
- **Icônes** : `lucide-react`. **Notifications** : `sonner`. **Formulaires** : `react-hook-form` + `zod`.
- **i18n** : `next-intl` (§4).
- **Polices** servies depuis le dépôt (`next/font/local` avec des woff2 sous `web/src/fonts/`) : aucune requête
  vers un service externe.
- L'API FastAPI reste la source de vérité ; le relais `/backend/*` est inchangé.
- Les feuilles de style actuelles (`editor.css`, `backoffice.css`, `landing.css`, `auth.css`) disparaissent au
  profit des tokens et des utilitaires ; seul ce qui ne s'exprime pas en utilitaires (ex. canvas de l'aperçu,
  timeline) reste en CSS, et n'utilise que des variables de tokens.

## 3. Identité visuelle et système de design

### 3.1 Couleurs (variables CSS, clair / sombre)

| Token | Clair | Sombre | Usage |
|---|---|---|---|
| `--canvas` | `#FAFAFC` | `#0B0B10` | fond de page |
| `--surface` | `#FFFFFF` | `#13131A` | cartes, panneaux |
| `--surface-raised` | `#F3F2F8` | `#1B1B24` | survols, zones surélevées, champs |
| `--ink` | `#14121F` | `#F4F3FA` | texte principal |
| `--ink-muted` | `#4B4860` | `#B4B1C6` | texte secondaire |
| `--ink-faint` | `#625E78` | `#9592A8` | texte discret (≥ 4,5:1 sur canvas et surface) |
| `--border` | `#E2E0EC` | `rgb(255 255 255 / 0.08)` | bordures décoratives |
| `--border-strong` | `#8D89A5` | `#6E6A85` | bordures porteuses de sens (champs, contrôles ; ≥ 3:1) |
| `--accent` | `#7C3AED` | `#7C3AED` | fond des boutons/éléments actifs (texte blanc : 5,7:1) |
| `--accent-hover` | `#6D28D9` | `#8754F4` | survol des boutons d'accent (texte blanc ≥ 4,5:1) |
| `--accent-ink` | `#6D28D9` | `#A78BFA` | liens et texte en accent (≥ 4,5:1 sur canvas/surface) |
| `--accent-soft` | `#EDE9FE` | `#2A1F47` | fonds légers d'accent (badges, sélection) ; texte `--accent-ink` dessus ≥ 4,5:1 |
| `--focus` | `#7C3AED` | `#A78BFA` | anneau de focus (≥ 3:1) |
| `--scrim` | `rgb(0 0 0 / 0.6)` | `rgb(0 0 0 / 0.6)` | voile des fenêtres modales et pastilles sur image (texte blanc ≥ 4,5:1, composé sur blanc) ; classe `bg-scrim` |
| `--success` / `--success-ink` | `#DCFCE7` / `#166534` | `#0F2E1B` / `#4ADE80` | état « prêt », confirmations |
| `--warning` / `--warning-ink` | `#FEF3C7` / `#92400E` | `#33260A` / `#FBBF24` | « rendu en cours », alertes |
| `--danger` / `--danger-ink` | `#FEE2E2` / `#991B1B` | `#3A1414` / `#F87171` | « échec », erreurs, actions destructrices |
| `--info` / `--info-ink` | `#DBEAFE` / `#1E40AF` | `#0F1F3D` / `#60A5FA` | informations |

Bouton destructeur : fond `--danger-ink` du thème clair (`#991B1B`) avec texte blanc dans les deux thèmes.
Barre latérale de shadcn : variables `--sidebar`, `--sidebar-foreground`, `--sidebar-accent`,
`--sidebar-accent-foreground`, `--sidebar-primary`, `--sidebar-primary-foreground`, `--sidebar-border`,
`--sidebar-ring`, toutes dérivées des tokens ci-dessus (surface, ink, surface-raised, accent, border, focus).
Ces valeurs sont une base : le test de contraste (§7.1) fait foi ; une paire qui échoue est corrigée dans le token,
jamais contournée localement.

### 3.2 Typographie

- Titres : **Space Grotesk** (600/700). Texte : **Inter** (400/500/600). Mot-logo : **Unbounded** (`font-brand`,
  §3.5). woff2 latin dans `web/src/fonts/`.
- Échelle : 12, 14, 16 (base), 18, 20, 24, 30, 36, 48 px ; titres de page 24–30 px dans le backoffice ; accroche de
  l'accueil `clamp(2rem, 6vw, 3.75rem)`.

### 3.3 Formes et effets

- Rayons : `sm` 0,5rem, `md` 0,75rem, `lg` 1rem ; boutons en pilule (`rounded-full`).
- Ombres : `soft` (cartes) et `overlay` (modales, menus), plus marquée en sombre par opacité.
- Focus : anneau 2 px `--focus` avec décalage 2 px, visible sur tous les éléments interactifs (`focus-visible`).
- Mouvement : transitions ≤ 200 ms ; `prefers-reduced-motion` désactive animations et lecture automatique des
  vidéos de démo (affiche la première image et un bouton lecture).

### 3.4 Thème

- Valeur `system` par défaut (suit `prefers-color-scheme`), bouton Clair / Sombre / Système.
- Choix gardé dans le cookie `theme` (`light|dark|system`) ; un script inline dans le `<head>` applique la classe
  `dark` avant le premier rendu (pas de flash). Tailwind : variante `dark` basée sur la classe.

### 3.5 Logo provisoire

Composant `Logo` : mot-logo seul, sans pictogramme — le nom de la marque (`BRAND.name`) en **Unbounded** extra-gras
(`font-brand`, utilisée uniquement pour le mot-logo). Variante compacte (barre latérale repliée, petits écrans) :
l'initiale « C » (`role="img"`, `aria-label` = nom). Icône d'onglet `web/src/app/icon.svg` : « C » Unbounded blanc
sur fond accent arrondi.

### 3.6 Composants

Repris de shadcn/ui et adaptés aux tokens : `Button` (variantes primary, secondary, outline, ghost, destructive,
link ; tailles sm, md, lg, icon), `Input`, `Textarea`, `Label`, `Select`, `Checkbox`, `Switch`, `RadioGroup`, `Card`,
`Badge`, `Tabs`, `Dialog`, `Sheet` (tiroir), `DropdownMenu`, `Tooltip`, `Table`, `Skeleton`, `Breadcrumb`, `Avatar`,
`Separator`, `ScrollArea`, `Sonner` (`Toaster`).

Composants applicatifs : `Logo`, `ThemeToggle`, `PageHeader` (titre, description, actions),
`EmptyState` (icône, titre, texte, action), `StatCard`, `DataTable` (tableau triable ; sous 768 px rendu en cartes),
`ClipCard`, `CopyButton`, `StatusBadge` (états de clip). Pas de sélecteur de langue visible (`LocaleSwitcher`
abandonné) : la langue se choisit dans Paramètres > Profil, sinon elle est détectée automatiquement (§4.1).
Confirmation d'une action destructrice : `Dialog` avec `role="alertdialog"`.

Règle : aucune couleur en dur dans les composants, uniquement les tokens.

## 4. i18n et adresses

### 4.1 Langues et routage

- `next-intl`, locales `fr` (défaut) et `en`, préfixe toujours présent. Segment `web/src/app/[locale]/` ; le
  `<html lang>` vient de la locale.
- Détection et redirections dans `web/src/proxy.ts` (nom du middleware dans Next 16) avec le middleware de
  next-intl ; le relais `/backend/*` et les fichiers statiques sont exclus.
- `/` → `/fr` ou `/en` : cookie `NEXT_LOCALE` s'il existe, sinon `Accept-Language`, sinon `fr`.
- Cookie `NEXT_LOCALE` conservé un an (`localeCookie.maxAge` dans `i18n/routing.ts`, comme celui posé à la
  connexion), jamais un cookie de session. Pas de sélecteur de langue visible : la langue change dans
  Paramètres > Profil.

### 4.2 Adresses

| Page | FR | EN |
|---|---|---|
| Accueil | `/fr` | `/en` |
| Connexion | `/fr/connexion` | `/en/login` |
| Inscription | `/fr/inscription` | `/en/signup` |
| Tableau de bord | `/fr/app` | `/en/app` |
| Mes clips | `/fr/app/clips` | `/en/app/clips` |
| Détail d'un clip | `/fr/app/clips/<id>` | `/en/app/clips/<id>` |
| Éditeur | `/fr/app/clips/<id>/edit` | `/en/app/clips/<id>/edit` |
| Paramètres | `/fr/app/settings` | `/en/app/settings` |
| Aide | `/fr/app/help` | `/en/app/help` |

Les adresses publiques traduites passent par la configuration `pathnames` de next-intl ; les liens internes
utilisent les `Link`/`redirect` de next-intl (jamais une adresse écrite en dur).

### 4.3 Anciennes adresses

`/connexion`, `/inscription`, `/app`, `/app/clips/<id>` et `/clips/<id>/edit` redirigent (307) vers leur équivalent
dans la langue détectée ; le paramètre `suite` est conservé. Le retour après connexion (`suite`) reste limité à un
chemin interne (règles de `safeNext`), et un chemin sans préfixe de langue reçoit celui de la langue courante.

### 4.4 Traductions

- `web/messages/fr.json` et `web/messages/en.json`, clés groupées par écran : `common`, `nav`, `landing`, `auth`,
  `dashboard`, `clips`, `clip`, `editor`, `settings`, `help`, `errors`, `status`.
- Toute nouvelle clé existe dans les deux fichiers (test §7.2). Dates, durées et nombres formatés par next-intl selon
  la langue.
- Les COEP/COOP nécessaires à l'éditeur (JASSUB) s'appliquent à `/:locale/app/clips/:id/edit` et `/_next/*`.

### 4.5 Erreurs de l'API

Le site affiche ses propres messages traduits selon le statut (401, 403, 404, 409, 413, 415, 422, 429, 5xx) et le
contexte. Limite assumée : la liste détaillée des erreurs de validation du montage (422 de l'éditeur), rédigée en
français par l'API, est affichée telle quelle ; la rendre traduisible (codes stables) est une dette notée.

### 4.6 Langue du compte

Colonne `app_user.locale` (`fr|en`, défaut `fr`), mise à jour par `PATCH /me` ; à la connexion, si aucun cookie
`NEXT_LOCALE` n'existe, la langue du compte est appliquée. Servira aux e-mails.

## 5. Backoffice

### 5.1 Cadre (`AppShell`)

- ≥ 768 px : barre latérale (bloc shadcn sidebar-07 : logo, sections, bas : menu utilisateur — avatar à initiales,
  @pseudo → Paramètres, Se déconnecter), repliable en icônes (Ctrl/Cmd+B, choix gardé en cookie) ; en-tête : bouton
  de repli, fil d'Ariane, bouton de thème. Pas de sélecteur de langue ni d'encart crédits dans la barre : les
  crédits « bêta : illimité » sont une `StatCard` du tableau de bord.
- < 768 px : barre latérale dans un tiroir (`Sheet`) ouvert par le bouton de l'en-tête ; en-tête compact.
- Le contenu ne déborde jamais ; largeur de contenu max 1280 px.

### 5.2 Navigation déclarée

`web/src/lib/navigation.ts` exporte la liste des entrées : `{ key, href, icon, group, soon? }`. Barre latérale,
tiroir mobile et fil d'Ariane sont générés depuis cette liste. Une entrée `soon` est grisée, porte un badge
« Bientôt » et, au clic ou au focus, une info-bulle « Arrive bientôt » ; elle n'est pas un lien.

Entrées : Principal — Tableau de bord, Mes clips, Nouvelle vidéo (soon), Campagnes (soon), Rediffs Twitch (soon) ;
Compte — Abonnement & crédits (soon), Paramètres, Aide.

### 5.3 Pages

- **Tableau de bord** : message d'accueil (« Bonjour {nom affiché} », sinon « Bonjour @pseudo »), 3 `StatCard` (nombre de clips, clips prêts,
  crédits « bêta : illimité »), les 6 derniers clips (`ClipCard`), raccourcis (Mes clips, Aide). Compte vide :
  `EmptyState` expliquant que l'import arrive bientôt.
- **Mes clips** : la grille par vidéo source existante, avec un filtre par état (tous, à revoir, prêts, en cours,
  échec) reflété dans l'adresse (`?etat=`).
- **Détail d'un clip** : contenu actuel (lecteur 9:16, téléchargement, éditeur, textes par plateforme avec Copier,
  contrôle qualité, accroche) refait avec les composants ; une seule colonne < 1024 px.
- **Paramètres** (onglets reflétés dans l'adresse `?onglet=`) : Profil (e-mail affiché, pseudo modifiable avec
  vérification de disponibilité, nom affiché facultatif, langue préférée) ;
  Sécurité (changer le mot de passe : ancien, nouveau, confirmation ; les autres sessions sont fermées) ;
  Apparence (Clair / Sombre / Système).
- **Aide** : FAQ courte (accordéon) et formulaire « Signaler un bug / Suggérer une idée » (type, message
  10–2000 caractères, page concernée = page du backoffice visitée juste avant, mémorisée côté client car
  `document.referrer` ne suit pas la navigation client) ; confirmation par notification.

### 5.4 Ajouter une fonctionnalité

`docs/backoffice.md` décrit la marche : page sous `web/src/app/[locale]/app/<section>/`, entrée dans
`navigation.ts`, clés dans `fr.json` et `en.json`, briques (`PageHeader`, `EmptyState`, `DataTable`…), notifications
Sonner, route API protégée par `current_user`/`owned_clip`, tests (unitaires, matrice responsive §7.5 en ajoutant
la page à la liste).

### 5.5 API ajoutée

| Route | Accès | Rôle |
|---|---|---|
| `POST /auth/password` `{current_password, new_password}` | session | 204 ; 400 si l'ancien est faux (pas 401 : réservé à la session absente) ; 429 après 10 échecs en 15 min ; 422 si le nouveau est invalide (8–128) ; ferme les autres sessions du compte |
| `GET /auth/username-available?username=` | public | `{available, reason}` ; `reason` : `invalid`, `reserved` ou `taken` |
| `POST /auth/signup` `{email, password, username}` | public | inscription avec pseudo (3–24 caractères `a-z0-9_`, minuscules) ; 409 `email_taken` / `username_taken` |
| `GET /me` | session | `{id, email, locale, username, display_name}` (remplace l'usage de `/auth/me`, qui reste) |
| `PATCH /me` `{locale?, username?, display_name?}` | session | met à jour la langue (`fr|en`), le pseudo (409 `username_taken`) et le nom affiché (≤ 50, `null` l'efface) |
| `POST /feedback` `{kind: "bug"|"idea", message, page}` | session | 201 ; enregistré en table `feedback` (`id, user_id, kind, message, page, created_at`) |
| `GET /admin/feedback` | admin | liste (récents d'abord) pour la commande `clip feedback` |

Migration : `app_user.locale` (défaut `fr`), `app_user.username` (unique) et `app_user.display_name`, table
`feedback` (FK `app_user`, suppression en cascade).

## 6. Responsive

- Largeurs de référence : **360, 390, 768, 1024, 1440 px**. Chaque page y est entièrement utilisable.
- **Aucun débordement horizontal de page** : interdiction de masquer un débordement par `overflow-x: hidden` sur
  `html`, `body` ou un conteneur de page ; seuls des conteneurs explicitement défilants (carrousel de démo,
  timeline de l'éditeur, tableaux larges dans une `ScrollArea`) défilent à l'intérieur. Textes longs (titres de
  vidéos, e-mails) coupés ou repliés (`break-words`, `truncate` avec info-bulle).
- Accueil : une colonne sur mobile, grilles sur ordinateur ; carrousel de démo accessible au défilement.
- Backoffice : tiroir de navigation < 1024 px ; grilles fluides ; `DataTable` en cartes < 768 px.
- **Éditeur** :
  - ≥ 1024 px : agencement actuel (aperçu, panneaux, timeline) aux couleurs de l'identité ;
  - 768–1023 px : aperçu et panneaux côte à côte, inspecteur plus étroit ;
  - < 768 px : aperçu en haut, panneaux Inspecteur / Style / Ajouter en onglets, timeline en bas défilant
    horizontalement dans son propre cadre ; toutes les actions restent accessibles (cibles tactiles ≥ 40 px).

## 7. Tests

1. **Contraste calculé** (Vitest) : pour chaque paire texte/fond déclarée (tokens §3.1, dans les deux thèmes), ratio
   ≥ 4,5:1 (texte) ou ≥ 3:1 (bordures porteuses de sens, icônes, focus). Les paires sont listées dans un fichier
   unique utilisé par le test.
2. **Traductions** (Vitest) : mêmes clés dans `fr.json` et `en.json`, aucune valeur vide.
3. **Composants** (Vitest + Testing Library) : navigation déclarée (entrées soon non cliquables, info-bulle),
   langue dans Paramètres > Profil, `ThemeToggle` (cookie, classe), formulaires (mot de passe, retour),
   `EmptyState`, `DataTable` (tri), `safeNext` avec préfixe de langue.
4. **API** (pytest) : `POST /auth/password` (succès, ancien faux → 400, nouveau invalide → 422, autres sessions
   fermées, session courante conservée), `GET/PATCH /me`, `POST /feedback` (validation, 401 sans session),
   `GET /admin/feedback` (admin seulement), migration.
5. **Matrice de bout en bout** (Playwright Python, service `e2e`) : pages accueil, connexion, inscription, tableau de
   bord, mes clips, détail, éditeur, paramètres (3 onglets), aide ; × `fr|en` × `light|dark` × 360/390/768/1024/1440.
   Pour chaque combinaison :
   - aucun débordement : `document.documentElement.scrollWidth <= innerWidth`, et aucun élément visible (hors
     conteneurs défilants déclarés par `data-scroll-x`) dont le bord droit dépasse la fenêtre ;
   - **axe** (`axe-playwright-python`, règles WCAG 2.1 AA) : zéro violation ;
   - capture d'écran enregistrée (`web/e2e/artifacts/`, ignoré par git).
6. **Lighthouse** (CLI dans un conteneur avec Chromium) : catégorie accessibilité seule, sur accueil, connexion,
   tableau de bord et éditeur, clair et sombre ; audit `color-contrast` réussi et score ≥ 0,95. Commande unique
   documentée dans le README.
7. **Parcours** : les tests e2e existants (comptes, éditeur + rendu) sont repris sous les nouvelles adresses, plus :
   redirection `/` selon `Accept-Language`, anciennes adresses → nouvelles, changement de langue et de thème
   conservés après rechargement, changement de mot de passe, envoi d'un retour.

## 8. Mise en route et documentation

- README : nouvelles adresses (`http://localhost:3010/fr`), commandes de tests (Vitest, matrice e2e, Lighthouse).
- `docs/backoffice.md` (§5.4) et une page `docs/design.md` : tokens, paires de contraste, composants, règles
  (pas de couleur en dur, pas d'`overflow-x: hidden` de page, clés FR/EN obligatoires).

## Annexe — profil twitch et mise en page camsplit

Livré sur la même branche, hors interface : profil `config/profiles/twitch.yaml` (modèle `gaming`, sans
sous-titres mot à mot, titre blanc sur bandeau noir) et mise en page `layout: camsplit` du modèle (webcam en haut,
jeu en bas, sur tout le clip). La webcam est détectée à l'analyse (YuNet + bords persistants, colonne
`video.cam_box`) et se corrige par `clip cam` / la route admin correspondante.
