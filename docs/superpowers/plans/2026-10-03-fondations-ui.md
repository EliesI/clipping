# Fondations UI — plan d'implémentation

> **Pour les agents :** sous-compétence requise : superpowers:subagent-driven-development (recommandé) ou
> superpowers:executing-plans. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** donner au site une identité visuelle (clair/sombre, accent violet), l'i18n FR/EN (`/fr`, `/en`), un
backoffice de SaaS extensible (cadre, navigation déclarée, tableau de bord, paramètres, aide), un éditeur intégré,
le tout responsive sans débordement et vérifié (axe, Lighthouse, matrice Playwright).

**Architecture :** Tailwind CSS 4 (tokens en variables CSS) + composants shadcn/ui (Radix) copiés dans
`web/src/components/ui/` ; next-intl avec un segment `[locale]` et `web/src/proxy.ts` (langue, anciennes adresses,
en-tête `x-pathname`) ; l'API FastAPI gagne mot de passe, langue du compte et retours d'utilisateurs.

**Technologies :** Next.js 16.3 (App Router), React 19, TypeScript, Tailwind 4, shadcn/ui + Radix, next-intl,
lucide-react, sonner, react-hook-form + zod, Vitest + Testing Library ; FastAPI/SQLAlchemy/Alembic ; Playwright
Python + axe-playwright-python ; Lighthouse ; Docker Compose.

**Spec :** `docs/superpowers/specs/2026-10-03-fondations-ui-design.md`

## Contraintes globales

- Tout dans Docker : Python `docker compose run --rm test pytest …` ; web `docker compose run --rm web npm test`,
  `docker compose run --rm web npx tsc --noEmit` ; e2e `docker compose --profile tools run --rm e2e`.
- Dépendances npm : ajoutées dans `web/package.json` via `docker compose run --rm web npm install <paquets>`, puis
  `docker compose build web && docker compose up -d -V web` (node_modules est un volume anonyme). Après un
  changement Python : `docker compose restart api worker-io` (pas de rechargement à chaud).
- Commits en français, conventional commits, AUCUNE mention de Claude ; jamais de `git push`. Ne jamais lire ni
  afficher `.env`.
- Textes visibles : toujours via next-intl (`useTranslations`/`getTranslations`) ; **chaque clé existe dans
  `web/messages/fr.json` ET `web/messages/en.json`**. Aucun texte d'interface écrit en dur dans un composant.
- Couleurs : uniquement les tokens (`bg-canvas`, `bg-surface`, `bg-surface-raised`, `text-ink`, `text-ink-muted`,
  `text-ink-faint`, `border-border`, `border-border-strong`, `bg-accent`, `hover:bg-accent-hover`, `text-accent-ink`,
  `bg-accent-soft`, `ring-focus`, `bg-success`/`text-success-ink`, `bg-warning`/`text-warning-ink`,
  `bg-danger`/`text-danger-ink`, `bg-info`/`text-info-ink`). Aucune couleur hexadécimale dans un composant.
