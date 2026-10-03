# Guide du backoffice

Le backoffice (`/fr/app`, `/en/app`) est le site connecté de Clipy. Ce guide décrit sa structure et la marche à suivre
pour ajouter une page. Le système de design (tokens, contraste, règles) est dans `docs/design.md`.

## Structure

```
web/src/app/[locale]/app/
  layout.tsx            garde d'accès au chargement + cadre (AppShell) ; adresse demandée : en-tête x-pathname (proxy.ts)
  page.tsx              tableau de bord
  clips/                liste, page d'un clip, éditeur (clips/[id]/edit)
  settings/  help/      paramètres (profil, sécurité, apparence), aide
web/src/components/app/ blocs du backoffice : AppShell, AppSidebar, AppTopbar, NavUser, PageHeader, EmptyState,
                        DataTable, StatCard, StatusBadge, ClipCard, CopyButton, EditorLink…
web/src/components/ui/  composants shadcn/ui (adaptés aux tokens : jamais de couleur en dur)
web/src/lib/navigation.ts   NAV_ITEMS (source unique de la navigation)
web/src/i18n/routing.ts     adresses localisées (pathnames) ; web/src/i18n/navigation.ts : Link, redirect, useRouter…
```

- **Garde d'accès** : `[locale]/app/layout.tsx` appelle `requireUser(path, locale)` au chargement ; sans session,
  redirection vers la connexion puis retour à la page demandée (`x-pathname` filtré par `guardPath`). En navigation
  client, Next ne réexécute pas cette mise en page : **chaque page lit donc l'API par `apiGet` (redirection sur 401) ou
  appelle `sessionUser()`** (utilisateur connecté, mémorisé pour le rendu en cours) ; un test le vérifie. Les pages
  n'appellent pas `requireUser` ; `getUser()` (sans redirection) est réservé aux pages publiques.
- **Cadre** : `AppShell` = `SidebarProvider` → `AppSidebar` + `SidebarInset` (en-tête `AppTopbar` : repli, fil
  d'Ariane, thème ; puis `<main>`). `AppSidebar` est généré depuis `NAV_ITEMS` (groupes `main` / `account`, entrées
  `soon` affichées grisées avec « Bientôt »), `NavUser` en pied (compte, déconnexion). Repli : Ctrl/Cmd+B, cookie
  `sidebar_state` ; tiroir sous 768 px.
- **Éditeur** : toujours atteint par `EditorLink` (balise `<a>` simple, chargement complet pour recevoir les en-têtes
  COEP/COOP), jamais par `Link`.
- **Marque** : `BRAND.name` de `web/src/config/brand.ts`, jamais le nom écrit en dur.

## Ajouter une page, pas à pas

Exemple : une page « Rapports » (`/app/reports`).

1. **Adresse** : ajouter `"/app/reports": "/app/reports"` aux `pathnames` de `web/src/i18n/routing.ts`.
2. **Navigation** : ajouter une entrée à `NAV_ITEMS` (`web/src/lib/navigation.ts`) et son adresse à l'union `href` de
   `NavItem` : `{ key: "reports", href: "/app/reports", icon: BarChart3, group: "main" }`. La barre latérale et le
   fil d'Ariane (`useCrumbs`, `activeItem`) la prennent en compte. `href: null` + `soon: true` : entrée « Bientôt ».
3. **Textes** : la clé `nav.reports` (libellé de l'entrée) et un espace de noms pour la page, **dans `messages/fr.json`
   ET `messages/en.json`** (un test refuse une clé manquant d'un côté). Un nouvel espace de noms s'ajoute aussi à la
   liste `NS` de `src/i18n/messages.test.ts`. Aucun texte en dur dans un composant ; le nom du produit passe par
   `{product}` (`BRAND.name`).
4. **Page** : `web/src/app/[locale]/app/reports/page.tsx` (exemple ci-dessous), avec `generateMetadata` pour le titre.
5. **Briques** : `PageHeader` (titre, description, actions), `EmptyState` (aucune donnée), `DataTable` (tableau triable ;
   cartes sous 768 px via `renderCard`), `StatCard`, `StatusBadge`, `Dialog` (`components/ui/dialog`, `role="alertdialog"`) pour confirmer une action destructrice,
   `Skeleton` pendant les chargements. Couleurs : uniquement les tokens (`bg-surface`, `text-ink-muted`…).
   Un conteneur qui défile en horizontal porte `data-scroll-x` et `overflow-x-auto` ; jamais `overflow-x-hidden`.
6. **Liens** : `Link`, `redirect`, `useRouter`, `usePathname` de `@/i18n/navigation` (jamais `next/link`) ; l'API
   s'appelle par `/backend/...` (`BACKEND` de `lib/api.ts`, `apiFetch` renvoie à la connexion sur 401).
7. **Notifications** : `toast.success(...)` / `toast.error(...)` de `sonner` (le `Toaster` est déjà dans le cadre), avec
   des textes traduits. Une erreur de formulaire s'affiche aussi sous le champ concerné (`aria-invalid`).
8. **Route API protégée** (`clipfactory/api/`) : `current_user(request, s)` pour une route du compte connecté ;
   `owned_clip(request, s, clip_id)` / `owned_video(...)` pour une ressource qui lui appartient (404 si elle est à un
   autre, 401 sans session, 403 si l'origine n'est pas dans `CF_ALLOWED_ORIGINS` sur une requête qui écrit). Après un
   changement Python : `docker compose restart api worker-io`. Test dans `tests/api/`.
9. **Tests** : un test Vitest de la page ou du composant (`*.test.tsx` à côté), `npm test` (le test de règles
   `src/rules.test.ts` vérifie couleurs, overflow, imports de `next/link`, garde d'accès) et `npx tsc --noEmit`.
10. **Matrice e2e** : ajouter la page à la liste de `web/e2e/pages.py` (nom, chemins fr/en, besoin `public`/`session`/
    `clip`, sélecteur attendu si le contenu arrive côté client) pour qu'elle soit vérifiée en fr/en, clair/sombre, aux
    cinq largeurs (360, 390, 768, 1024, 1440 px), sans débordement horizontal, avec axe.

### Page minimale complète

```tsx
// web/src/app/[locale]/app/reports/page.tsx
import type { Metadata } from "next";
import { BarChart3 } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import EmptyState from "@/components/app/EmptyState";
import PageHeader from "@/components/app/PageHeader";
import type { Locale } from "@/i18n/routing";
import { sessionUser } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "reports" });
  return { title: t("title") };
}

// session vérifiée à chaque navigation : apiGet(...) pour lire des données, sinon sessionUser()
export default async function Reports({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [t] = await Promise.all([getTranslations("reports"), sessionUser()]);
  return (
    <div className="flex flex-col gap-8">
      <PageHeader title={t("title")} description={t("subtitle")} />
      <EmptyState icon={BarChart3} title={t("emptyTitle")} description={t("emptyText")} />
    </div>
  );
}
```

```jsonc
// messages/fr.json                                  // messages/en.json
"nav": { "reports": "Rapports" },                    "nav": { "reports": "Reports" },
"reports": {                                         "reports": {
  "title": "Rapports",                                 "title": "Reports",
  "subtitle": "Les résultats de tes clips.",           "subtitle": "How your clips perform.",
  "emptyTitle": "Aucun rapport",                       "emptyTitle": "No reports yet",
  "emptyText": "Ils apparaîtront ici."                 "emptyText": "They will show up here."
}                                                    }
```