- **Interdit** : `overflow-x: hidden` (ou `overflow-x-hidden`, `overflow-hidden` sur l'axe horizontal) sur `html`,
  `body` ou un conteneur de page. Un conteneur qui défile volontairement en horizontal porte l'attribut
  `data-scroll-x` et `overflow-x: auto`.
- Largeurs de référence : 360, 390, 768, 1024, 1440 px. Cibles tactiles ≥ 40 px sous 768 px.
- Liens internes : `Link`, `redirect`, `useRouter`, `usePathname` de `@/i18n/navigation` (jamais `next/link`
  directement, jamais une adresse écrite sans passer par ces helpers, sauf `/backend/...`).
- Nom du produit : `product_name` de `GET /landing` (défaut « ClipFactory »), jamais écrit en dur.
- Tokens (spec §3.1) :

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
| success / success-ink | #DCFCE7 / #166534 | #0F2E1B / #4ADE80 |
| warning / warning-ink | #FEF3C7 / #92400E | #33260A / #FBBF24 |
| danger / danger-ink | #FEE2E2 / #991B1B | #3A1414 / #F87171 |
| info / info-ink | #DBEAFE / #1E40AF | #0F1F3D / #60A5FA |

- Le test de contraste fait foi : si une paire échoue, on corrige la valeur du token (et la spec dans le même
  commit), jamais un contournement local.

## Points d'attention de la relecture

1. Plusieurs paramètres `?suite=a&suite=b` (Next donne un tableau) : pas d'erreur 500, retour sur l'accueil du
   backoffice (test Vitest de `safeNext`, tâche 4).
2. Session expirée sur une page du backoffice ou de l'éditeur : redirection vers la connexion **dans la bonne
   langue** avec le vrai chemin en `suite` (garde de la mise en page via `x-pathname`, tâche 5 ; test e2e tâche 9).
3. Titres de vidéos ou e-mails très longs sans espaces : aucun débordement à 360 px (données de test longues dans
   la matrice, tâche 9 ; `break-words`/`truncate` dans les composants, tâches 3 et 5).
4. Changement de langue sur une page dynamique (`/fr/app/clips/12` → `/en/app/clips/12`) et sur une page aux
   adresses traduites (`/fr/connexion?suite=…` → `/en/login?suite=…`) : même page, paramètres conservés (test
   Vitest du sélecteur, tâche 4 ; e2e tâche 9).
5. `prefers-reduced-motion` : pas de lecture automatique des vidéos de démo ni d'animations (test Vitest tâche 6).

---

### Tâche 1 : API — mot de passe, langue du compte, retours d'utilisateurs

**Fichiers :**
- Modifier : `clipfactory/db/models.py`, `clipfactory/api/auth.py`, `clipfactory/api/admin.py`, `clipfactory/api/app.py`,
  `clipfactory/accounts.py`, `clipfactory/cli.py`
- Créer : `clipfactory/migrations/versions/e5b9c3a2d468_locale_feedback.py`, `clipfactory/api/account.py`,
  `tests/api/test_account.py`
- Modifier tests : `tests/test_cli.py`

**Interfaces :**
- Consomme : `current_user`, `require_admin`, `SessionDep` (`clipfactory/api/deps.py`) ; `hash_password`,
  `verify_password`, `COOKIE`, `_digest` (`clipfactory/accounts.py`) ; fixtures `make_user`, `login`, `ORIGIN`,
  `admin_token` (`tests/api/conftest.py`).
- Produit : `AppUser.locale: str` (`fr|en`, défaut `fr`) ; modèle `Feedback` ; `close_other_sessions(s, user, keep_token)`
  dans `accounts.py` ; routes `GET /me` → `{id, email, locale}`, `PATCH /me {locale}` → idem, `POST /auth/password`
  → 204, `POST /feedback` → 201 `{id}`, `GET /admin/feedback` → liste `{id, email, kind, message, page, created_at}` ;
  commande `clip feedback [--limit N]`.

- [ ] **Étape 1 : tests (échouent)** — créer `tests/api/test_account.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Feedback, UserSession
from tests.api.conftest import ORIGIN, login, make_user


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def test_me_and_locale(client, sf):
    make_user(sf, "moi@ex.fr")
    assert client.get("/me").status_code == 401
    login(client, "moi@ex.fr")
    assert client.get("/me").json()["locale"] == "fr"
    r = client.patch("/me", json={"locale": "en"})
    assert r.status_code == 200 and r.json()["locale"] == "en"
    assert client.get("/me").json() == {"id": r.json()["id"], "email": "moi@ex.fr", "locale": "en"}
    assert client.patch("/me", json={"locale": "de"}).status_code == 422


def test_change_password_closes_other_sessions(client, sf):
    make_user(sf, "moi@ex.fr")
    other = TestClient(app, headers={"Origin": ORIGIN})
    login(other, "moi@ex.fr")                       # autre appareil
    login(client, "moi@ex.fr")
    bad = client.post("/auth/password", json={"current_password": "mauvais!!", "new_password": "nouveaumdp"})
    assert bad.status_code == 401
    assert client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "court"}).status_code == 422
    ok = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"})
    assert ok.status_code == 204
    assert client.get("/me").status_code == 200       # session courante conservée
    assert other.get("/me").status_code == 401        # l'autre est fermée
    with sf() as s:
        assert s.query(UserSession).count() == 1
    client.cookies.clear()
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "nouveaumdp"}).status_code == 200


def test_password_requires_origin(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    r = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_feedback(client, sf):
    make_user(sf, "moi@ex.fr")
    body = {"kind": "bug", "message": "Le bouton ne marche pas", "page": "/fr/app/clips"}
    assert client.post("/feedback", json=body).status_code == 401
    login(client, "moi@ex.fr")
    assert client.post("/feedback", json={**body, "message": "court"}).status_code == 422
    assert client.post("/feedback", json={**body, "kind": "autre"}).status_code == 422
    assert client.post("/feedback", json={**body, "message": "x" * 2001}).status_code == 422
    r = client.post("/feedback", json=body)
    assert r.status_code == 201
    with sf() as s:
        assert s.query(Feedback).one().page == "/fr/app/clips"
    assert client.get("/admin/feedback").status_code == 403          # une session ne suffit pas
    rows = client.get("/admin/feedback", headers={"X-Admin-Token": admin_token_value()}).json()
    assert rows[0]["email"] == "moi@ex.fr" and rows[0]["kind"] == "bug"


def admin_token_value() -> str:
    return "test-admin"
```

  Ajouter à `tests/test_cli.py` un cas dans le faux serveur (`/admin/feedback` → `[{"id": 1, "email": "a@b.fr",
  "kind": "idea", "message": "Super", "page": "/fr/app", "created_at": "2026-10-03T10:00:00+00:00"}]`) et :

```python
def test_feedback(api):
    result = runner.invoke(cli.app, ["feedback"])
    assert result.exit_code == 0 and "a@b.fr" in result.output and "Super" in result.output
```

- [ ] **Étape 2 :** `docker compose run --rm test pytest -q tests/api/test_account.py tests/test_cli.py` → échecs.

- [ ] **Étape 3 : modèles** — dans `AppUser` : `locale: Mapped[str] = mapped_column(String(2), default="fr",
  server_default="fr")`. Nouveau modèle après `LoginAttempt` :

```python
class Feedback(Base):
    """Retour d'un utilisateur (bug ou idée) envoyé depuis la page d'aide."""
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    page: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()
    user: Mapped[AppUser] = relationship()
```

- [ ] **Étape 4 : migration** `e5b9c3a2d468_locale_feedback.py` (`down_revision = 'd4a8e2f1b357'`) :
  `op.add_column('app_user', sa.Column('locale', sa.String(length=2), server_default='fr', nullable=False))` ;
  `op.create_table('feedback', id, user_id (FK app_user.id ondelete CASCADE), kind String(10), message Text,
  page Text, created_at DateTime(timezone=True) server_default now())` ; downgrade inverse. `tests/db` doit rester
  vert (correspondance migration/modèles).

- [ ] **Étape 5 : sessions** — dans `accounts.py` :

```python
def close_other_sessions(s: Session, user: AppUser, keep_token: str | None) -> None:
    """Ferme toutes les sessions du compte sauf celle du jeton donné (changement de mot de passe)."""
    q = delete(UserSession).where(UserSession.user_id == user.id)
    if keep_token:
        q = q.where(UserSession.token_hash != _digest(keep_token))
    s.execute(q)
```

- [ ] **Étape 6 : routes** — créer `clipfactory/api/account.py` :

```python
"""Compte connecté : profil (langue), changement de mot de passe, retours d'utilisateurs."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from clipfactory.accounts import COOKIE, close_other_sessions, hash_password, verify_password
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import AppUser, Feedback

router = APIRouter()


def _me(u: AppUser) -> dict:
    return {"id": u.id, "email": u.email, "locale": u.locale}


class MePatch(BaseModel):
    locale: Literal["fr", "en"]


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class FeedbackIn(BaseModel):
    kind: Literal["bug", "idea"]
    message: str = Field(min_length=10, max_length=2000)
    page: str = Field(max_length=500)


@router.get("/me")
def get_me(request: Request, s: SessionDep) -> dict:
    return _me(current_user(request, s))


@router.patch("/me")
def patch_me(body: MePatch, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    user.locale = body.locale
    s.commit()
    return _me(user)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordIn, request: Request, s: SessionDep) -> None:
    user = current_user(request, s)
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(401, "Mot de passe actuel incorrect")
    user.password_hash = hash_password(body.new_password)
    close_other_sessions(s, user, request.cookies.get(COOKIE))
    s.commit()


@router.post("/feedback", status_code=201)
def send_feedback(body: FeedbackIn, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    row = Feedback(user_id=user.id, kind=body.kind, message=body.message.strip(), page=body.page)
    s.add(row)
    s.commit()
    return {"id": row.id}
```

  Dans `admin.py` :

```python
@router.get("/feedback")
def list_feedback(s: SessionDep, limit: int = 100) -> list[dict]:
    rows = s.scalars(select(Feedback).order_by(Feedback.created_at.desc(), Feedback.id.desc()).limit(min(limit, 500)))
    return [{"id": f.id, "email": f.user.email, "kind": f.kind, "message": f.message, "page": f.page,
             "created_at": f.created_at.isoformat()} for f in rows]
```

  Inclure `account.router` dans `app.py` comme les autres routeurs. Dans `cli.py` :

```python
@app.command()
def feedback(limit: int = typer.Option(20, help="nombre de retours affichés")) -> None:
    """Derniers retours envoyés depuis la page d'aide du site."""
    for f in _call("GET", "/admin/feedback", params={"limit": limit}):
        typer.echo(f"{f['created_at'][:16]}  {f['kind']:<4}  {f['email']}  {f['page']}\n    {f['message']}")
```

- [ ] **Étape 7 :** tests ciblés puis suite complète `docker compose run --rm test pytest -q` → vert ;
  `docker compose run --rm api alembic upgrade head` ; `docker compose restart api worker-io`.

- [ ] **Étape 8 : commit** — `feat(api): mot de passe, langue du compte et retours d'utilisateurs`.

---

### Tâche 2 : tokens, Tailwind 4, polices, thème, test de contraste

**Fichiers :**
- Modifier : `web/package.json`, `web/src/app/globals.css` (réécrit), `web/vitest.config.ts`
- Créer : `web/postcss.config.mjs`, `web/src/styles/tokens.ts`, `web/src/styles/contrast.ts`,
  `web/src/styles/contrast.test.ts`, `web/src/fonts/` (woff2), `web/src/lib/fonts.ts`, `web/src/lib/theme.ts`,
  `web/src/lib/theme.test.ts`, `docs/design.md`

**Interfaces :**
- Produit :
  - classes Tailwind des tokens (liste des contraintes globales), polices `font-heading` (Space Grotesk) et
    `font-body` (Inter), rayons `rounded-sm|md|lg` (0,5/0,75/1 rem), ombres `shadow-soft`, `shadow-overlay` ;
  - `web/src/styles/tokens.ts` : `export const TOKENS: Record<"light" | "dark", Record<TokenName, string>>` (valeurs
    du tableau des contraintes ; `border` sombre en `"rgba(255,255,255,0.08)"`) et
    `export const CONTRAST_PAIRS: { fg: TokenName | "white"; bg: TokenName; min: 4.5 | 3; label: string }[]` ;
  - `web/src/styles/contrast.ts` : `contrastRatio(fg: string, bg: string, under?: string): number` (WCAG 2.1 ;
    une couleur rgba est composée sur `under` avant calcul) ;
  - `web/src/lib/theme.ts` : `type ThemeChoice = "light" | "dark" | "system"`, `THEME_COOKIE = "theme"`,
    `THEME_SCRIPT: string` (script inline qui applique la classe `dark` sur `<html>` avant rendu),
    `applyTheme(choice: ThemeChoice): void` (écrit le cookie 1 an, met/enlève la classe `dark`).

- [ ] **Étape 1 : dépendances** — `docker compose run --rm web npm install tailwindcss @tailwindcss/postcss
  @fontsource-variable/inter @fontsource-variable/space-grotesk class-variance-authority clsx tailwind-merge`,
  puis `docker compose build web && docker compose up -d -V web`. `web/postcss.config.mjs` :
  `export default { plugins: { "@tailwindcss/postcss": {} } };`

- [ ] **Étape 2 : polices** — copier les fichiers woff2 latins des paquets fontsource vers `web/src/fonts/`
  (`inter-latin-wght-normal.woff2`, `space-grotesk-latin-wght-normal.woff2`) ; `web/src/lib/fonts.ts` :

```ts
import localFont from "next/font/local";

export const inter = localFont({ src: "../fonts/inter-latin-wght-normal.woff2", variable: "--font-inter", display: "swap" });
export const spaceGrotesk = localFont({ src: "../fonts/space-grotesk-latin-wght-normal.woff2", variable: "--font-space-grotesk", display: "swap" });
```

  (les paquets fontsource restent en devDependencies : ils ne servent qu'à fournir les fichiers ; les déplacer avec
  `npm install -D` si l'étape 1 les a mis en dependencies.)

- [ ] **Étape 3 : test de contraste (échoue)** — `web/src/styles/contrast.test.ts` :

```ts
import { describe, expect, it } from "vitest";
import { contrastRatio } from "./contrast";
import { CONTRAST_PAIRS, TOKENS } from "./tokens";

describe("contrastRatio", () => {
  it("noir sur blanc = 21", () => expect(contrastRatio("#000000", "#FFFFFF")).toBeCloseTo(21, 1));
  it("identique = 1", () => expect(contrastRatio("#7C3AED", "#7C3AED")).toBeCloseTo(1, 5));
  it("compose le rgba sur le fond", () =>
    expect(contrastRatio("rgba(255,255,255,0.08)", "#0B0B10", "#0B0B10")).toBeLessThan(1.5));
});

describe.each(["light", "dark"] as const)("paires de contraste (%s)", (theme) => {
  it.each(CONTRAST_PAIRS.map((p) => [p.label, p] as const))("%s", (_label, p) => {
    const fg = p.fg === "white" ? "#FFFFFF" : TOKENS[theme][p.fg];
    const bg = TOKENS[theme][p.bg];
    expect(contrastRatio(fg, bg, TOKENS[theme].canvas)).toBeGreaterThanOrEqual(p.min);
  });
});
```

  `CONTRAST_PAIRS` doit contenir au minimum : ink, ink-muted, ink-faint sur canvas, surface, surface-raised (4,5) ;
  accent-ink sur canvas, surface, accent-soft (4,5) ; white sur accent et accent-hover (4,5) ; white sur
  `danger-ink` du thème clair — déclarer un token `danger-solid` = `#991B1B` dans les deux thèmes pour le bouton
  destructeur (4,5) ; success-ink sur success, warning-ink sur warning, danger-ink sur danger, info-ink sur info
  (4,5) ; border-strong sur canvas et surface (3) ; focus sur canvas et surface (3).

- [ ] **Étape 4 :** `docker compose run --rm web npm test` → échec (modules absents).

- [ ] **Étape 5 : implémenter** `contrast.ts` (luminance relative WCAG : canaux sRGB `c/255`, `c <= 0.03928 ? c/12.92
  : ((c+0.055)/1.055)^2.4`, `L = 0.2126R + 0.7152G + 0.0722B`, ratio `(L1+0.05)/(L2+0.05)` ; analyse `#RRGGBB` et
  `rgba(r,g,b,a)` ; composition alpha sur `under`) et `tokens.ts`. Si une paire échoue, ajuster la valeur du token
  au plus proche qui passe, dans `tokens.ts`, `globals.css` ET la spec §3.1 (même commit).

- [ ] **Étape 6 : `globals.css`** (réécrit entièrement ; l'ancien contenu disparaît, y compris le
  `overflow-x: hidden` de `html, body`) :

```css
@import "tailwindcss";

@custom-variant dark (&:where(.dark, .dark *));

:root {
  --canvas: #FAFAFC; --surface: #FFFFFF; --surface-raised: #F3F2F8;
  --ink: #14121F; --ink-muted: #4B4860; --ink-faint: #625E78;
  --border: #E2E0EC; --border-strong: #8D89A5;
  --accent: #7C3AED; --accent-hover: #6D28D9; --accent-ink: #6D28D9; --accent-soft: #EDE9FE; --focus: #7C3AED;
  --danger-solid: #991B1B;
  --success: #DCFCE7; --success-ink: #166534; --warning: #FEF3C7; --warning-ink: #92400E;
  --danger: #FEE2E2; --danger-ink: #991B1B; --info: #DBEAFE; --info-ink: #1E40AF;
  color-scheme: light;
}
.dark {
  --canvas: #0B0B10; --surface: #13131A; --surface-raised: #1B1B24;
  --ink: #F4F3FA; --ink-muted: #B4B1C6; --ink-faint: #9592A8;
  --border: rgb(255 255 255 / 0.08); --border-strong: #6E6A85;
  --accent: #7C3AED; --accent-hover: #8754F4; --accent-ink: #A78BFA; --accent-soft: #2A1F47; --focus: #A78BFA;
  --danger-solid: #991B1B;
  --success: #0F2E1B; --success-ink: #4ADE80; --warning: #33260A; --warning-ink: #FBBF24;
  --danger: #3A1414; --danger-ink: #F87171; --info: #0F1F3D; --info-ink: #60A5FA;
  color-scheme: dark;
}

@theme inline {
  --color-canvas: var(--canvas); --color-surface: var(--surface); --color-surface-raised: var(--surface-raised);
  --color-ink: var(--ink); --color-ink-muted: var(--ink-muted); --color-ink-faint: var(--ink-faint);
  --color-border: var(--border); --color-border-strong: var(--border-strong);
  --color-accent: var(--accent); --color-accent-hover: var(--accent-hover); --color-accent-ink: var(--accent-ink);
  --color-accent-soft: var(--accent-soft); --color-focus: var(--focus); --color-danger-solid: var(--danger-solid);
  --color-success: var(--success); --color-success-ink: var(--success-ink);
  --color-warning: var(--warning); --color-warning-ink: var(--warning-ink);
  --color-danger: var(--danger); --color-danger-ink: var(--danger-ink);
  --color-info: var(--info); --color-info-ink: var(--info-ink);
  --font-heading: var(--font-space-grotesk), ui-sans-serif, system-ui, sans-serif;
  --font-body: var(--font-inter), ui-sans-serif, system-ui, sans-serif;
  --radius-sm: 0.5rem; --radius-md: 0.75rem; --radius-lg: 1rem;
  --shadow-soft: 0 1px 2px rgb(20 18 31 / 0.06), 0 8px 24px rgb(20 18 31 / 0.08);
  --shadow-overlay: 0 4px 12px rgb(20 18 31 / 0.12), 0 24px 48px rgb(20 18 31 / 0.18);
}

@layer base {
  * { border-color: var(--border); }
  html { -webkit-text-size-adjust: 100%; }
  body { min-height: 100dvh; background: var(--canvas); color: var(--ink); font-family: var(--font-body); -webkit-font-smoothing: antialiased; }
  h1, h2, h3, h4 { font-family: var(--font-heading); letter-spacing: -0.01em; }
  :focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration: 0.01ms !important; animation-iteration-count: 1 !important; transition-duration: 0.01ms !important; scroll-behavior: auto !important; }
  }
}
```

  Les anciennes feuilles (`landing.css`, `auth.css`, `app/backoffice.css`, `editor.css`) restent pour l'instant
  (supprimées par les tâches qui migrent leurs pages).

- [ ] **Étape 7 : thème** — test `web/src/lib/theme.test.ts` (échoue d'abord) :

```ts
import { afterEach, describe, expect, it } from "vitest";
import { THEME_COOKIE, applyTheme } from "./theme";

afterEach(() => { document.documentElement.className = ""; document.cookie = `${THEME_COOKIE}=; max-age=0; path=/`; });

describe("applyTheme", () => {
  it("dark met la classe et le cookie", () => {
    applyTheme("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.cookie).toContain("theme=dark");
  });
  it("light enlève la classe", () => {
    document.documentElement.classList.add("dark");
    applyTheme("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });
  it("system suit prefers-color-scheme", () => {
    window.matchMedia = ((q: string) => ({ matches: q.includes("dark"), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    applyTheme("system");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(document.cookie).toContain("theme=system");
  });
});
```

  `theme.ts` :

```ts
export type ThemeChoice = "light" | "dark" | "system";
export const THEME_COOKIE = "theme";

function systemDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function applyTheme(choice: ThemeChoice): void {
  document.cookie = `${THEME_COOKIE}=${choice}; path=/; max-age=31536000; samesite=lax`;
  const dark = choice === "dark" || (choice === "system" && systemDark());
  document.documentElement.classList.toggle("dark", dark);
}

/** Exécuté dans le <head> avant le rendu : pas de flash de thème. */
export const THEME_SCRIPT = `(function(){try{var m=document.cookie.match(/(?:^|; )theme=(light|dark|system)/);var c=m?m[1]:"system";var d=c==="dark"||(c==="system"&&window.matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.classList.toggle("dark",d);}catch(e){}})();`;
```

- [ ] **Étape 8 :** `web/vitest.config.ts` : inclure aussi `src/**/*.test.{ts,tsx}` (déjà le cas) ; `npm test` et
  `tsc --noEmit` → verts.

- [ ] **Étape 9 : `docs/design.md`** : tableau des tokens (copie du tableau des contraintes), liste des paires de
  contraste et où elles sont testées, polices, rayons, ombres, règles (aucune couleur en dur, pas d'`overflow-x`
  de page, `data-scroll-x`, clés FR/EN obligatoires, cibles tactiles).

- [ ] **Étape 10 : commit** — `feat(web): tokens de l'identité, Tailwind 4, polices et thème clair/sombre`.

---

### Tâche 3 : composants (shadcn/ui adaptés + briques applicatives)

**Fichiers :**
- Créer : `web/components.json`, `web/src/lib/utils.ts` (`cn`), `web/src/components/ui/*` (button, input, textarea,
  label, select, checkbox, switch, radio-group, card, badge, tabs, dialog, sheet, dropdown-menu, tooltip, table,
  skeleton, breadcrumb, avatar, separator, scroll-area, accordion, sonner),
  `web/src/components/app/{Logo,PageHeader,EmptyState,StatCard,StatusBadge,ConfirmDialog,DataTable,ThemeToggle}.tsx`
  et leurs tests `*.test.tsx`
- Déplacer : `web/src/components/ClipCard.tsx`, `CopyButton.tsx` (+ tests) vers `web/src/components/app/`,
  restylés aux tokens

**Interfaces :**
- Consomme : tokens (tâche 2), `applyTheme`, `ThemeChoice` (tâche 2).
- Produit :
  - `cn(...inputs: ClassValue[]): string` (`@/lib/utils`) ;
  - `Button` : `variant: "primary" | "secondary" | "outline" | "ghost" | "destructive" | "link"`,
    `size: "sm" | "md" | "lg" | "icon"`, `asChild?: boolean` (défaut primary/md, `rounded-full`) ;
  - `Logo({ name: string; compact?: boolean })` ; `PageHeader({ title: string; description?: string; actions?: ReactNode })` ;
    `EmptyState({ icon: LucideIcon; title: string; description: string; action?: ReactNode })` ;
    `StatCard({ label: string; value: string; hint?: string; icon?: LucideIcon })` ;
    `StatusBadge({ status: ClipStatus; label: string })` ;
    `ConfirmDialog({ open; onOpenChange; title; description; confirmLabel; cancelLabel; destructive?; onConfirm })` ;
    `DataTable<T>({ columns: { key: string; header: string; cell: (row: T) => ReactNode; sortValue?: (row: T) => string | number }[]; rows: T[]; rowKey: (row: T) => string | number; caption: string })`
    (tri au clic sur un en-tête triable, `aria-sort` ; sous 768 px : rendu en liste de cartes `dl`) ;
    `ThemeToggle({ labels: { light: string; dark: string; system: string; trigger: string }; initial: ThemeChoice })` ;
    `ClipCard({ clip: CardClip; href: string; labels: { edited: string; status: string } })` ;
    `CopyButton({ text: string; labels: { copy: string; copied: string; failed: string } })`.
  - Les composants applicatifs reçoivent leurs textes par props (traduits par l'appelant) : ils ne dépendent pas de
    next-intl et restent testables seuls.

- [ ] **Étape 1 : dépendances shadcn** — `docker compose run --rm web npx shadcn@latest init` (Tailwind 4, alias
  `@/components`, `@/lib/utils`, style par défaut ; répondre de façon non interactive avec les options `--yes` /
  `--defaults` si disponibles — vérifier `npx shadcn@latest init --help`), puis
  `docker compose run --rm web npx shadcn@latest add button input textarea label select checkbox switch radio-group card badge tabs dialog sheet dropdown-menu tooltip table skeleton breadcrumb avatar separator scroll-area accordion sonner`.
  Installer aussi `lucide-react sonner react-hook-form zod @hookform/resolvers next-themes` **sauf** `next-themes`
  (non utilisé : le thème est géré par `theme.ts`) — si `sonner` de shadcn importe `next-themes`, remplacer par la
  lecture de la classe `dark`. Rebuild web (`docker compose build web && docker compose up -d -V web`).

- [ ] **Étape 2 : adapter aux tokens** — dans chaque fichier `ui/*`, remplacer les classes de couleurs de shadcn
  (`bg-primary`, `text-primary-foreground`, `bg-background`, `text-foreground`, `bg-muted`, `text-muted-foreground`,
  `border-input`, `ring-ring`, `bg-destructive`, `bg-popover`, `bg-card`, `bg-secondary`, `bg-accent` au sens shadcn…)
  par les tokens du projet (`bg-accent text-white hover:bg-accent-hover`, `bg-surface`, `text-ink`, `bg-surface-raised`,
  `text-ink-muted`, `border-border-strong` pour les champs, `ring-focus`, `bg-danger-solid text-white`, …). Supprimer
  les variables CSS ajoutées par `shadcn init` dans `globals.css` (on garde uniquement nos tokens). `Button` :
  variantes et tailles de l'interface ci-dessus, `rounded-full`, `min-h-10` (40 px) pour `md`, `size="icon"` 40×40.
  Vérifier `grep -rnE "#[0-9a-fA-F]{3,6}|primary|foreground|muted\b|destructive|popover" web/src/components/ui` → aucune
  occurrence restante hors noms de variantes.

- [ ] **Étape 3 : tests (échouent)** — un test par brique applicative ; exemples obligatoires :

```tsx
// web/src/components/app/DataTable.test.tsx
import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import DataTable from "./DataTable";

afterEach(cleanup);
const rows = [{ id: 1, name: "Bravo", n: 2 }, { id: 2, name: "Alpha", n: 1 }];
const columns = [
  { key: "name", header: "Nom", cell: (r: typeof rows[0]) => r.name, sortValue: (r: typeof rows[0]) => r.name },
  { key: "n", header: "N", cell: (r: typeof rows[0]) => String(r.n) },
];

it("trie au clic sur un en-tête triable et expose aria-sort", () => {
  render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} caption="Liste" />);
  const table = screen.getByRole("table");
  fireEvent.click(within(table).getByRole("button", { name: "Nom" }));
  const cells = within(table).getAllByRole("row").slice(1).map((r) => r.textContent);
  expect(cells[0]).toContain("Alpha");
  expect(within(table).getByRole("columnheader", { name: /Nom/ }).getAttribute("aria-sort")).toBe("ascending");
});
```

```tsx
// web/src/components/app/EmptyState.test.tsx
import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Film } from "lucide-react";
import EmptyState from "./EmptyState";

it("affiche titre, texte et action", () => {
  render(<EmptyState icon={Film} title="Rien ici" description="Bientôt" action={<button>Agir</button>} />);
  expect(screen.getByRole("heading", { name: "Rien ici" })).toBeTruthy();
  expect(screen.getByText("Bientôt")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Agir" })).toBeTruthy();
});
```

```tsx
// web/src/components/app/ThemeToggle.test.tsx
import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import ThemeToggle from "./ThemeToggle";

afterEach(() => { cleanup(); document.documentElement.className = ""; });
const labels = { light: "Clair", dark: "Sombre", system: "Système", trigger: "Thème" };

it("bascule en sombre", async () => {
  render(<ThemeToggle labels={labels} initial="light" />);
  fireEvent.pointerDown(screen.getByRole("button", { name: "Thème" }));
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "Sombre" }));
  expect(document.documentElement.classList.contains("dark")).toBe(true);
});
```

  Reprendre les tests existants de `ClipCard` et `CopyButton` avec les nouvelles props (`labels`), et ajouter pour
  `ClipCard` : un titre de 200 caractères sans espace porte la classe `break-words` ou `truncate` (pas de débordement).
  `StatusBadge` : chaque statut a sa paire token (`to_review` → info, `ready` → success, `rendering` → warning,
  `failed` → danger). `Logo` : `compact` n'affiche que le pictogramme avec `aria-label={name}`.

- [ ] **Étape 4 : implémenter** les briques applicatives (Radix via les composants `ui/*` ; `DataTable` : en-têtes
  triables en `<button>` dans `<th aria-sort>`, version cartes via classes `hidden md:table` / `md:hidden` ;
  `ThemeToggle` : `DropdownMenu` + `DropdownMenuRadioGroup` appelant `applyTheme` ; `Logo` : SVG 9:16 arrondi + éclair
  en `fill-accent`, nom en `font-heading font-bold`).

- [ ] **Étape 5 :** `npm test` et `tsc --noEmit` → verts. Les anciennes importations de `@/components/ClipCard` /
  `CopyButton` sont mises à jour (les pages existantes compilent toujours).

- [ ] **Étape 6 : commit** — `feat(web): composants de l'interface (shadcn adaptés) et briques du backoffice`.

---

### Tâche 4 : i18n, routage par langue, pages publiques d'authentification

**Fichiers :**
- Créer : `web/src/i18n/routing.ts`, `web/src/i18n/navigation.ts`, `web/src/i18n/request.ts`, `web/src/proxy.ts`,
  `web/src/proxy.test.ts`, `web/messages/fr.json`, `web/messages/en.json`, `web/src/i18n/messages.test.ts`,
  `web/src/app/[locale]/layout.tsx`, `web/src/app/[locale]/(auth)/connexion/page.tsx`,
  `web/src/app/[locale]/(auth)/inscription/page.tsx`, `web/src/components/app/LocaleSwitcher.tsx` (+ test)
- Modifier : `web/next.config.ts` (plugin next-intl, en-têtes COEP), `web/src/app/layout.tsx` (passe-plat),
  `web/src/lib/nav.ts` (+ test), `web/src/lib/session.ts`, `web/src/lib/api.ts`, `web/src/components/AuthForm.tsx`
  (+ test, déplacé en `components/app/AuthForm.tsx`), `web/src/app/error.tsx` (déplacé en `[locale]/error.tsx`,
  traduit, aux tokens)
- Supprimer : `web/src/app/connexion/`, `web/src/app/inscription/`, `web/src/app/auth.css`

**Interfaces :**
- Consomme : composants (tâche 3), `THEME_SCRIPT` (tâche 2), polices (tâche 2).
- Produit :
  - `routing` (`defineRouting({ locales: ["fr", "en"], defaultLocale: "fr", localePrefix: "always", pathnames })`
    avec `pathnames` : `"/": "/"`, `"/connexion": { fr: "/connexion", en: "/login" }`,
    `"/inscription": { fr: "/inscription", en: "/signup" }`, `"/app": "/app"`, `"/app/clips": "/app/clips"`,
    `"/app/clips/[id]": "/app/clips/[id]"`, `"/app/clips/[id]/edit": "/app/clips/[id]/edit"`,
    `"/app/settings": "/app/settings"`, `"/app/help": "/app/help"`) ; type `Locale = "fr" | "en"` ;
  - `@/i18n/navigation` : `Link`, `redirect`, `useRouter`, `usePathname`, `getPathname` (`createNavigation(routing)`) ;
  - `proxy.ts` : middleware next-intl + redirections des anciennes adresses + en-tête de requête `x-pathname`
    (chemin complet avec la langue et la query) ; fonction pure exportée
    `legacyRedirect(pathname: string, search: string, locale: Locale): string | null` ;
  - `safeNext(s: string | string[] | null | undefined, locale: Locale): string` — défaut `/${locale}/app` ;
    un chemin interne sans préfixe de langue reçoit `/${locale}` ;
  - `loginUrl(path: string, locale: Locale): string` → `/fr/connexion?suite=…` ou `/en/login?suite=…` ;
  - `session.ts` : `getUser()` lit `GET /me` (`User = { id; email; locale: Locale }`), `requireUser(path, locale)`
    redirige vers `loginUrl(path, locale)` ;
  - `apiFetch` : sur 401, `navigation.go(loginUrl(location.pathname + location.search, currentLocale()))` où
    `currentLocale()` lit le premier segment de `location.pathname` (`fr` par défaut) ;
  - `LocaleSwitcher({ label: string })` : bascule fr ↔ en sur la même page en gardant params et query
    (`router.replace({ pathname, params, query }, { locale })`), et appelle `PATCH /backend/me {locale}` si l'utilisateur
    est connecté (prop `signedIn: boolean`) ;
  - messages : un fichier par langue, espaces de noms `common, nav, landing, auth, dashboard, clips, clip, editor,
    settings, help, errors, status`.

- [ ] **Étape 1 : dépendance** — `docker compose run --rm web npm install next-intl` (version compatible Next 16 ;
  lire `web/node_modules/next-intl/README.md` et la doc embarquée pour `proxy.ts`, `createMiddleware`,
  `defineRouting`, `pathnames`, `createNavigation`, `getRequestConfig`) ; rebuild web.

- [ ] **Étape 2 : tests (échouent)** :

```ts
// web/src/lib/nav.test.ts (remplace l'existant ; garder les cas piégés déjà présents en les adaptant)
import { describe, expect, it } from "vitest";
import { loginUrl, safeNext } from "./nav";

describe("safeNext", () => {
  it("garde un chemin interne avec langue", () => expect(safeNext("/en/app/clips/3", "fr")).toBe("/en/app/clips/3"));
  it("préfixe un chemin sans langue", () => expect(safeNext("/app/clips/3", "en")).toBe("/en/app/clips/3"));
  it("tableau de paramètres → défaut", () => expect(safeNext(["/app", "/x"], "fr")).toBe("/fr/app"));
  it.each([null, undefined, "", "//evil.com", "https://evil.com", "/\\evil.com", "/\t/evil.com", "/\n/evil.com",
           "/\r/evil.com", "/ /evil.com", "javascript:alert(1)", "app"])(
    "refuse %j", (v) => expect(safeNext(v as string | null | undefined, "fr")).toBe("/fr/app"));
});

it("loginUrl selon la langue", () => {
  expect(loginUrl("/fr/app/clips/3/edit", "fr")).toBe("/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F3%2Fedit");
  expect(loginUrl("/en/app", "en")).toBe("/en/login?suite=%2Fen%2Fapp");
});
```

```ts
// web/src/proxy.test.ts
import { expect, it } from "vitest";
import { legacyRedirect } from "./proxy";

it.each([
  ["/connexion", "?suite=%2Fapp", "fr", "/fr/connexion?suite=%2Fapp"],
  ["/connexion", "", "en", "/en/login"],
  ["/inscription", "", "en", "/en/signup"],
  ["/app", "", "fr", "/fr/app"],
  ["/app/clips/12", "", "en", "/en/app/clips/12"],
  ["/clips/12/edit", "", "fr", "/fr/app/clips/12/edit"],
])("%s%s (%s) → %s", (path, search, locale, expected) => {
  expect(legacyRedirect(path, search, locale as "fr" | "en")).toBe(expected);
});

it("ignore les adresses déjà localisées", () => {
  expect(legacyRedirect("/fr/app", "", "fr")).toBeNull();
  expect(legacyRedirect("/backend/clips/1/render", "", "fr")).toBeNull();
});
```

```ts
// web/src/i18n/messages.test.ts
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
```

  `LocaleSwitcher.test.tsx` : moquer `@/i18n/navigation` (`usePathname` → `"/app/clips/[id]"`, `useRouter` → objet
  avec `replace` espion), `next/navigation` (`useParams` → `{ id: "12" }`, `useSearchParams` → `"etat=ready"`),
  `next-intl` (`useLocale` → `"fr"`) ; cliquer « EN » → `replace` appelé avec
  `({ pathname: "/app/clips/[id]", params: { id: "12" }, query: { etat: "ready" } }, { locale: "en" })` ; avec
  `signedIn`, `fetch` appelé avec `PATCH /backend/me` et `{"locale":"en"}`.

- [ ] **Étape 3 :** `npm test` → échecs.

- [ ] **Étape 4 : implémenter** `routing.ts`, `navigation.ts`, `request.ts` (charge `messages/${locale}.json`),
  `nav.ts` :

```ts
import type { Locale } from "@/i18n/routing";

const LOCALES = ["fr", "en"];

/** Chemin de retour après connexion : chemin interne uniquement (voir les cas piégés dans nav.test.ts). */
export function safeNext(s: string | string[] | null | undefined, locale: Locale): string {
  const fallback = `/${locale}/app`;
  if (typeof s !== "string" || !s.startsWith("/") || s.startsWith("//") || /[\x00-\x20\x7f\\]/.test(s)) return fallback;
  try {
    const u = new URL(s, "http://x");
    if (u.origin !== "http://x") return fallback;
  } catch {
    return fallback;
  }
  const first = s.split("/")[1]?.split("?")[0] ?? "";
  return LOCALES.includes(first) ? s : `/${locale}${s}`;
}

export function loginUrl(path: string, locale: Locale): string {
  return `/${locale}/${locale === "en" ? "login" : "connexion"}?suite=${encodeURIComponent(path)}`;
}
```

  `proxy.ts` :

```ts
import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { routing, type Locale } from "./i18n/routing";

const intl = createMiddleware(routing);
const LEGACY: [RegExp, (m: RegExpMatchArray, l: Locale) => string][] = [
  [/^\/connexion\/?$/, (_m, l) => (l === "en" ? "/en/login" : "/fr/connexion")],
  [/^\/inscription\/?$/, (_m, l) => (l === "en" ? "/en/signup" : "/fr/inscription")],
  [/^\/app(\/.*)?$/, (m, l) => `/${l}/app${m[1] ?? ""}`],
  [/^\/clips\/(\d+)\/edit\/?$/, (m, l) => `/${l}/app/clips/${m[1]}/edit`],
];

export function legacyRedirect(pathname: string, search: string, locale: Locale): string | null {
  for (const [re, to] of LEGACY) {
    const m = pathname.match(re);
    if (m) return to(m, locale) + search;
  }
  return null;
}

function preferredLocale(req: NextRequest): Locale {
  const cookie = req.cookies.get("NEXT_LOCALE")?.value;
  if (cookie === "fr" || cookie === "en") return cookie;
  const accept = req.headers.get("accept-language") ?? "";
  return /^\s*en\b/i.test(accept) ? "en" : "fr";
}

export default function proxy(req: NextRequest) {
  const { pathname, search } = req.nextUrl;
  const legacy = legacyRedirect(pathname, search, preferredLocale(req));
  if (legacy) return NextResponse.redirect(new URL(legacy, req.url), 307);
  req.headers.set("x-pathname", pathname + search);
  return intl(req);
}

export const config = { matcher: ["/((?!backend|_next|.*\\..*).*)"] };
```

  (Si `req.headers.set` n'est pas propagé par le middleware next-intl, passer l'en-tête via
  `NextResponse.next({ request: { headers } })` combiné à la réponse d'`intl` selon la doc next-intl « composing
  middlewares » ; tester en réel à l'étape 8 que `x-pathname` arrive dans `headers()` d'une page.)

  `next.config.ts` : envelopper avec `createNextIntlPlugin("./src/i18n/request.ts")` ; garder rewrites,
  `allowedDevOrigins`, `experimental` ; remplacer la source des en-têtes COOP/COEP `"/clips/:path*"` par
  `"/:locale/app/clips/:id/edit"`, garder `"/_next/:path*"`.

  `app/layout.tsx` devient `export default function RootLayout({ children }) { return children; }` ;
  `app/[locale]/layout.tsx` : vérifie la locale (`hasLocale`, sinon `notFound()`), `setRequestLocale`, rend
  `<html lang={locale} className={`${inter.variable} ${spaceGrotesk.variable}`} suppressHydrationWarning>`, `<head>`
  avec `<script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />`, `<body className="bg-canvas text-ink font-body">`,
  `NextIntlClientProvider`, `<Toaster richColors closeButton position="top-right" />` ; métadonnées
  (`title.template` `%s · {product_name}`).

  Pages `(auth)/connexion` et `(auth)/inscription` : centrées, `Logo`, carte `AuthForm` (react-hook-form + zod :
  e-mail ≤ 254, mot de passe 8–128), messages traduits (`auth.*`, `errors.*`), redirection si connecté vers
  `safeNext(suite, locale)` ; après succès, navigation pleine vers `safeNext(suite, locale)`. Le formulaire garde
  les libellés « E-mail » / « Mot de passe » en FR et « Email » / « Password » en EN ; les erreurs passent par une
  notification Sonner ET un message `role="alert"` sous le formulaire.

  Langue du compte (spec §4.6) : après une connexion réussie, si le cookie `NEXT_LOCALE` est absent, la
  navigation se fait vers `safeNext(suite, user.locale)` (la réponse de `/auth/login` est suivie d'un `GET /backend/me`)
  et le cookie `NEXT_LOCALE` est posé ; test Vitest dans `AuthForm.test.tsx`.

  `api.ts` : `apiFetch` 401 → `loginUrl` localisée (voir Interfaces). `session.ts` : `getUser` sur `/me`,
  `requireUser(path, locale)`.

  `messages/fr.json` / `en.json` : créer **toutes** les clés nécessaires à cette tâche (common, auth, errors) ; les
  tâches suivantes ajoutent les leurs, toujours dans les deux fichiers.

- [ ] **Étape 5 :** `npm test`, `tsc --noEmit` → verts. Les anciennes pages `/app`, `/clips/[id]/edit` et `/`
  continuent de compiler pendant la transition (elles sont migrées tâches 5–7) : les adapter au minimum aux
  nouvelles signatures (`requireUser(path, "fr")`).

- [ ] **Étape 6 : vérification réelle** :
  `curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" -H "Accept-Language: en-US" http://127.0.0.1:3010/connexion`
  → `307 …/en/login` ; `curl … http://127.0.0.1:3010/fr/connexion` → 200, contient « Se connecter » ;
  `curl … http://127.0.0.1:3010/en/login` → 200, contient « Sign in » ; `curl … "http://127.0.0.1:3010/fr/connexion?suite=a&suite=b"` → 200 (pas 500).

- [ ] **Étape 7 : commit** — `feat(web): i18n FR/EN, routage par langue et pages de connexion`.

---

### Tâche 5 : cadre du backoffice, navigation déclarée, tableau de bord, mes clips, détail

**Fichiers :**
- Créer : `web/src/lib/navigation.ts` (+ test), `web/src/components/app/AppShell.tsx`, `AppSidebar.tsx`,
  `AppTopbar.tsx`, `UserMenu.tsx` (+ tests ciblés), `web/src/app/[locale]/app/layout.tsx`,
  `web/src/app/[locale]/app/page.tsx` (tableau de bord), `web/src/app/[locale]/app/clips/page.tsx`,
  `web/src/app/[locale]/app/clips/[id]/page.tsx`, `web/src/lib/clips.ts` (+ test)
- Supprimer : `web/src/app/app/` (layout, page, clips/[id], backoffice.css, layout.test.tsx — réécrit ici),
  `web/src/components/LogoutButton.tsx` (intégré au `UserMenu`)

**Interfaces :**
- Consomme : `requireUser(path, locale)`, `apiGet`, `getLanding` (session.ts), `Link`/`usePathname` (i18n),
  briques (tâche 3), `LocaleSwitcher` (tâche 4), `GET /me/videos`, `GET /me/clips/{id}`, `POST /auth/logout`.
- Produit :
  - `navigation.ts` :

```ts
import type { LucideIcon } from "lucide-react";
import { CreditCard, Film, HelpCircle, LayoutDashboard, Megaphone, Settings, Twitch, Upload } from "lucide-react";

export type NavGroup = "main" | "account";
export interface NavItem { key: string; href: "/app" | "/app/clips" | "/app/settings" | "/app/help" | null; icon: LucideIcon; group: NavGroup; soon?: true }

export const NAV_ITEMS: NavItem[] = [
  { key: "dashboard", href: "/app", icon: LayoutDashboard, group: "main" },
  { key: "clips", href: "/app/clips", icon: Film, group: "main" },
  { key: "newVideo", href: null, icon: Upload, group: "main", soon: true },
  { key: "campaigns", href: null, icon: Megaphone, group: "main", soon: true },
  { key: "twitch", href: null, icon: Twitch, group: "main", soon: true },
  { key: "billing", href: null, icon: CreditCard, group: "account", soon: true },
  { key: "settings", href: "/app/settings", icon: Settings, group: "account" },
  { key: "help", href: "/app/help", icon: HelpCircle, group: "account" },
];

/** Entrée active pour un chemin interne sans langue (« /app/clips/12 » → clips). */
export function activeItem(path: string): NavItem | undefined {
  return [...NAV_ITEMS].filter((i) => i.href && (path === i.href || path.startsWith(`${i.href}/`)))
    .sort((a, b) => (b.href?.length ?? 0) - (a.href?.length ?? 0))[0];
}
```

  (Les libellés viennent de `nav.<key>` dans les messages.)
  - `clips.ts` : `filterClips(videos: MeVideo[], status: ClipStatus | "all"): MeVideo[]` (garde les vidéos qui ont
    au moins un clip du statut ; `all` = inchangé) ; `recentClips(videos: MeVideo[], n: number): CardClip[]` (les n
    clips aux id les plus grands) ; `summary(videos): { total: number; ready: number }`.
  - Garde d'accès dans `app/[locale]/app/layout.tsx` : `const path = (await headers()).get("x-pathname") ??
    `/${locale}/app``; `const user = await requireUser(path, locale)` ; les pages n'appellent plus `requireUser`.

- [ ] **Étape 1 : tests (échouent)** — `navigation.test.ts` : `activeItem("/app/clips/12")?.key === "clips"`,
  `activeItem("/app")?.key === "dashboard"`, `activeItem("/app/settings")?.key === "settings"`, entrées `soon` sans
  `href`, chaque `key` a sa traduction `nav.<key>` en FR et EN (importer les JSON). `clips.test.ts` : filtre et
  récents sur un jeu de 2 vidéos. `AppSidebar.test.tsx` : une entrée `soon` n'est pas un lien (`queryByRole("link",
  { name: /Campagnes/ })` nul), porte le badge « Bientôt » et un `aria-disabled="true"` ; l'entrée active a
  `aria-current="page"`. (Fournir les messages via `NextIntlClientProvider` dans le test.)

- [ ] **Étape 2 :** `npm test` → échecs.

- [ ] **Étape 3 : implémenter** le cadre (spec §5.1) :
  - ≥ 1024 px (`lg:`) : `AppSidebar` fixe (largeur 16 rem, repliable en 4,5 rem par un bouton ; choix gardé en
    cookie `sidebar=collapsed`), groupes « Principal » et « Compte » (`nav.groups.*`), encart crédits « bêta :
    illimité » ; `AppTopbar` : bouton menu (< 1024 px), fil d'Ariane (accueil du backoffice → section → page),
    `LocaleSwitcher`, `ThemeToggle`, `UserMenu` (avatar initiales, e-mail tronqué avec `title`, Paramètres,
    Se déconnecter → `POST /backend/auth/logout` puis `location.assign("/<locale>")`) ;
  - < 1024 px : la barre latérale est rendue dans un `Sheet` ouvert par le bouton menu ;
  - entrée `soon` : `<span aria-disabled="true">` + `Badge` « Bientôt » + `Tooltip` « Arrive bientôt » au survol/focus
    (focusable, `tabIndex={0}`) ;
  - zone de contenu : `main` avec `max-w-screen-xl mx-auto px-4 md:px-6 py-6`, `min-w-0` sur les enfants flex.
  - **Tableau de bord** : `PageHeader` (« Bonjour » + e-mail local), 3 `StatCard` (clips, prêts, crédits
    « bêta : illimité »), grille des 6 `recentClips` (`ClipCard`), raccourcis ; vide → `EmptyState`.
  - **Mes clips** : `PageHeader`, filtres par état (`Tabs` ou boutons segmentés liés à `?etat=all|to_review|ready|rendering|failed`),
    sections par vidéo (titre en `break-words`, méta), grille `ClipCard` (`grid-cols-2 sm:grid-cols-3 lg:grid-cols-4
    xl:grid-cols-5`) ; vide → `EmptyState`.
  - **Détail** : reprendre le contenu actuel (`web/src/app/app/clips/[id]/page.tsx`) avec les composants
    (`Card`, `Button`, `CopyButton`, `StatusBadge`), lecteur 9:16 limité en largeur (`max-w-sm`), une colonne
    < 1024 px, deux ≥ 1024 px ; textes `clip.*` ; 404 si clip absent/autre compte (`notFound()`).
  - Toutes les durées via `useFormatter`/`getFormatter` de next-intl ou `formatDuration` existant ; états via
    `status.*`.

- [ ] **Étape 4 :** `npm test`, `tsc --noEmit` → verts.

- [ ] **Étape 5 : vérification réelle** — avec un compte jetable (créé par `POST /auth/signup` via le relais, vidéo
  du clip 13 rattachée par `POST /admin/assign-owner` avec le jeton du conteneur api, sans jamais l'afficher) :
  `GET /fr/app/clips/13` sans cookie → 307 vers `/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F13` ;
  `GET /en/app` avec cookie → 200 contient « Dashboard » ; `GET /fr/app/clips?etat=ready` → 200. Remettre la vidéo
  du clip 13 à son propriétaire d'avant (lire `owner_email` avant via `GET /videos/{id}` admin) et supprimer le
  compte jetable (`DELETE /admin/users/{email}`).

- [ ] **Étape 6 : commit** — `feat(web): cadre du backoffice, navigation déclarée, tableau de bord et clips`.

---

### Tâche 6 : page d'accueil localisée, paramètres, aide

**Fichiers :**
- Créer : `web/src/app/[locale]/page.tsx` (accueil), `web/src/components/app/DemoClip.tsx` (déplacé + test),
  `web/src/app/[locale]/app/settings/page.tsx`, `web/src/components/app/settings/{ProfileForm,PasswordForm,AppearanceForm}.tsx`
  (+ tests), `web/src/app/[locale]/app/help/page.tsx`, `web/src/components/app/FeedbackForm.tsx` (+ test)
- Supprimer : `web/src/app/page.tsx`, `web/src/app/landing.css`, `web/src/components/DemoClip.tsx` (+ test, déplacés)

**Interfaces :**
- Consomme : `getLanding`, `getUser`, briques, `LocaleSwitcher`, `ThemeToggle`, `applyTheme`, `PATCH /backend/me`,
  `POST /backend/auth/password`, `POST /backend/feedback`.
- Produit : pages `/fr|en` (accueil), `/fr|en/app/settings?onglet=profile|security|appearance`, `/fr|en/app/help`.

- [ ] **Étape 1 : tests (échouent)** :
  - `DemoClip.test.tsx` : lecture muette en boucle, son au clic (cas existants) ; avec `matchMedia("(prefers-reduced-motion: reduce)")`
    vrai : pas d'`autoplay`, un bouton « Lire » présent.
  - `PasswordForm.test.tsx` : nouveau ≠ confirmation → message `role="alert"` sans appel réseau ; succès 204 →
    notification de succès (mock `sonner` `toast.success`) et champs vidés ; 401 → message « mot de passe actuel
    incorrect » traduit.
  - `FeedbackForm.test.tsx` : message < 10 caractères → erreur sans appel ; succès → `fetch` appelé avec
    `/backend/feedback`, `{"kind":"bug","message":"…","page":"/fr/app/clips"}` (page = prop `page`).
  - `ProfileForm.test.tsx` : changer la langue appelle `PATCH /backend/me` puis `router.replace` vers la même page
    dans la nouvelle langue.

- [ ] **Étape 2 :** `npm test` → échecs.

- [ ] **Étape 3 : implémenter** :
  - **Accueil** (`[locale]/page.tsx`) : mêmes sections que l'actuelle (`web/src/app/page.tsx`) — en-tête (Logo,
    `LocaleSwitcher`, `ThemeToggle`, lien Connexion ou « Mes clips »), accroche (titre `clamp(2rem,6vw,3.75rem)`,
    mot accentué en `text-accent-ink`), boutons, démo (carrousel `data-scroll-x`, centré quand il tient : marges
    automatiques sur le premier/dernier élément), « Comment ça marche », points forts (« Règles de campagne » +
    badge « Bientôt »), tarifs « bêta » (formules de `landing.plans`), pied de page (nom + année + sélecteur de
    langue). Textes `landing.*`. `DemoClip` : sous `prefers-reduced-motion`, pas d'autoplay, bouton « Lire ».
  - **Paramètres** : `PageHeader`, `Tabs` liés à `?onglet=` ; Profil : e-mail en lecture seule, `Select` langue ;
    Sécurité : `PasswordForm` (ancien, nouveau 8–128, confirmation ; react-hook-form + zod) ; Apparence :
    `RadioGroup` Clair/Sombre/Système appelant `applyTheme` (valeur initiale lue du cookie `theme` côté serveur).
  - **Aide** : `PageHeader`, FAQ (`Accordion`, 5 questions `help.faq.*`), `FeedbackForm` (type `RadioGroup`
    bug/idée, message `Textarea` 10–2000 avec compteur, page = `document.referrer` interne si présent sinon
    `/<locale>/app/help`) ; succès → notification et formulaire vidé.

- [ ] **Étape 4 :** `npm test`, `tsc --noEmit` → verts. Vérifier `curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n"
  -H "Accept-Language: en" http://127.0.0.1:3010/` → `307 …/en` ; `/fr` → 200 contient « Créer un compte ».

- [ ] **Étape 5 : commit** — `feat(web): accueil localisé, paramètres du compte et page d'aide`.

---

### Tâche 7 : éditeur intégré (adresse, traduction, identité, responsive)

**Fichiers :**
- Créer : `web/src/app/[locale]/app/clips/[id]/edit/page.tsx`, `web/src/components/editor/` (déplacement de
  `Editor.tsx`, `Preview.tsx`, `Timeline.tsx`, `Inspector.tsx`, `StylePanel.tsx`, `AddPanel.tsx`, `RenderBar.tsx`,
  `fields.tsx`), `web/src/components/editor/editor.css` (réécriture de `web/src/app/editor.css` aux tokens),
  `web/src/components/editor/EditorLayout.test.tsx`
- Modifier : `web/src/lib/panels.ts` (+ test), `web/src/lib/useRender.ts`, `web/src/lib/usePreviewAss.ts`
  (messages par clés), `web/src/lib/types.ts` si besoin
- Supprimer : `web/src/app/clips/`, `web/src/app/editor.css`

**Interfaces :**
- Consomme : garde de la mise en page `[locale]/app` (tâche 5), briques et `ui/*` (tâche 3), messages `editor.*`.
- Produit : éditeur sur `/fr|en/app/clips/<id>/edit`, sans texte en dur ; les fonctions de `panels.ts`,
  `useRender.ts`, `usePreviewAss.ts` qui renvoyaient des phrases françaises renvoient désormais des **clés**
  (`{ key: string; values?: Record<string, string | number> }`) traduites par les composants.

- [ ] **Étape 1 : inventaire** — `grep -rnE "\"[A-ZÀ-ÖØ-Ý][^\"]*[a-zà-ÿ]\"|>[^<{]*[A-Za-zÀ-ÿ]{3,}[^<{]*<" web/src/components/{Editor,Preview,Timeline,Inspector,StylePanel,AddPanel,RenderBar,fields}.tsx web/src/lib/{panels,useRender,usePreviewAss}.ts` :
  chaque texte visible devient une clé `editor.*` (FR = texte actuel, EN = traduction). Les messages d'erreur de
  validation renvoyés par l'API (liste du 422) restent affichés tels quels (dette spec §4.5).

- [ ] **Étape 2 : tests (échouent)** — adapter `panels.test.ts`, `useRender.test.ts`, `usePreviewAss.test.ts` aux
  clés (ex. `renderBlocked(...)` renvoie `{ key: "editor.render.blocked.conflict" }`) ; `EditorLayout.test.tsx` :
  rendre l'agencement (composant `EditorLayout` qui reçoit les zones `preview`, `panels`, `timeline` en props) et
  vérifier, avec `window.innerWidth` 360 puis 1440 (`matchMedia` moqué), que sous 768 px les panneaux sont dans des
  onglets (`role="tablist"` avec Inspecteur / Style / Ajouter) et qu'au-dessus ils sont côte à côte (pas de
  `tablist`) ; la timeline est dans un conteneur `data-scroll-x`.

- [ ] **Étape 3 :** `npm test` → échecs.

- [ ] **Étape 4 : implémenter** :
  - Page `[locale]/app/clips/[id]/edit/page.tsx` : `<Editor clipId={Number(id)} />` (la garde est dans la mise en
    page ; l'éditeur occupe la zone de contenu sans la marge max-width : `className` dédiée sur `main` via une
    variante de mise en page « plein écran » — l'`AppShell` accepte `fullBleed` quand le chemin finit par `/edit`).
  - Couleurs : `editor.css` n'utilise que `var(--…)` des tokens ; l'aperçu (canvas) garde un fond noir (contenu
    vidéo), entouré de surfaces aux tokens ; contrôles en composants `ui/*` (`Button`, `Input`, `Select`, `Switch`,
    `Tabs`, `Slider` si présent sinon `input[type=range]` stylé aux tokens).
  - Agencement (spec §6) : `EditorLayout` — ≥ 1024 px : grille aperçu | panneaux, timeline dessous ; 768–1023 px :
    même grille, panneaux plus étroits ; < 768 px : aperçu (hauteur max 55 dvh), `Tabs` des panneaux, timeline
    dans `div[data-scroll-x]` (`overflow-x: auto`). Cibles tactiles ≥ 40 px. La barre de rendu reste visible.
  - Raccourcis clavier inchangés.

- [ ] **Étape 5 :** `npm test`, `tsc --noEmit` → verts ; vérification réelle : compte jetable propriétaire du clip 13
  (comme tâche 5), `GET /en/app/clips/13/edit` → 200 avec les en-têtes `Cross-Origin-Embedder-Policy: require-corp`
  et `Cross-Origin-Opener-Policy: same-origin` ; remise en état du clip 13 et suppression du compte.

- [ ] **Étape 6 : commit** — `feat(web): éditeur traduit, aux couleurs de l'identité et responsive`.

---

### Tâche 8 : nettoyage, documentation du backoffice

**Fichiers :**
- Créer : `docs/backoffice.md`
- Modifier : `README.md`, `web/src/lib/session.ts` (retirer ce qui n'est plus utilisé), tout fichier encore
  importé depuis les anciens emplacements
- Supprimer : tout reliquat (`web/src/app/app`, `web/src/app/clips`, anciennes feuilles CSS, `page.module.css`,
  `favicon.ico` remplacé par `web/src/app/icon.svg` = pictogramme du `Logo`)

- [ ] **Étape 1 : vérifications automatiques** (à écrire en test Vitest `web/src/rules.test.ts`, qui lit les fichiers
  de `web/src` avec `node:fs`) :
  - aucun fichier `.tsx`/`.ts`/`.css` sous `web/src` (hors `styles/tokens.ts`, `globals.css`, tests) ne contient
    de couleur hexadécimale `#[0-9a-fA-F]{3,8}\b` ;
  - aucun fichier ne contient `overflow-x: hidden`, `overflow-x-hidden` ou `overflow: hidden` appliqué à `html`/`body` ;
  - aucun import de `next/link` hors `src/i18n/navigation.ts` ;
  - toute page sous `src/app/[locale]/app/` n'importe pas `requireUser` (la garde est dans la mise en page) et la
    mise en page `[locale]/app/layout.tsx` l'appelle.
- [ ] **Étape 2 :** corriger ce que le test révèle ; `npm test`, `tsc --noEmit` → verts.
- [ ] **Étape 3 : `docs/backoffice.md`** (spec §5.4) : ajouter une section pas à pas (page, entrée `NAV_ITEMS`, clés
  `nav.<key>` FR/EN, briques, notifications, route API protégée, ajout de la page à la matrice e2e
  `web/e2e/pages.py`), avec un exemple complet de page minimale.
- [ ] **Étape 4 : README** : adresses `http://localhost:3010/fr` et `/en`, comptes, commandes de tests (Vitest,
  matrice e2e, Lighthouse — renvoi vers la tâche 10 une fois faite).
- [ ] **Étape 5 : commit** — `docs: guide du backoffice et règles de l'interface vérifiées par test`.

---

### Tâche 9 : tests de bout en bout — parcours et matrice responsive/accessibilité

**Fichiers :**
- Créer : `web/e2e/pages.py`, `web/e2e/test_matrix.py`, `web/e2e/test_i18n.py`, `web/e2e/checks.py`
- Modifier : `web/e2e/helpers.py`, `web/e2e/test_accounts.py`, `web/e2e/test_editor.py`, `compose.yaml` (service
  `e2e` : installer `axe-playwright-python`), `.gitignore` (`web/e2e/artifacts/`)

**Interfaces :**
- Consomme : toutes les pages ; helpers `account_owning_clip`, `api`, `fill_login` existants.
- Produit :
  - `checks.py` : `assert_no_overflow(page)` et `assert_axe_clean(page)` :

```python
"""Vérifications communes : aucun débordement horizontal, aucune violation axe (WCAG 2.1 AA)."""
from axe_playwright_python.sync_playwright import Axe

_axe = Axe()

OVERFLOW_JS = """() => {
  const vw = document.documentElement.clientWidth;
  const out = [];
  if (document.documentElement.scrollWidth > vw) out.push(`page: scrollWidth ${document.documentElement.scrollWidth} > ${vw}`);
  for (const el of document.body.querySelectorAll('*')) {
    if (el.closest('[data-scroll-x]')) continue;
    const s = getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden' || s.position === 'fixed') continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right > vw + 1 || r.left < -1) out.push(`${el.tagName.toLowerCase()}.${(el.className||'').toString().slice(0,60)} [${Math.round(r.left)}, ${Math.round(r.right)}]`);
  }
  return out.slice(0, 10);
}"""


def assert_no_overflow(page) -> None:
    problems = page.evaluate(OVERFLOW_JS)
    assert not problems, "débordement : " + " | ".join(problems)


def assert_axe_clean(page) -> None:
    results = _axe.run(page, options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]}})
    violations = results.response["violations"]
    assert not violations, "axe : " + " | ".join(
        f"{v['id']} ({len(v['nodes'])}) {v['nodes'][0]['target']}" for v in violations)
```

  - `pages.py` : liste des pages de la matrice, chacune `(nom, chemin_fr, chemin_en, besoin)` avec
    `besoin ∈ {"public", "session", "clip"}` : accueil (`/fr`, `/en`), connexion (`/fr/connexion`, `/en/login`),
    inscription (`/fr/inscription`, `/en/signup`), tableau de bord (`/fr/app`, `/en/app`), mes clips, détail
    (`/fr/app/clips/{clip}`), éditeur (`…/edit`), paramètres ×3 onglets (`?onglet=profile|security|appearance`), aide.

- [ ] **Étape 1 : adapter les parcours existants** aux nouvelles adresses : `test_accounts.py` (inscription depuis
  `/fr` → `/fr/app` vide ; redirection `/fr/app/clips/<id>/edit` → `/fr/connexion?suite=…` puis retour sur
  l'éditeur après connexion ; déconnexion), `test_editor.py` (`/fr/app/clips/<id>/edit`, libellés FR), `helpers.py`
  (`fill_login` avec libellés selon la langue).

- [ ] **Étape 2 : `test_i18n.py`** :
  - `/` avec `Accept-Language: en-US` → `/en` ; avec `fr-FR` → `/fr` ;
  - anciennes adresses : `/connexion` → `/fr/connexion` (Accept-Language fr), `/clips/<id>/edit` → `/<l>/app/clips/<id>/edit` ;
  - sélecteur de langue sur `/fr/app/clips/<id>` → `/en/app/clips/<id>` ; sur `/fr/connexion?suite=%2Ffr%2Fapp` →
    `/en/login?suite=%2Ffr%2Fapp` ; la langue choisie persiste après rechargement (cookie `NEXT_LOCALE`) ;
  - thème « Sombre » choisi dans les paramètres → `html.dark` après rechargement ;
  - changement de mot de passe depuis Paramètres → notification de succès, reconnexion avec le nouveau mot de passe ;
  - envoi d'un retour depuis Aide → notification, puis `GET /admin/feedback` (jeton) contient le message.
  Tous avec comptes jetables nettoyés en `finally` (helpers existants).

- [ ] **Étape 3 : `test_matrix.py`** — paramétré `pages × ("fr","en") × ("light","dark") × (360,390,768,1024,1440)` :
  contexte Playwright avec `viewport={"width": w, "height": 900}`, cookie `theme` = thème, cookie `NEXT_LOCALE`,
  `color_scheme` assorti ; pour les pages `session`/`clip`, cookie de session d'un compte jetable propriétaire du
  clip testé (créé une fois par module via une fixture `scope="module"` utilisant `account_owning_clip`) ; données
  longues : avant la matrice, enregistrer pour le clip un titre TikTok de 120 caractères sans espace via
  `PATCH /clips/{id}` (admin) et le restaurer à la fin. Pour chaque page : `goto` (`wait_until="load"`), attendre
  `document.fonts.ready`, `assert_no_overflow`, `assert_axe_clean`, capture `artifacts/{nom}-{l}-{t}-{w}.png`.
  Marquer le test `@pytest.mark.matrix` ; la commande e2e par défaut lance tout.

- [ ] **Étape 4 :** `docker compose --profile tools run --rm e2e` → tout passe. Corriger dans les composants/pages
  toute violation ou tout débordement trouvé (commits `fix(web): …` séparés, avec la page et la largeur en cause dans
  le message). Vérifier ensuite en base : aucun compte `e2e-%`, la vidéo du clip 13 appartient à son propriétaire
  d'avant, le titre TikTok du clip est restauré.

- [ ] **Étape 5 : commit** — `test(web): parcours i18n et matrice responsive et accessibilité`.

---

### Tâche 10 : audit Lighthouse (accessibilité)

**Fichiers :**
- Créer : `web/e2e/lighthouse/run.mjs`, `web/e2e/lighthouse/package.json`
- Modifier : `compose.yaml` (service `lighthouse`, profil tools), `README.md`

**Interfaces :**
- Consomme : pages publiques et backoffice ; routes admin pour le compte jetable.

- [ ] **Étape 1 : service** — `compose.yaml` :

```yaml
  lighthouse:
    image: mcr.microsoft.com/playwright:v1.49.0-noble
    profiles: ["tools"]
    working_dir: /lh
    volumes: ["./web/e2e/lighthouse:/lh"]
    environment:
      LH_BASE_URL: http://web:3000
      LH_API_URL: http://api:8000
      LH_CLIP_ID: ${E2E_CLIP_ID:-13}
      LH_ADMIN_TOKEN: ${CF_ADMIN_TOKEN:-}
    command: sh -c "npm install --no-audit --no-fund && node run.mjs"
    depends_on: [web]
```

  `package.json` : `{ "type": "module", "dependencies": { "lighthouse": "^12", "chrome-launcher": "^1" } }`.

- [ ] **Étape 2 : `run.mjs`** — crée un compte jetable (signup sur `LH_API_URL`), lui rattache la vidéo du clip
  (`/admin/assign-owner`, en mémorisant `owner_email` d'avant), récupère le cookie `cf_session` ; lance Chromium
  (`chrome-launcher`, `CHROME_PATH` = Chromium de l'image Playwright, `--headless=new --no-sandbox`) ; pour chaque
  page (`/fr`, `/fr/connexion`, `/fr/app`, `/fr/app/clips/<id>/edit`) × thème (`light`, `dark`) : `lighthouse(url,
  { port, onlyCategories: ["accessibility"], extraHeaders: { Cookie: "cf_session=…; theme=<t>; NEXT_LOCALE=fr" },
  formFactor: "desktop", screenEmulation: { disabled: true } })` ; échec (code de sortie 1) si `score < 0.95` ou si
  l'audit `color-contrast` n'a pas le score 1 ; affiche un tableau page/thème/score/contraste ; en `finally` rend la
  vidéo et supprime le compte.

- [ ] **Étape 3 :** `docker compose --profile tools run --rm lighthouse` → toutes les lignes ≥ 0,95 et contraste
  OK ; corriger sinon (commits `fix(web): …`). README : section « Accessibilité » avec les deux commandes (matrice e2e,
  Lighthouse) et ce qu'elles vérifient.

- [ ] **Étape 4 : commit** — `test(web): audit Lighthouse d'accessibilité en clair et en sombre`.
