# D4 — Mise en ligne sur le VPS (clipy.fr) — plan d'implémentation

> **Pour les agents :** sous-compétence requise : superpowers:subagent-driven-development (recommandé) ou
> superpowers:executing-plans. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** Clipy tourne sur `https://clipy.fr`, sur le VPS Hostinger, configuré comme la production : inscription
avec confirmation d'adresse, paiement, ajout de vidéo et clips ; e-mails Brevo (confirmation, mot de passe oublié,
clips prêts, crédits bas) ; pages légales FR/EN ; suppression du compte ; limites de débit ; base sauvegardée chaque
nuit dans R2 ; mise à jour en une commande (`deploy.sh <sha>`) et retour arrière par étiquette d'image ; alertes.

**Architecture :** un seul jeu d'images (`clipy-api`, `clipy-web`) construit par GitHub Actions et publié sur GHCR ;
sur le VPS, `compose.prod.yaml` (Caddy, PostgreSQL, api, web, worker-io, backup) lit `/srv/clipy/.env.prod` ;
`CF_ENV=prod` impose les secrets au démarrage. Les e-mails sont écrits dans une file en base (`email_outbox`) dans la
transaction qui les décide et envoyés par le worker io (Brevo en prod, journaux ailleurs). Les jetons des liens
(confirmation 48 h, mot de passe 1 h, usage unique) sont des valeurs aléatoires dont seul le SHA-256 est en base. Les
limites de débit comptent des lignes `rate_hit` (par IP réelle derrière Caddy et Next, et par compte). Les pages
légales lisent l'identité de l'éditeur dans `config/legal.yaml` (route `GET /legal`).

**Technologies :** Python 3.12, FastAPI, SQLAlchemy/Alembic, PostgreSQL 16 (client 16 dans l'image), httpx (Brevo),
boto3 (R2, RustFS en local), paquet `stripe` (D3), Next.js 16 (sortie `standalone`), next-intl, Vitest, Playwright
Python, Docker Compose, Caddy 2, GitHub Actions + GHCR, ufw, fail2ban, unattended-upgrades.

**Spec :** `docs/superpowers/specs/2026-10-03-mise-en-ligne-design.md`

## Contraintes globales

- Branche `feat/mise-en-ligne`, tirée de `develop` **après la fusion de D1 (stockage objet) et de D3 (crédits,
  Stripe)**. Au 2026-10-03, D1 et D3 sont sur `feat/credits-stripe` et **pas encore dans `develop`** : fusion à faire
  avec l'accord de l'utilisateur (sinon, tirer `feat/mise-en-ligne` de `feat/credits-stripe`).
- Code réel de D1/D3 sur lequel s'appuie ce plan (relu le 2026-10-03, ne pas le recréer) :
  - `clipfactory.blobstore` : `_client(endpoint, region, key_id, secret)` (mis en cache), `_s3()`, `_bucket()`,
    `put_bytes`, `put_file`, `get_bytes`, `delete`, `delete_prefix`, `list_keys`, `ensure_bucket`, `set_cors`,
    `set_expiration`, `StorageUnavailable`, `StorageNotFound` ; `clipfactory.storage` : `video_prefix(id)`
    (`videos/<id>/`), `upload_key(user_id, upload_id)` (`uploads/<compte>/<id>`) ; serveur S3 local : RustFS, service
    Compose nommé `minio` (`http://minio:9000`), bucket de test `clipy-test`.
  - `clipfactory.billing` : `api` (instance de `StripeApi`, méthodes `_call`, `create_checkout`,
    `cancel_subscription` — **existe déjà**), `catalog`, `checkout_url(s, user, *, plan, pack)` (dictionnaire
    `params`, variable `loc`, fonction `_site()`), `subscription_of`, `cancel_for_deletion(s, user_id)` (**existe
    déjà**, utilisée par `DELETE /admin/users/{email}`), `construct`, `handle_event`, `BillingUnavailable`,
    `BillingError` ; `clipfactory.credits` : `lock_balance`, `reserve(s, user, video, minutes)`, `renew`,
    `upgrade(s, user_id, old, new, ref, *, remaining_s, period_s)`, `refund`.
  - Routes : `clipfactory/api/billing.py` (préfixe `/billing` : `GET ""`, `GET /balance`, `POST /checkout`,
    `POST /portal`, `GET /checkout-status`, `POST /webhook` avec la fonction interne `process`) ;
    `clipfactory/api/videos.py` (`POST /me/videos/probe`, `GET /me/profiles`, `POST /me/uploads`,
    `PUT /me/uploads/{id}/parts/{n}`, `POST /me/uploads/{id}/complete`, `POST /me/videos` — corps `url` ou
    `upload_id`, `profile`, `start_s`, `end_s`) ; `clipfactory/api/me.py` (`/me/videos` en lecture, `/landing`) ;
    `clipfactory/api/account.py` (`/me`, `/auth/password`, `/feedback`) ; `clipfactory/api/admin.py`.
  - Tests : `tests/conftest.py` (`engine`, `sf`, `session`, `store`, `data_dir`, `profile`, `video`) ;
    `tests/api/conftest.py` (`ORIGIN`, `admin_token`, `make_user(sf, email, password="motdepasse", username=None)`,
    `login`, `follow_signed`) ; `tests/stripe_fakes.py` (`FakeStripe` avec `calls` et `sessions`, fixture
    `fake_stripe`, et des **fonctions** `event(type_, obj, event_id=None, created=None)`, `signed(payload)`,
    `subscription`, `invoice`, `checkout_session`) ; `tests/test_billing.py` : aide `make_user(s, name="moi",
    locale="fr")`.
  - Site : `@/lib/billing` (`BillingError(code)`, messages `billing.errors.<code>`), `@/lib/videos`
    (`AddVideoError(code)`, messages `addVideo.errors.<code>` affichés par `AddVideoDialog`), `SETTINGS_TABS =
    ["profile", "security", "appearance", "billing"]`, `@/lib/session` (`User`, `Landing`, `fetchApi`,
    `ServiceUnavailable`), relais `/backend` par `rewrites` de `web/next.config.ts`.
  - Compose : service `stripe-cli` (profil `tools`), service `test` (`CF_ENV_FILE=""`, base `clip_test`, bucket
    `clipy-test`). **Tête Alembic au départ : `c4d8e2a6f1b9`** (vérifié : `ls clipfactory/migrations/versions`).
- Tout dans Docker : tests Python `docker compose run --rm test pytest …` ; site `docker compose run --rm web npm
  test` et `docker compose run --rm web npx tsc --noEmit` ; e2e `docker compose --profile tools run --rm e2e`.
  Après une modification Python, les conteneurs en marche ne la voient qu'après `docker compose restart api
  worker-io worker-gpu`. Après la tâche 9b (client PostgreSQL 16, `tzdata`) : `docker compose build api worker-io
  test minio-init` (une fois).
- **Un seul `pytest` à la fois** : tous les tests Python partagent la base `clip_test` (vidée avant chaque test), le
  bucket `clipy-test` (vidé par la fixture `store`) et les bases jetables `clip_migr_test`, `clip_backup_*` ; deux
  `pytest` simultanés s'effacent mutuellement. Les tâches qui lancent `pytest` s'exécutent donc **l'une après
  l'autre** (voir « Ordre et parallélisme »). Seules les tâches du site (Vitest, sans base) tournent en parallèle.
- Commits en français, conventional commits, messages courts, **aucune mention de Claude**, **jamais de `git push`
  ni de fusion sans l'accord explicite de l'utilisateur, à chaque fois**. Chaque tâche ne commite **que ses propres
  fichiers** (`git add <fichiers>` explicites, jamais `git add -A`) : des tâches tournent en parallèle dans le même
  dépôt ; si `.git/index.lock` existe, attendre quelques secondes et recommencer (ne jamais le supprimer).
- **Ne jamais lire, afficher ni modifier `.env`, `.env.staging`, `.env.prod`, `.env.gpu-prod`.** Aucun secret dans le
  dépôt : `.env.prod` n'existe que sur le VPS (modèle `.env.prod.example`, valeurs vides). Les tests n'appellent ni
  Brevo, ni Stripe, ni R2 (Brevo simulé, `FakeStripe`, RustFS local).
- Ne pas modifier le compte réel `elieshariate@outlook.fr` (pseudo slydux) ni ses données : tests et e2e utilisent
  des comptes jetables (`e2e-…@exemple.test`, `lh…`).
- Textes du site : toujours via next-intl, chaque clé dans `web/messages/fr.json` ET `web/messages/en.json` (toutes
  les clés de D4 sont ajoutées par la tâche 10 ; une tâche du site qui manque d'une clé s'arrête et le signale) ;
  couleurs uniquement par tokens (`text-ink`, `bg-warning`, `text-warning-ink`…) ; responsive 360 → 1440 px sans
  débordement horizontal ; liens internes par `@/i18n/navigation` ; `web/src/rules.test.ts` reste vert.
- Valeurs exactes (spec) : domaine `clipy.fr` (`www` redirigé), expéditeur `Clipy <no-reply@clipy.fr>`, bucket
  `clipy-prod` (fichiers) et `clipy-backups` (sauvegardes, 30 jours), images `ghcr.io/eliesi/clipy-api:<sha>` et
  `ghcr.io/eliesi/clipy-web:<sha>` (+ `latest` ; propriétaire GitHub `EliesI`, en minuscules dans GHCR), dossier
  `/srv/clipy` sur le VPS, SHA déployé dans `/srv/clipy/DEPLOYED`, lien de confirmation valable 48 h, lien de mot de
  passe 1 h à usage unique, « crédits bas » sous 10 % du quota du mois (une fois par période), alerte au-delà de
  5 tâches en échec définitif en une heure, fail2ban : 5 échecs en 10 min, webhook
  `https://clipy.fr/backend/billing/webhook`, message 403 `Confirme ton adresse e-mail` (code `email_unverified`),
  limites de débit : 429 `{"code": "rate_limited", "message": "Trop de tentatives, réessaie dans quelques minutes"}`
  avec `Retry-After` (objet et non texte : le site affiche les codes de `addVideo.errors` ; les écrans qui ne lisent
  que le statut 429 restent inchangés).

## Review Focus

1. **Liens à usage unique** : un lien de mot de passe réutilisé, expiré ou d'un autre usage (lien de confirmation
   présenté à la réinitialisation) est refusé, et une réinitialisation ferme toutes les sessions —
   `test_reset_token_single_use_and_closes_sessions` (tâche 5).
2. **IP réelle derrière Caddy puis Next** : la limite par IP compte le premier `X-Forwarded-For` seulement quand la
   connexion vient du réseau privé (Caddy/Next) ; un en-tête envoyé par un client direct est ignoré —
   `test_client_ip_trusts_forwarded_only_from_private_peers` (tâche 3), plus contrôle sur le VPS (tâche 22).
3. **Démarrage en prod sans secret** : chaque réglage manquant est nommé, aucune valeur n'apparaît dans l'erreur
   (journaux) — `test_prod_refuses_missing_secrets_without_leaking_values` (tâche 1).
4. **Suppression du compte** : refusée tant qu'une tâche tourne sur une vidéo du compte ; Stripe d'abord (en échec,
   rien n'est supprimé), puis fichiers, puis base ; les données et fichiers d'un autre compte restent intacts ; les
   coûts sont anonymisés — `test_delete_account_removes_only_own_data`, `test_delete_account_stripe_failure_keeps_everything`
   et `test_delete_account_refused_while_a_video_is_processing` (tâche 8).
5. **E-mails une seule fois** : « clips prêts » n'est pas renvoyé après un nouveau rendu ; « crédits bas » part une
   fois par période et de nouveau à la période suivante — `test_clips_ready_sent_once_even_after_rerender` et
   `test_low_credits_once_per_period` (tâche 6).

## Ordre et parallélisme

Partie A : tâches de code (agents, testées en local). Partie B : actions avec l'utilisateur (VPS, DNS, Brevo, R2,
Stripe, UptimeRobot) ; l'agent guide, l'utilisateur saisit lui-même les secrets.

Deux files tournent en même temps ; à l'intérieur de la file Python, **une seule tâche à la fois** (chaque tâche
Python lance `pytest`, qui partage la base `clip_test`, le bucket `clipy-test` et les bases jetables).

| File | Tâches, dans l'ordre |
|---|---|
| **Python (séquentielle)** | T1 (réglages) → T2 (base) → T7 (identité légale, case Checkout) → T3 (limites de débit) → T4 (e-mails) → T9a (`/health`) → T5 (confirmation, mot de passe oublié, CGU) → T6 (notifications, alertes) → T8 (suppression du compte) → T9b (sauvegardes) → T14 (images, compose.prod, Caddy) → T16 (scripts du VPS) → T15 (CI, sélection des tests) |
| **Site (parallèle à la file Python)** | T10 (textes, adresses, types) → puis T11 (pages légales) ‖ T12 (écrans d'authentification) ‖ T13 (paramètres, bandeau, noindex) en parallèle → point de synchronisation : `docker compose run --rm web npm test` et `npx tsc --noEmit` complets, verts |
| **Fin (séquentielle)** | T17 (e2e, matrice, Lighthouse ; après les deux files) → T18 (documentation, `tests/test_site_links.py`, `./scripts/test.sh --tout`) |
| **Utilisateur** | T20 (services externes) : à tout moment. T19 (identité légale) : questions à tout moment ; sa modification de `config/legal.yaml` et son `pytest` seulement **entre deux tâches de la file Python** (file en pause) ou après T15. Puis T21 → T22 après T18 ; T23 plus tard (Stripe réel). |

Règles de la file du site : les tâches T11, T12 et T13 touchent des fichiers disjoints ; pendant qu'elles tournent
ensemble, chacune ne lance que **ses** fichiers de test (`npm test -- <chemins>`) et ignore les erreurs de `tsc`
situées dans les fichiers des deux autres ; la suite complète et `tsc` passent au point de synchronisation. Aucune
tâche du site ne lance `pytest`. Les contrats d'API des tâches Python sont fixés dans ce plan : la file du site n'a pas
besoin d'attendre la file Python (seul le contrôle manuel `curl` de T11 suppose T7 faite).

## Écarts assumés par rapport à la spec

- **Webhook Stripe** : Caddy envoie `/backend/billing/webhook` directement à l'API (corps intact pour la signature,
  sans le tampon du relais de Next) ; tout le reste de `/backend/*` passe par le site comme prévu.
- **Secrets requis en prod** : en plus de la liste de la spec, `CF_ADMIN_EMAIL` (alertes), les clés de sauvegarde
  (`CF_BACKUP_*`) et `CF_BRAIN_BACKEND=anthropic_api` + `ANTHROPIC_API_KEY` (l'abonnement Claude est réservé à
  l'usage personnel).
- **Limites de débit hors prod** : les seaux par IP ne limitent pas les adresses privées (réseau Docker : e2e,
  Lighthouse) ; en prod, tout est compté.
- **Pied de page légal** : présent partout sauf dans l'éditeur plein écran (il occupe toute la hauteur).
- **Médiation** : la section des CGV n'apparaît qu'une fois le médiateur renseigné (tâche 19) ; l'identité de
  l'éditeur, relevée sur société.com, est à valider par l'utilisateur.
- **Vidéos déjà finies** : la migration les marque « notifiées » (pas d'e-mail « clips prêts » au prochain rendu).
- **Worker GPU** : jusqu'à D2, pont provisoire facultatif (tunnel SSH vers PostgreSQL publié sur la boucle locale du
  VPS, `deploy/compose.tunnel.yaml`) pour vérifier le parcours complet en prod.
- **Suppression du compte refusée pendant un traitement** (409 `videos_processing`) : une tâche en cours écrirait
  des fichiers dans `videos/<id>/` après la suppression, fichiers que plus rien ne nettoierait.
- **Limite aussi sur le début d'un envoi de fichier** (`POST /me/uploads`, 30/h par compte) : chaque appel ouvre un
  envoi en plusieurs parties dans le stockage.
- **Routes d'administration fermées depuis Internet** : Caddy répond 404 sur `/backend/admin*` et `/backend/tasks*`
  (la ligne de commande passe par `docker compose exec api clip …`, sur le VPS).
- **DNS sans enregistrement AAAA** tant que Docker n'a pas l'IPv6 : les visiteurs IPv6 passeraient par le relais de
  Docker et arriveraient tous avec la même adresse privée, donc le même compteur de limites.

---

# Partie A — tâches de code

### Tâche 1 : réglages par environnement (`CF_ENV`), secrets exigés en prod, cookie Secure

**Dépend de :** rien (1ʳᵉ tâche de la file Python). **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Modifier : `clipfactory/settings.py`, `clipfactory/api/app.py`, `clipfactory/api/auth.py`, `.env.example`,
  `tests/test_settings.py`

**Interfaces :**
- Produit (`clipfactory.settings`) : `Settings.env: Literal["local", "staging", "prod"] = "local"`,
  `brevo_api_key = ""`, `mail_from = "no-reply@clipy.fr"`, `mail_from_name = "Clipy"`, `admin_email = ""`,
  `backup_bucket = "clipy-backups"`, `backup_access_key_id = ""`, `backup_secret_access_key = ""`,
  `backup_retention_days = 30`, `backup_hour = 3` ; propriété `secure_cookie` ; méthode
  `production_problems() -> list[str]` ; exception `MissingProductionSettings(problems)` ; `get_settings()` la lève
  en prod si un réglage requis manque.
- Produit (`clipfactory.api.app`) : `lifespan` qui appelle `get_settings()` au démarrage.

- [ ] **Étape 1 : tests (ils échouent)** — à la fin de `tests/test_settings.py` :

```python
import pytest

from clipfactory.settings import MissingProductionSettings

PROD = {
    "CF_ENV": "prod",
    "CF_ADMIN_TOKEN": "a" * 40,
    "CF_STRIPE_SECRET_KEY": "sk_test_SECRETVALUE1",
    "CF_STRIPE_WEBHOOK_SECRET": "whsec_SECRETVALUE2",
    "CF_BREVO_API_KEY": "xkeysib-SECRETVALUE3",
    "CF_ADMIN_EMAIL": "admin@clipy.fr",
    "CF_SITE_URL": "https://clipy.fr",
    "CF_ALLOWED_ORIGINS": "https://clipy.fr",
    "CF_S3_ENDPOINT": "https://compte.eu.r2.cloudflarestorage.com",
    "CF_S3_PUBLIC_ENDPOINT": "https://compte.eu.r2.cloudflarestorage.com",
    "CF_S3_ACCESS_KEY_ID": "r2-id",
    "CF_S3_SECRET_ACCESS_KEY": "SECRETVALUE4",
    "CF_BACKUP_ACCESS_KEY_ID": "r2-backup-id",
    "CF_BACKUP_SECRET_ACCESS_KEY": "SECRETVALUE5",
    "CF_BRAIN_BACKEND": "anthropic_api",
    "ANTHROPIC_API_KEY": "sk-ant-SECRETVALUE6",
}


@pytest.fixture
def prod_env(monkeypatch):
    for k, v in PROD.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("CF_ENV_FILE", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_env_defaults_and_secure_cookie(monkeypatch):
    for k in ("CF_ENV", "CF_COOKIE_SECURE"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.env == "local" and s.secure_cookie is False and s.production_problems() == []
    assert (s.backup_bucket, s.backup_retention_days, s.backup_hour) == ("clipy-backups", 30, 3)
    assert (s.mail_from, s.mail_from_name, s.brevo_api_key, s.admin_email) == ("no-reply@clipy.fr", "Clipy", "", "")
    assert Settings(_env_file=None, cookie_secure=True).secure_cookie is True


def test_prod_with_every_secret_starts(prod_env):
    s = get_settings()
    assert s.env == "prod" and s.secure_cookie is True and s.production_problems() == []


@pytest.mark.parametrize("missing, named", [
    ("CF_ADMIN_TOKEN", "CF_ADMIN_TOKEN"),
    ("CF_STRIPE_SECRET_KEY", "CF_STRIPE_SECRET_KEY"),
    ("CF_STRIPE_WEBHOOK_SECRET", "CF_STRIPE_WEBHOOK_SECRET"),
    ("CF_BREVO_API_KEY", "CF_BREVO_API_KEY"),
    ("CF_ADMIN_EMAIL", "CF_ADMIN_EMAIL"),
    ("CF_SITE_URL", "CF_SITE_URL"),
    ("CF_S3_ACCESS_KEY_ID", "CF_S3_ACCESS_KEY_ID"),
    ("CF_S3_PUBLIC_ENDPOINT", "CF_S3_PUBLIC_ENDPOINT"),
    ("CF_BACKUP_SECRET_ACCESS_KEY", "CF_BACKUP_SECRET_ACCESS_KEY"),
    ("ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"),
])
def test_prod_refuses_missing_secrets_without_leaking_values(prod_env, monkeypatch, missing, named):
    monkeypatch.delenv(missing)
    get_settings.cache_clear()
    with pytest.raises(MissingProductionSettings) as e:
        get_settings()
    message = str(e.value)
    assert named in message
    assert "SECRETVALUE" not in message and "a" * 40 not in message   # noms seulement, jamais les valeurs


def test_prod_site_url_must_be_an_allowed_origin(prod_env, monkeypatch):
    monkeypatch.setenv("CF_ALLOWED_ORIGINS", "https://autre.fr")
    get_settings.cache_clear()
    with pytest.raises(MissingProductionSettings, match="CF_ALLOWED_ORIGINS"):
        get_settings()


def test_api_refuses_to_start_in_prod_without_secrets(monkeypatch):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app
    monkeypatch.setenv("CF_ENV", "prod")
    monkeypatch.setenv("CF_ENV_FILE", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(MissingProductionSettings):
            with TestClient(app):
                pass
    finally:
        get_settings.cache_clear()
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_settings.py` — attendu : `ImportError` sur
`MissingProductionSettings`.

- [ ] **Étape 3 : code** — dans `clipfactory/settings.py` :

1. Après le bloc Stripe de D3 (après `gpu_eur_per_hour`), ajouter :

```python

    # environnement (spec D4 §2) : local (PC), staging (plus tard), prod (VPS). En prod : cookie Secure, e-mails par
    # Brevo, démarrage refusé si un réglage requis manque (production_problems)
    env: Literal["local", "staging", "prod"] = "local"
    brevo_api_key: str = ""                  # API transactionnelle Brevo (prod) ; ailleurs, e-mails dans les journaux
    mail_from: str = "no-reply@clipy.fr"
    mail_from_name: str = "Clipy"
    admin_email: str = ""                    # alertes : tâches en échec, webhook Stripe, sauvegarde échouée
    # sauvegardes de la base : bucket à part, clé dédiée (vides en local : identifiants du stockage principal)
    backup_bucket: str = "clipy-backups"
    backup_access_key_id: str = ""
    backup_secret_access_key: str = ""
    backup_retention_days: int = 30
    backup_hour: int = 3                     # heure de Paris de la sauvegarde nocturne
```

2. Après la propriété `origins`, ajouter :

```python

    @property
    def secure_cookie(self) -> bool:
        """Cookie de session réservé au HTTPS : toujours en prod, ailleurs selon CF_COOKIE_SECURE."""
        return self.cookie_secure or self.env == "prod"

    def production_problems(self) -> list[str]:
        """Réglages requis en prod absents ou invalides : noms seulement, jamais les valeurs (elles finiraient dans
        les journaux). Vide hors prod."""
        if self.env != "prod":
            return []
        bad: list[str] = []
        if len(self.admin_token) < 32:
            bad.append("CF_ADMIN_TOKEN (32 caractères minimum)")
        if not self.stripe_secret_key.startswith(("sk_live_", "sk_test_", "rk_live_", "rk_test_")):
            bad.append("CF_STRIPE_SECRET_KEY")
        if not self.stripe_webhook_secret.startswith("whsec_"):
            bad.append("CF_STRIPE_WEBHOOK_SECRET")
        if not self.brevo_api_key:
            bad.append("CF_BREVO_API_KEY")
        if "@" not in self.admin_email:
            bad.append("CF_ADMIN_EMAIL")
        site = self.site_url.rstrip("/")
        if not site.startswith("https://"):
            bad.append("CF_SITE_URL (https://…)")
        elif site not in self.origins:
            bad.append("CF_ALLOWED_ORIGINS (doit contenir CF_SITE_URL)")
        if (not self.s3_endpoint.startswith("https://") or self.s3_access_key_id in ("", "clipy")
                or self.s3_secret_access_key in ("", "clipy-dev-secret")):
            bad.append("CF_S3_ENDPOINT / CF_S3_ACCESS_KEY_ID / CF_S3_SECRET_ACCESS_KEY (clé R2 de clipy-prod)")
        if not self.s3_public_endpoint.startswith("https://"):
            bad.append("CF_S3_PUBLIC_ENDPOINT (https://…)")
        if not (self.backup_access_key_id and self.backup_secret_access_key):
            bad.append("CF_BACKUP_ACCESS_KEY_ID / CF_BACKUP_SECRET_ACCESS_KEY (clé R2 de clipy-backups)")
        # l'abonnement Claude (claude_code) est réservé à l'usage personnel : en prod, l'API Anthropic
        if self.brain_backend != "anthropic_api" or not os.environ.get("ANTHROPIC_API_KEY"):
            bad.append("CF_BRAIN_BACKEND=anthropic_api et ANTHROPIC_API_KEY")
        return bad
```

3. Remplacer la fin du fichier (`get_settings`) par :

```python
class MissingProductionSettings(RuntimeError):
    """CF_ENV=prod sans un réglage requis : le service refuse de démarrer (le message ne contient que des noms)."""

    def __init__(self, problems: list[str]):
        super().__init__("CF_ENV=prod : réglages manquants ou invalides (voir .env.prod.example) : "
                         + ", ".join(problems))
        self.problems = problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    problems = settings.production_problems()
    if problems:
        raise MissingProductionSettings(problems)
    return settings
```

`clipfactory/api/app.py` : remplacer `app = FastAPI(title="Usine à clips")` par

```python
@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_settings()   # en prod : refus de démarrer si un réglage requis manque (MissingProductionSettings)
    yield


app = FastAPI(title="Usine à clips", lifespan=lifespan)
```

et ajouter `from contextlib import asynccontextmanager` aux imports.

`clipfactory/api/auth.py`, dans `_set_cookie` : `secure=get_settings().cookie_secure` devient
`secure=get_settings().secure_cookie`.

`.env.example` : à la fin, ajouter

```
# Environnement : local (PC) ou prod (VPS, voir .env.prod.example) ; hors prod, les e-mails sont écrits dans les
# journaux de worker-io et de l'api (aucun envoi)
CF_ENV=local
# Adresse qui reçoit les alertes (tâches en échec, webhook Stripe, sauvegarde) ; vide en local
CF_ADMIN_EMAIL=
```

- [ ] **Étape 4 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_settings.py tests/api/test_auth.py` — attendu : tout passe.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/settings.py clipfactory/api/app.py clipfactory/api/auth.py .env.example tests/test_settings.py
git commit -m "feat(config): environnement prod et secrets exigés au démarrage"
```

---

### Tâche 2 : base — jetons des liens, file d'e-mails, limites de débit, consentements

**Dépend de :** T1. **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/migrations/versions/d6f1a3c8e2b7_mise_en_ligne.py`
- Modifier : `clipfactory/db/models.py`, `tests/db/test_migrations.py`, `tests/db/test_models.py`

**Interfaces :**
- Produit (`clipfactory.db.models`) : `AppUser.email_verified_at`, `AppUser.terms_accepted_at`,
  `AppUser.terms_version`, `AppUser.notify_clips_ready` (défaut vrai), `Video.notified_at`,
  `Subscription.low_credits_period_end` ; tables `EmailToken` (`email_token`), `EmailOutbox` (`email_outbox`),
  `RateHit` (`rate_hit`). Migration `d6f1a3c8e2b7` (`down_revision = 'c4d8e2a6f1b9'`) : comptes existants marqués
  confirmés, vidéos déjà finies marquées « notifiées ».

- [ ] **Étape 1 : tests (ils échouent)**

`tests/db/test_models.py`, ajouter (imports en tête s'ils manquent) :

```python
from datetime import datetime, timedelta, timezone

from clipfactory.db.models import EmailOutbox, EmailToken, RateHit


def test_new_account_columns_defaults(session):
    u = AppUser(email="neuf@ex.fr", password_hash="x", username="neuf")
    session.add(u)
    session.flush()
    session.refresh(u)
    assert u.email_verified_at is None and u.terms_accepted_at is None and u.terms_version is None
    assert u.notify_clips_ready is True


def test_email_token_hash_unique_and_cascade(session):
    u = AppUser(email="jeton@ex.fr", password_hash="x", username="jeton")
    session.add(u)
    session.flush()
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    session.add(EmailToken(user_id=u.id, purpose="verify", token_hash="h" * 64, expires_at=later))
    session.flush()
    session.add(EmailToken(user_id=u.id, purpose="reset", token_hash="h" * 64, expires_at=later))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    u = AppUser(email="jeton@ex.fr", password_hash="x", username="jeton")
    session.add(u)
    session.flush()
    session.add(EmailToken(user_id=u.id, purpose="verify", token_hash="k" * 64, expires_at=later))
    session.add(EmailOutbox(to_email=u.email, template="verify_email", locale="fr", context={"link": "x"}))
    session.add(RateHit(bucket="signup_ip", key="203.0.113.7"))
    session.flush()
    session.delete(u)
    session.flush()
    assert session.query(EmailToken).count() == 0
    assert session.query(EmailOutbox).count() == 1 and session.query(RateHit).count() == 1   # sans lien au compte
    row = session.query(EmailOutbox).one()
    assert row.attempts == 0 and row.sent_at is None and row.context == {"link": "x"}
```

`tests/db/test_migrations.py`, ajouter :

```python
def test_existing_accounts_are_verified_and_finished_videos_notified(scratch_url):
    assert alembic(scratch_url, "upgrade", "c4d8e2a6f1b9").returncode == 0
    _sql(scratch_url, "INSERT INTO template (id, name, config) VALUES (1, 'classic', '{}')")
    _sql(scratch_url, "INSERT INTO profile (id, name, template_id, platforms, rules) VALUES (1, 'default', 1, '{}', '{}')")
    _sql(scratch_url, "INSERT INTO app_user (id, email, password_hash, locale, username, created_at) VALUES "
                      "(1, 'a@ex.fr', 'x', 'fr', 'aaa', '2026-01-02T03:04:05+00')")
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, owner_id, created_at) VALUES "
                      "(1, 1, 'done', 1, now()), (2, 1, 'processing', 1, now())")
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    row = _sql(scratch_url, "SELECT email_verified_at = created_at, notify_clips_ready, terms_accepted_at "
                            "FROM app_user")[0]
    assert row == (True, True, None)
    notified = _sql(scratch_url, "SELECT id, notified_at IS NOT NULL FROM video ORDER BY id")
    assert notified == [(1, True), (2, False)]     # une vidéo finie avant D4 n'enverra pas « clips prêts »
    down = alembic(scratch_url, "downgrade", "c4d8e2a6f1b9")
    assert down.returncode == 0, down.stderr
    cols = {r[0] for r in _sql(scratch_url, "SELECT column_name FROM information_schema.columns "
                                            "WHERE table_name = 'app_user'")}
    assert "email_verified_at" not in cols and "notify_clips_ready" not in cols
```

Si un test existant fait `downgrade -1` en partant de la tête (D1/D3), remplacer `-1` par la révision visée
explicite (`a7d3b1c9e5f2`, `b8e4d2f6a9c1`…) : la tête n'est plus la même.

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/db` — attendu : `ImportError` sur `EmailOutbox`, migration inconnue.

- [ ] **Étape 3 : modèles** — dans `clipfactory/db/models.py` :

`AppUser`, après `display_name` :

```python
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # None : adresse à confirmer
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # CGU/CGV acceptées (inscription)
    terms_version: Mapped[str | None] = mapped_column(String(20))                         # version de config/legal.yaml
    notify_clips_ready: Mapped[bool] = mapped_column(default=True, server_default="true")  # e-mail « clips prêts »
```

`Video`, après `source_expired_at` :

```python
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # « clips prêts » traité (une fois)
```

`Subscription` (D3), après `cancel_at_period_end` :

```python
    low_credits_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # « crédits bas » envoyé
```

Après `LoginAttempt`, ajouter :

```python
class EmailToken(Base):
    """Jeton d'un lien envoyé par e-mail (confirmation d'adresse, mot de passe oublié) : seul son SHA-256 est gardé."""
    __tablename__ = "email_token"
    __table_args__ = (Index("ix_email_token_user_purpose", "user_id", "purpose"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(10))                 # verify | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now_col()
    user: Mapped[AppUser] = relationship()


class EmailOutbox(Base):
    """E-mail à envoyer, écrit dans la transaction qui le décide ; envoyé par le worker io (clipfactory/mailer.py)."""
    __tablename__ = "email_outbox"
    __table_args__ = (Index("ix_email_outbox_pending", "sent_at", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    to_email: Mapped[str] = mapped_column(Text)
    template: Mapped[str] = mapped_column(String(40))
    locale: Mapped[str] = mapped_column(String(2))
    context: Mapped[dict[str, Any]] = mapped_column(default=dict)    # vidé après un envoi réel (liens secrets)
    created_at: Mapped[datetime] = _now_col()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)


class RateHit(Base):
    """Une action comptée par une limite de débit (clipfactory/ratelimit.py) ; purgée après un jour."""
    __tablename__ = "rate_hit"
    __table_args__ = (Index("ix_rate_hit_bucket_key_at", "bucket", "key", "at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bucket: Mapped[str] = mapped_column(String(30))
    key: Mapped[str] = mapped_column(Text)                           # adresse IP, « u<id> » ou e-mail
    at: Mapped[datetime] = _now_col()
```

- [ ] **Étape 4 : migration** — `clipfactory/migrations/versions/d6f1a3c8e2b7_mise_en_ligne.py` :

```python
"""mise en ligne : confirmation d'adresse, consentements, file d'e-mails, limites de débit

Revision ID: d6f1a3c8e2b7
Revises: c4d8e2a6f1b9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'd6f1a3c8e2b7'
down_revision = 'c4d8e2a6f1b9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('email_verified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('app_user', sa.Column('terms_accepted_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('app_user', sa.Column('terms_version', sa.String(length=20), nullable=True))
    op.add_column('app_user', sa.Column('notify_clips_ready', sa.Boolean(), server_default='true', nullable=False))
    # comptes créés avant D4 (l'utilisateur, testeurs de la bêta) : adresse considérée comme confirmée
    op.execute("UPDATE app_user SET email_verified_at = created_at")
    op.add_column('video', sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True))
    # vidéos déjà finies : pas d'e-mail « clips prêts » au prochain rendu
    op.execute("UPDATE video SET notified_at = now() WHERE state IN ('done', 'no_clips', 'failed', 'duplicate')")
    op.add_column('subscription', sa.Column('low_credits_period_end', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'email_token',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('purpose', sa.String(length=10), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_index('ix_email_token_user_purpose', 'email_token', ['user_id', 'purpose'])
    op.create_table(
        'email_outbox',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('to_email', sa.Text(), nullable=False),
        sa.Column('template', sa.String(length=40), nullable=False),
        sa.Column('locale', sa.String(length=2), nullable=False),
        sa.Column('context', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_email_outbox_pending', 'email_outbox', ['sent_at', 'id'])
    op.create_table(
        'rate_hit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('bucket', sa.String(length=30), nullable=False),
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_rate_hit_bucket_key_at', 'rate_hit', ['bucket', 'key', 'at'])


def downgrade() -> None:
    op.drop_index('ix_rate_hit_bucket_key_at', table_name='rate_hit')
    op.drop_table('rate_hit')
    op.drop_index('ix_email_outbox_pending', table_name='email_outbox')
    op.drop_table('email_outbox')
    op.drop_index('ix_email_token_user_purpose', table_name='email_token')
    op.drop_table('email_token')
    op.drop_column('subscription', 'low_credits_period_end')
    op.drop_column('video', 'notified_at')
    op.drop_column('app_user', 'notify_clips_ready')
    op.drop_column('app_user', 'terms_version')
    op.drop_column('app_user', 'terms_accepted_at')
    op.drop_column('app_user', 'email_verified_at')
```

Si `alembic check` (test `test_migrations_match_models`) signale un écart, aligner le **modèle** sur la migration
(noms d'index, défauts serveur), jamais l'inverse.

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/db` — attendu : tout passe.

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/db/models.py clipfactory/migrations/versions/d6f1a3c8e2b7_mise_en_ligne.py \
  tests/db/test_migrations.py tests/db/test_models.py
git commit -m "feat(base): jetons des liens, file d'e-mails et limites de débit"
```

---
### Tâche 3 : limites de débit (`clipfactory/ratelimit.py`) et compteurs séparés

**Dépend de :** T1, T2, T7 (ordre de la file). **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/ratelimit.py`, `tests/test_ratelimit.py`, `tests/api/test_rate_limits.py`
- Modifier : `clipfactory/api/auth.py`, `clipfactory/api/account.py`, `clipfactory/api/videos.py` (D3 :
  `POST /me/videos`, `POST /me/videos/probe`, `POST /me/uploads`), `tests/api/test_account.py`

**Interfaces :**
- Produit (`clipfactory.ratelimit`) : `MESSAGE`, `Limit(max, window)`, `LIMITS: dict[str, Limit]`,
  `client_ip(request) -> str`, `over(s, bucket, key) -> bool`, `record(s, bucket, key)`, `clear(s, bucket, key)`,
  `enforce(s, bucket, key)` (compte, valide, lève 429), `too_many(bucket) -> HTTPException` (détail
  `{"code": "rate_limited", "message": MESSAGE}`, en-tête `Retry-After`), `purge(s) -> int`, `_is_prod() -> bool`
  (remplaçable dans les tests).
- Seaux : `signup_ip` 5/h, `login_ip` 30/15 min, `forgot_ip` 5/h, `forgot_email` 3/h, `reset_ip` 10/h,
  `verify_ip` 20/h, `resend_user` 3/h, `feedback_user` 10/h, `username_ip` 60/min, `video_user` 30/h,
  `video_ip` 60/h, `probe_user` 60/h, `upload_user` 30/h (début d'un envoi de fichier), `password_change_user`
  5 échecs/15 min, `account_delete_user` 5 échecs/15 min.
  Hors prod, les seaux `*_ip` ne limitent pas les adresses privées (réseau Docker : e2e, Lighthouse).

- [ ] **Étape 1 : tests du module (ils échouent)** — `tests/test_ratelimit.py` :

```python
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from clipfactory import ratelimit
from clipfactory.db.models import RateHit


def req(peer: str, xff: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": (peer, 1234)})


def test_client_ip_trusts_forwarded_only_from_private_peers():
    # Caddy (réseau Docker) → Next → API : le premier X-Forwarded-For est le client réel
    assert ratelimit.client_ip(req("172.18.0.5", "203.0.113.7, 172.18.0.3")) == "203.0.113.7"
    # client direct (adresse publique) : son en-tête est ignoré, il ne choisit pas son compteur
    assert ratelimit.client_ip(req("203.0.113.9", "1.2.3.4")) == "203.0.113.9"
    assert ratelimit.client_ip(req("172.18.0.5", "pas-une-ip")) == "172.18.0.5"
    assert ratelimit.client_ip(req("127.0.0.1")) == "127.0.0.1"
    assert ratelimit.client_ip(req("172.18.0.5", " 2001:db8::1 ")) == "2001:db8::1"


def test_window_retry_after_and_separate_buckets(session):
    for _ in range(5):
        ratelimit.enforce(session, "signup_ip", "203.0.113.7")
    with pytest.raises(HTTPException) as e:
        ratelimit.enforce(session, "signup_ip", "203.0.113.7")
    assert e.value.status_code == 429
    assert e.value.detail == {"code": "rate_limited", "message": ratelimit.MESSAGE}
    assert e.value.headers == {"Retry-After": "3600"}
    ratelimit.enforce(session, "signup_ip", "203.0.113.8")       # autre adresse
    ratelimit.enforce(session, "login_ip", "203.0.113.7")        # autre compteur
    session.query(RateHit).filter_by(bucket="signup_ip").update(
        {RateHit.at: datetime.now(timezone.utc) - timedelta(hours=2)})
    session.commit()
    ratelimit.enforce(session, "signup_ip", "203.0.113.7")       # hors fenêtre : de nouveau permis


def test_record_over_and_clear(session):
    for _ in range(5):
        assert not ratelimit.over(session, "password_change_user", "u1")
        ratelimit.record(session, "password_change_user", "u1")
    assert ratelimit.over(session, "password_change_user", "u1")
    ratelimit.clear(session, "password_change_user", "u1")
    assert not ratelimit.over(session, "password_change_user", "u1")


def test_private_addresses_exempt_outside_prod_only(session, monkeypatch):
    for _ in range(10):
        ratelimit.enforce(session, "signup_ip", "172.18.0.9")    # local : réseau Docker non limité
    monkeypatch.setattr(ratelimit, "_is_prod", lambda: True)
    with pytest.raises(HTTPException):
        ratelimit.enforce(session, "signup_ip", "172.18.0.9")
    monkeypatch.setattr(ratelimit, "_is_prod", lambda: False)
    for _ in range(10):                                          # les seaux par compte ne sont jamais exemptés
        ratelimit.record(session, "feedback_user", "172.18.0.9")
    assert ratelimit.over(session, "feedback_user", "172.18.0.9")


def test_purge_keeps_one_day(session):
    session.add_all([RateHit(bucket="signup_ip", key="a", at=datetime.now(timezone.utc) - timedelta(days=2)),
                     RateHit(bucket="signup_ip", key="b")])
    session.commit()
    assert ratelimit.purge(session) == 1
    assert [h.key for h in session.query(RateHit)] == ["b"]
```

- [ ] **Étape 2 : tests des routes (ils échouent)** — `tests/api/test_rate_limits.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from tests.api.conftest import ORIGIN, login, make_user


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})     # pair « testclient » : jamais exempté
    app.dependency_overrides.clear()


def test_username_available_limited(client):
    for _ in range(60):
        assert client.get("/auth/username-available", params={"username": "libre"}).status_code == 200
    assert client.get("/auth/username-available", params={"username": "libre"}).status_code == 429


def test_signup_limited_per_ip(client):
    # accept_terms : ignoré tant que la tâche 5 n'est pas faite (champ inconnu), exigé ensuite
    for i in range(5):
        r = client.post("/auth/signup", json={"email": f"n{i}@ex.fr", "password": "motdepasse",
                                              "username": f"nouveau{i}", "accept_terms": True})
        assert r.status_code == 201, r.text
        client.cookies.clear()
    r = client.post("/auth/signup", json={"email": "n9@ex.fr", "password": "motdepasse", "username": "nouveau9",
                                          "accept_terms": True})
    assert r.status_code == 429 and r.headers["retry-after"] == "3600"
    assert r.json()["detail"]["code"] == "rate_limited"


def test_login_limited_per_ip(client):
    for i in range(30):   # e-mails différents : la limite par e-mail (10 échecs) ne joue pas
        assert client.post("/auth/login", json={"email": f"x{i}@ex.fr", "password": "mauvais!!"}).status_code == 401
    assert client.post("/auth/login", json={"email": "y@ex.fr", "password": "mauvais!!"}).status_code == 429


def test_feedback_limited_per_account(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    body = {"kind": "idea", "message": "Une idée assez longue", "page": "/fr/app"}
    for _ in range(10):
        assert client.post("/feedback", json=body).status_code == 201
    assert client.post("/feedback", json=body).status_code == 429


def test_login_and_password_change_counters_are_separate(client, sf):
    make_user(sf, "moi@ex.fr")
    for _ in range(10):   # 10 échecs de connexion sur cet e-mail : la connexion est bloquée…
        client.post("/auth/login", json={"email": "moi@ex.fr", "password": "mauvais!!"})
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "motdepasse"}).status_code == 429
    make_user(sf, "autre@ex.fr")
    login(client, "autre@ex.fr")
    for _ in range(5):    # …mais 5 mauvais mots de passe actuels ne bloquent que le changement de mot de passe
        r = client.post("/auth/password", json={"current_password": "mauvais!!", "new_password": "nouveaumdp"})
        assert r.status_code == 400
    r = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"})
    assert r.status_code == 429
    client.cookies.clear()
    assert client.post("/auth/login", json={"email": "autre@ex.fr", "password": "motdepasse"}).status_code == 200


def test_add_video_limited_per_account(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    body = {"url": "https://www.youtube.com/watch?v=abcdefghijk", "profile": "profil-inconnu"}
    for _ in range(30):   # refusé pour une autre raison (profil inconnu, 422), mais compté
        assert client.post("/me/videos", json=body).status_code != 429
    assert client.post("/me/videos", json=body).status_code == 429


def test_upload_start_limited_per_account(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    body = {"filename": "notes.txt", "size": 10}
    for _ in range(30):   # format refusé (415), mais compté : rien n'est ouvert dans le stockage
        assert client.post("/me/uploads", json=body).status_code == 415
    assert client.post("/me/uploads", json=body).status_code == 429
```

Dans `tests/api/test_account.py`, `test_password_attempts_are_limited` : remplacer toute référence à
`LoginAttempt` par la table `RateHit` (seau `password_change_user`) ; la limite est désormais de 5 échecs (le 6ᵉ
essai répond 429).

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_ratelimit.py tests/api/test_rate_limits.py` — attendu :
`ImportError` sur `clipfactory.ratelimit`.

- [ ] **Étape 4 : code** — `clipfactory/ratelimit.py` :

```python
"""Limites de débit en base (spec D4 §6) : compteurs par adresse IP et par compte sur une fenêtre glissante ;
au-delà, 429 avec Retry-After. Une ligne `rate_hit` par action comptée, purgée après un jour.

L'adresse IP réelle : derrière Caddy puis le relais /backend de Next, la connexion vient du réseau privé de Docker et
le client est le premier `X-Forwarded-For` (Caddy remplace celui qu'envoie le client). Une connexion directe depuis
une adresse publique garde son adresse : son en-tête est ignoré. Hors prod, les seaux par IP ne limitent pas les
adresses privées (navigateurs des tests de bout en bout, Lighthouse)."""
import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import RateHit
from clipfactory.settings import get_settings

MESSAGE = "Trop de tentatives, réessaie dans quelques minutes"


@dataclass(frozen=True)
class Limit:
    max: int
    window: timedelta


_H, _M = timedelta(hours=1), timedelta(minutes=1)
LIMITS: dict[str, Limit] = {
    "signup_ip": Limit(5, _H),
    "login_ip": Limit(30, 15 * _M),
    "forgot_ip": Limit(5, _H),
    "forgot_email": Limit(3, _H),
    "reset_ip": Limit(10, _H),
    "verify_ip": Limit(20, _H),
    "resend_user": Limit(3, _H),
    "feedback_user": Limit(10, _H),
    "username_ip": Limit(60, _M),
    "video_user": Limit(30, _H),
    "video_ip": Limit(60, _H),
    "probe_user": Limit(60, _H),
    "upload_user": Limit(30, _H),                 # début d'un envoi de fichier (POST /me/uploads)
    "password_change_user": Limit(5, 15 * _M),    # échecs seulement (record à chaque mauvais mot de passe)
    "account_delete_user": Limit(5, 15 * _M),     # idem
}


def _is_prod() -> bool:
    return get_settings().env == "prod"


def _private(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    if _private(peer):
        first = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if first:
            try:
                return str(ipaddress.ip_address(first))
            except ValueError:
                pass
    return peer or "inconnue"


def _exempt(bucket: str, key: str) -> bool:
    return bucket.endswith("_ip") and not _is_prod() and _private(key)


def over(s: Session, bucket: str, key: str) -> bool:
    limit = LIMITS[bucket]
    if _exempt(bucket, key):
        return False
    since = datetime.now(timezone.utc) - limit.window
    n = s.scalar(select(func.count()).select_from(RateHit)
                 .where(RateHit.bucket == bucket, RateHit.key == key, RateHit.at > since))
    return n >= limit.max


def record(s: Session, bucket: str, key: str) -> None:
    s.add(RateHit(bucket=bucket, key=key))
    s.flush()


def clear(s: Session, bucket: str, key: str) -> None:
    s.execute(delete(RateHit).where(RateHit.bucket == bucket, RateHit.key == key))


def too_many(bucket: str) -> HTTPException:
    seconds = int(LIMITS[bucket].window.total_seconds())
    return HTTPException(429, {"code": "rate_limited", "message": MESSAGE}, headers={"Retry-After": str(seconds)})


def enforce(s: Session, bucket: str, key: str) -> None:
    """À appeler en tête de route : refuse au-delà de la limite, sinon compte l'action et valide tout de suite (une
    erreur levée ensuite par la route n'efface pas le comptage)."""
    if over(s, bucket, key):
        raise too_many(bucket)
    record(s, bucket, key)
    s.commit()


def purge(s: Session, older_than: timedelta = timedelta(days=1)) -> int:
    cutoff = datetime.now(timezone.utc) - older_than
    return s.execute(delete(RateHit).where(RateHit.at < cutoff)).rowcount
```

`clipfactory/api/auth.py` :
- imports : `from fastapi import APIRouter, HTTPException, Request, Response` (déjà) et `from clipfactory import
  ratelimit` ;
- `username_available(username: str, request: Request, s: SessionDep)` : première ligne
  `ratelimit.enforce(s, "username_ip", ratelimit.client_ip(request))` ;
- `signup(body: SignupIn, request: Request, s: SessionDep, response: Response)` : première ligne
  `ratelimit.enforce(s, "signup_ip", ratelimit.client_ip(request))` ;
- `login(body: Credentials, request: Request, s: SessionDep, response: Response)` : première ligne
  `ratelimit.enforce(s, "login_ip", ratelimit.client_ip(request))` (la limite par e-mail existante reste).

`clipfactory/api/account.py` :
- `from clipfactory import ratelimit` ; retirer `clear_failures`, `record_failure`, `too_many_attempts` des imports
  de `clipfactory.accounts` s'ils ne servent plus ;
- `change_password`, remplacer le corps entre `user = current_user(request, s)` et
  `user.password_hash = hash_password(body.new_password)` par :

```python
    key = f"u{user.id}"
    if ratelimit.over(s, "password_change_user", key):
        raise ratelimit.too_many("password_change_user")
    if not verify_password(user.password_hash, body.current_password):
        ratelimit.record(s, "password_change_user", key)
        s.commit()
        # 400 et non 401 : le site renvoie vers la connexion sur tout 401
        raise HTTPException(400, "Mot de passe actuel incorrect")
    ratelimit.clear(s, "password_change_user", key)
```

- `send_feedback` : après `user = current_user(request, s)`, ajouter
  `ratelimit.enforce(s, "feedback_user", f"u{user.id}")`.

`clipfactory/api/videos.py` (`from clipfactory import blobstore, credits, ratelimit`) : dans `add_video`, juste
après `user = current_user(request, s)`, ajouter

```python
    ratelimit.enforce(s, "video_user", f"u{user.id}")
    ratelimit.enforce(s, "video_ip", ratelimit.client_ip(request))
```

dans `probe_link`, au même endroit, `ratelimit.enforce(s, "probe_user", f"u{user.id}")` ; dans `start_upload`
(`POST /me/uploads`), au même endroit, `ratelimit.enforce(s, "upload_user", f"u{user.id}")` (toutes ces routes ont
déjà `request: Request`). Les parties (`PUT /me/uploads/{id}/parts/{n}`) et `…/complete` ne sont pas limitées : elles
ne servent qu'à un envoi déjà ouvert par le compte.

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_ratelimit.py tests/api` — attendu : tout passe.

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/ratelimit.py clipfactory/api/auth.py clipfactory/api/account.py clipfactory/api/videos.py \
  tests/test_ratelimit.py tests/api/test_rate_limits.py tests/api/test_account.py
git commit -m "feat(securite): limites de débit par IP et par compte"
```

---

### Tâche 4 : e-mails — modèles FR/EN, file d'envoi, Brevo

**Dépend de :** T1, T2, T3. **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/mailer.py`, `clipfactory/site_links.py`, `config/emails/layout.html`,
  `config/emails/{verify_email,reset_password,clips_ready,low_credits}.{fr,en}.{txt,html}`,
  `config/emails/admin_alert.fr.{txt,html}`, `tests/test_mailer.py`
- Modifier : `clipfactory/workers/run.py`, `clipfactory/api/admin.py`

**Interfaces :**
- Produit (`clipfactory.mailer`) : `TEMPLATES`, `MAX_ATTEMPTS = 5`, `BREVO_URL`, `Mail(subject, text, html)`,
  `MailError`, `render(template, locale, ctx) -> Mail`, `queue(s, to, template, locale, **ctx) -> EmailOutbox`,
  `send(to, mail) -> str` (`"brevo"` | `"log"`), `deliver_pending(s, limit=20) -> int`, `purge_sent(s, days=30) ->
  int`, `deliver_loop(sf, interval_s=10)`, `_use_brevo()` et `_post(url, **kw)` (remplaçables dans les tests).
- Produit (`clipfactory.site_links`) : `PATHS`, `link(kind, locale, **query) -> str` (kinds : `home`, `verify`,
  `reset`, `clips`, `settings`, `terms`, `privacy`).
- Produit (route) : `GET /admin/mails?to=<e-mail>` (jeton d'administration ; 404 en prod) →
  `[{"id", "template", "locale", "context", "created_at", "sent_at"}]`, le plus récent d'abord (tests e2e).
- Variables des modèles : `verify_email` et `reset_password` : `username`, `link` ; `clips_ready` : `username`,
  `title`, `count`, `link`, `settings_link` ; `low_credits` : `username`, `remaining`, `quota`, `pack`,
  `renew_date`, `link` ; `admin_alert` (français seulement) : `kind`, `text`, `when`.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_mailer.py` :

```python
import re

import httpx
import pytest

from clipfactory import mailer, site_links
from clipfactory.db.models import EmailOutbox
from clipfactory.settings import get_settings

CTX = {
    "verify_email": {"username": "moi", "link": "https://clipy.fr/fr/confirmer-email?jeton=abc"},
    "reset_password": {"username": "moi", "link": "https://clipy.fr/fr/nouveau-mot-de-passe?jeton=abc"},
    "clips_ready": {"username": "moi", "title": "Ma vidéo", "count": 4, "link": "https://clipy.fr/fr/app/clips",
                    "settings_link": "https://clipy.fr/fr/app/settings?onglet=notifications"},
    "low_credits": {"username": "moi", "remaining": 9, "quota": 120, "pack": 0, "renew_date": "12/11/2026",
                    "link": "https://clipy.fr/fr/app/settings?onglet=billing"},
    "admin_alert": {"kind": "backup", "text": "pg_dump a échoué", "when": "2026-10-03 03:00 UTC"},
}
LEFTOVER = re.compile(r"\$\{?[a-z_]+")


@pytest.mark.parametrize("template", mailer.TEMPLATES)
@pytest.mark.parametrize("locale", ["fr", "en"])
def test_every_template_renders_in_both_languages(template, locale):
    mail = mailer.render(template, locale, CTX[template])
    assert mail.subject.strip() and "\n" not in mail.subject
    for part in (mail.subject, mail.text, mail.html):
        assert not LEFTOVER.search(part), part
    if "link" in CTX[template]:
        assert CTX[template]["link"] in mail.text and CTX[template]["link"] in mail.html
    expected = "fr" if template == "admin_alert" else locale       # alertes : français seulement
    assert f'<html lang="{expected}">' in mail.html
    assert mailer.FOOTER[expected] in mail.text


def test_languages_differ():
    fr = mailer.render("verify_email", "fr", CTX["verify_email"])
    en = mailer.render("verify_email", "en", CTX["verify_email"])
    assert fr.subject != en.subject and "Confirme" in fr.subject and "Confirm" in en.subject


def test_html_escapes_values_but_text_keeps_them():
    mail = mailer.render("clips_ready", "fr", {**CTX["clips_ready"], "title": "<script>x</script>"})
    assert "&lt;script&gt;" in mail.html and "<script>" not in mail.html
    assert "<script>x</script>" in mail.text


def test_unknown_template_or_missing_variable_fails():
    with pytest.raises(ValueError):
        mailer.render("inconnu", "fr", {})
    with pytest.raises(KeyError):
        mailer.render("verify_email", "fr", {"username": "moi"})


def test_queue_then_journal_outside_prod(session, caplog):
    caplog.set_level("INFO", logger="clipfactory.mail")
    mailer.queue(session, "moi@ex.fr", "verify_email", "en", **CTX["verify_email"])
    session.commit()
    assert mailer.deliver_pending(session) == 1
    row = session.query(EmailOutbox).one()
    assert row.sent_at is not None and row.attempts == 1 and row.context["link"].endswith("jeton=abc")
    assert "Confirm" in caplog.text and CTX["verify_email"]["link"] in caplog.text
    assert mailer.deliver_pending(session) == 0                    # déjà envoyé


def test_queue_checks_variables_at_once(session):
    with pytest.raises(KeyError):
        mailer.queue(session, "moi@ex.fr", "verify_email", "fr", username="moi")


def test_brevo_payload_and_secret_context_wiped(session, monkeypatch):
    monkeypatch.setenv("CF_BREVO_API_KEY", "xkeysib-test")
    get_settings.cache_clear()
    calls = []

    def fake_post(url, **kw):
        calls.append((url, kw))
        return httpx.Response(201, json={"messageId": "<1@brevo>"})
    monkeypatch.setattr(mailer, "_use_brevo", lambda: True)
    monkeypatch.setattr(mailer, "_post", fake_post)
    mailer.queue(session, "moi@ex.fr", "reset_password", "fr", **CTX["reset_password"])
    session.commit()
    assert mailer.deliver_pending(session) == 1
    url, kw = calls[0]
    assert url == mailer.BREVO_URL and kw["headers"]["api-key"] == "xkeysib-test"
    body = kw["json"]
    assert body["sender"] == {"name": "Clipy", "email": "no-reply@clipy.fr"}
    assert body["to"] == [{"email": "moi@ex.fr"}] and body["subject"]
    assert CTX["reset_password"]["link"] in body["htmlContent"] and CTX["reset_password"]["link"] in body["textContent"]
    assert session.query(EmailOutbox).one().context == {}         # lien de réinitialisation effacé une fois parti
    get_settings.cache_clear()


def test_failures_retry_then_give_up(session, monkeypatch):
    monkeypatch.setattr(mailer, "_use_brevo", lambda: True)
    monkeypatch.setattr(mailer, "_post", lambda url, **kw: httpx.Response(500, text="panne"))
    mailer.queue(session, "moi@ex.fr", "verify_email", "fr", **CTX["verify_email"])
    session.commit()
    for _ in range(mailer.MAX_ATTEMPTS + 2):
        assert mailer.deliver_pending(session) == 0
    row = session.query(EmailOutbox).one()
    assert row.attempts == mailer.MAX_ATTEMPTS and row.sent_at is None and "500" in row.error


def test_site_links(monkeypatch):
    monkeypatch.setenv("CF_SITE_URL", "https://clipy.fr/")
    get_settings.cache_clear()
    assert site_links.link("verify", "en", jeton="a b") == "https://clipy.fr/en/confirm-email?jeton=a+b"
    assert site_links.link("reset", "fr", jeton="x") == "https://clipy.fr/fr/nouveau-mot-de-passe?jeton=x"
    assert site_links.link("settings", "de", onglet="billing") == "https://clipy.fr/fr/app/settings?onglet=billing"
    assert site_links.link("home", "en") == "https://clipy.fr/en"
    get_settings.cache_clear()


def test_admin_mails_route(sf, data_dir, monkeypatch):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app, get_session
    admin_token = "test-admin"
    monkeypatch.setenv("CF_ADMIN_TOKEN", admin_token)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app)
        with sf() as s:
            mailer.queue(s, "moi@ex.fr", "verify_email", "fr", **CTX["verify_email"])
            s.commit()
        assert client.get("/admin/mails", params={"to": "Moi@Ex.fr"}).status_code == 403   # jeton exigé
        rows = client.get("/admin/mails", params={"to": "Moi@Ex.fr"}, headers={"X-Admin-Token": admin_token}).json()
        assert [r["template"] for r in rows] == ["verify_email"] and rows[0]["context"]["link"].endswith("abc")
        monkeypatch.setattr(mailer, "_use_brevo", lambda: True)            # prod : les liens ne sortent jamais
        r = client.get("/admin/mails", params={"to": "moi@ex.fr"}, headers={"X-Admin-Token": admin_token})
        assert r.status_code == 404
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_mailer.py` — attendu : `ImportError` sur `clipfactory.mailer`.

- [ ] **Étape 3 : liens du site** — `clipfactory/site_links.py` :

```python
"""Adresses du site mises dans les e-mails (chemins localisés identiques à web/src/i18n/routing.ts)."""
from urllib.parse import urlencode

from clipfactory.settings import get_settings

PATHS: dict[str, dict[str, str]] = {
    "home": {"fr": "", "en": ""},
    "verify": {"fr": "/confirmer-email", "en": "/confirm-email"},
    "reset": {"fr": "/nouveau-mot-de-passe", "en": "/reset-password"},
    "clips": {"fr": "/app/clips", "en": "/app/clips"},
    "settings": {"fr": "/app/settings", "en": "/app/settings"},
    "terms": {"fr": "/cgv", "en": "/terms"},
    "privacy": {"fr": "/confidentialite", "en": "/privacy"},
}


def link(kind: str, locale: str, **query: str) -> str:
    loc = locale if locale in ("fr", "en") else "fr"
    url = f"{get_settings().site_url.rstrip('/')}/{loc}{PATHS[kind][loc]}"
    return f"{url}?{urlencode(query)}" if query else url
```

- [ ] **Étape 4 : envoi** — `clipfactory/mailer.py` :

```python
"""E-mails transactionnels (spec D4 §4). Modèles FR/EN dans config/emails (`<nom>.<langue>.txt` : première ligne
`Subject: …`, puis le texte ; `<nom>.<langue>.html` : contenu inséré dans layout.html ; variables `$nom`).

Un e-mail est d'abord écrit dans la file `email_outbox`, dans la transaction qui le décide (inscription, vidéo
terminée…) ; le worker io l'envoie (`deliver_loop`). En prod : API transactionnelle Brevo. Ailleurs (local, tests) :
le texte est écrit dans les journaux, aucun appel à Brevo. Après un envoi réel, les variables (liens de connexion ou
de réinitialisation) sont effacées de la file."""
import html
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from string import Template

import httpx
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.db.models import EmailOutbox
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.mail")
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
TEMPLATES = ("verify_email", "reset_password", "clips_ready", "low_credits", "admin_alert")
LOCALES = ("fr", "en")
MAX_ATTEMPTS = 5
FOOTER = {
    "fr": "Clipy · clipy.fr — tu reçois cet e-mail parce que tu as un compte Clipy.",
    "en": "Clipy · clipy.fr — you are receiving this email because you have a Clipy account.",
}


class MailError(Exception):
    pass


@dataclass(frozen=True)
class Mail:
    subject: str
    text: str
    html: str


def _dir():
    return get_settings().config_dir / "emails"


def render(template: str, locale: str, ctx: dict) -> Mail:
    """Sujet, texte et HTML ; KeyError si une variable manque (vérifié dès la mise en file)."""
    if template not in TEMPLATES:
        raise ValueError(f"modèle d'e-mail inconnu : {template}")
    base = _dir()
    loc = locale if locale in LOCALES else "fr"
    if not (base / f"{template}.{loc}.txt").exists():
        loc = "fr"                                   # alertes de l'administrateur : français seulement
    values = {k: str(v) for k, v in ctx.items()}
    first, _, body = (base / f"{template}.{loc}.txt").read_text(encoding="utf-8").partition("\n")
    if not first.startswith("Subject: "):
        raise ValueError(f"{template}.{loc}.txt : la première ligne doit être « Subject: … »")
    subject = Template(first.removeprefix("Subject: ").strip()).substitute(values)
    text = Template(body.lstrip("\n")).substitute(values).rstrip() + f"\n\n-- \n{FOOTER[loc]}\n"
    safe = {k: html.escape(v) for k, v in values.items()}
    inner = Template((base / f"{template}.{loc}.html").read_text(encoding="utf-8")).substitute(safe)
    page = Template((base / "layout.html").read_text(encoding="utf-8")).substitute(
        lang=loc, subject=html.escape(subject), content=inner, footer=html.escape(FOOTER[loc]))
    return Mail(subject, text, page)


def queue(s: Session, to: str, template: str, locale: str, **ctx) -> EmailOutbox:
    render(template, locale, ctx)                    # modèle et variables vérifiés dans la transaction appelante
    row = EmailOutbox(to_email=to, template=template, locale=locale if locale in LOCALES else "fr",
                      context={k: str(v) for k, v in ctx.items()})
    s.add(row)
    s.flush()
    return row


def _use_brevo() -> bool:
    return get_settings().env == "prod"


def _post(url: str, **kw) -> httpx.Response:
    return httpx.post(url, **kw)


def send(to: str, mail: Mail) -> str:
    """Envoie tout de suite (Brevo en prod, journaux ailleurs) ; MailError si Brevo refuse."""
    if not _use_brevo():
        log.info("e-mail non envoyé (hors prod) à %s — %s\n%s", to, mail.subject, mail.text)
        return "log"
    st = get_settings()
    try:
        r = _post(BREVO_URL, timeout=15, headers={"api-key": st.brevo_api_key, "accept": "application/json"},
                  json={"sender": {"name": st.mail_from_name, "email": st.mail_from}, "to": [{"email": to}],
                        "subject": mail.subject, "htmlContent": mail.html, "textContent": mail.text})
    except httpx.HTTPError as e:
        raise MailError(f"Brevo injoignable : {e}") from e
    if r.status_code >= 300:
        raise MailError(f"Brevo {r.status_code} : {r.text[:300]}")
    return "brevo"


def deliver_pending(s: Session, limit: int = 20) -> int:
    """Envoie les e-mails en attente (au plus MAX_ATTEMPTS essais chacun) ; renvoie le nombre envoyés."""
    rows = s.scalars(select(EmailOutbox)
                     .where(EmailOutbox.sent_at.is_(None), EmailOutbox.attempts < MAX_ATTEMPTS)
                     .order_by(EmailOutbox.id).limit(limit).with_for_update(skip_locked=True)).all()
    sent = 0
    for row in rows:
        row.attempts += 1
        try:
            how = send(row.to_email, render(row.template, row.locale, row.context))
        except Exception as e:
            row.error = str(e)[:2000]
            log.warning("e-mail %s à %s : échec %s/%s : %s", row.id, row.to_email, row.attempts, MAX_ATTEMPTS, e)
            continue
        row.sent_at, row.error = datetime.now(timezone.utc), None
        if how == "brevo":
            row.context = {}
        sent += 1
    s.commit()
    return sent


def purge_sent(s: Session, days: int = 30) -> int:
    """Efface les e-mails envoyés (ou abandonnés) depuis plus de `days` jours."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return s.execute(delete(EmailOutbox).where(EmailOutbox.created_at < cutoff, or_(
        EmailOutbox.sent_at.is_not(None), EmailOutbox.attempts >= MAX_ATTEMPTS))).rowcount


def deliver_loop(sf: sessionmaker[Session], interval_s: float = 10) -> None:
    while True:
        try:
            with sf() as s:
                deliver_pending(s)
        except Exception:
            log.exception("envoi des e-mails")
        time.sleep(interval_s)
```

- [ ] **Étape 5 : modèles d'e-mails**

`config/emails/layout.html` :

```html
<!doctype html>
<html lang="$lang">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>$subject</title></head>
<body style="margin:0;padding:24px 12px;background:#F5F5F4;font-family:Arial,Helvetica,sans-serif;color:#1C1917;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#FFFFFF;border-radius:12px;">
    <tr><td style="padding:28px 28px 8px;font-size:22px;font-weight:bold;">Clipy</td></tr>
    <tr><td style="padding:8px 28px 28px;font-size:15px;line-height:1.6;">$content</td></tr>
    <tr><td style="padding:16px 28px;border-top:1px solid #E7E5E4;font-size:12px;color:#57534E;">$footer</td></tr>
  </table>
</body>
</html>
```

`config/emails/verify_email.fr.txt` :

```
Subject: Confirme ton adresse e-mail Clipy
Bonjour $username,

Bienvenue sur Clipy ! Confirme ton adresse e-mail pour pouvoir choisir une formule et ajouter tes vidéos :

$link

Ce lien est valable 48 heures. Si tu n'as pas créé de compte Clipy, ignore cet e-mail.
```

`config/emails/verify_email.fr.html` :

```html
<p>Bonjour $username,</p>
<p>Bienvenue sur Clipy ! Confirme ton adresse e-mail pour pouvoir choisir une formule et ajouter tes vidéos.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Confirmer mon adresse</a></p>
<p style="font-size:13px;color:#57534E;">Ou copie ce lien : <a href="$link">$link</a><br>Ce lien est valable 48 heures. Si tu n'as pas créé de compte Clipy, ignore cet e-mail.</p>
```

`config/emails/verify_email.en.txt` :

```
Subject: Confirm your Clipy email address
Hi $username,

Welcome to Clipy! Confirm your email address to choose a plan and add your videos:

$link

This link is valid for 48 hours. If you did not create a Clipy account, ignore this email.
```

`config/emails/verify_email.en.html` :

```html
<p>Hi $username,</p>
<p>Welcome to Clipy! Confirm your email address to choose a plan and add your videos.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Confirm my address</a></p>
<p style="font-size:13px;color:#57534E;">Or copy this link: <a href="$link">$link</a><br>This link is valid for 48 hours. If you did not create a Clipy account, ignore this email.</p>
```

`config/emails/reset_password.fr.txt` :

```
Subject: Choisis un nouveau mot de passe Clipy
Bonjour $username,

Quelqu'un (sans doute toi) a demandé à changer le mot de passe de ton compte Clipy. Pour en choisir un nouveau :

$link

Ce lien est valable 1 heure et ne sert qu'une fois. Après le changement, toutes tes sessions seront fermées.
Si tu n'es pas à l'origine de cette demande, ignore cet e-mail : ton mot de passe actuel reste valable.
```

`config/emails/reset_password.fr.html` :

```html
<p>Bonjour $username,</p>
<p>Quelqu'un (sans doute toi) a demandé à changer le mot de passe de ton compte Clipy.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Choisir un nouveau mot de passe</a></p>
<p style="font-size:13px;color:#57534E;">Ou copie ce lien : <a href="$link">$link</a><br>Ce lien est valable 1 heure et ne sert qu'une fois. Après le changement, toutes tes sessions seront fermées. Si tu n'es pas à l'origine de cette demande, ignore cet e-mail : ton mot de passe actuel reste valable.</p>
```

`config/emails/reset_password.en.txt` :

```
Subject: Choose a new Clipy password
Hi $username,

Someone (probably you) asked to change the password of your Clipy account. To choose a new one:

$link

This link is valid for 1 hour and works only once. After the change, all your sessions will be signed out.
If you did not ask for this, ignore this email: your current password still works.
```

`config/emails/reset_password.en.html` :

```html
<p>Hi $username,</p>
<p>Someone (probably you) asked to change the password of your Clipy account.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Choose a new password</a></p>
<p style="font-size:13px;color:#57534E;">Or copy this link: <a href="$link">$link</a><br>This link is valid for 1 hour and works only once. After the change, all your sessions will be signed out. If you did not ask for this, ignore this email: your current password still works.</p>
```

`config/emails/clips_ready.fr.txt` :

```
Subject: Tes clips sont prêts : $title
Bonjour $username,

Le traitement de « $title » est terminé : $count clip(s) t'attendent. Revois-les, retouche-les si besoin et
télécharge-les :

$link

Les fichiers des clips sont gardés 90 jours après leur dernier rendu.
Ne plus recevoir cet e-mail : $settings_link
```

`config/emails/clips_ready.fr.html` :

```html
<p>Bonjour $username,</p>
<p>Le traitement de « $title » est terminé : <strong>$count clip(s)</strong> t'attendent. Revois-les, retouche-les si besoin et télécharge-les.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Voir mes clips</a></p>
<p style="font-size:13px;color:#57534E;">Les fichiers des clips sont gardés 90 jours après leur dernier rendu.<br><a href="$settings_link">Ne plus recevoir cet e-mail</a></p>
```

`config/emails/clips_ready.en.txt` :

```
Subject: Your clips are ready: $title
Hi $username,

"$title" has been processed: $count clip(s) are waiting for you. Review them, edit them if needed and download
them:

$link

Clip files are kept for 90 days after their last render.
Stop receiving this email: $settings_link
```

`config/emails/clips_ready.en.html` :

```html
<p>Hi $username,</p>
<p>"$title" has been processed: <strong>$count clip(s)</strong> are waiting for you. Review them, edit them if needed and download them.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">See my clips</a></p>
<p style="font-size:13px;color:#57534E;">Clip files are kept for 90 days after their last render.<br><a href="$settings_link">Stop receiving this email</a></p>
```

`config/emails/low_credits.fr.txt` :

```
Subject: Il te reste $remaining crédits ce mois-ci
Bonjour $username,

Il te reste $remaining crédits de ta formule sur $quota pour ce mois-ci (plus $pack crédits de packs).
Ton quota sera renouvelé le $renew_date. Pour continuer d'ici là, tu peux acheter un pack de crédits ou passer à
une formule supérieure :

$link
```

`config/emails/low_credits.fr.html` :

```html
<p>Bonjour $username,</p>
<p>Il te reste <strong>$remaining crédits</strong> de ta formule sur $quota pour ce mois-ci (plus $pack crédits de packs). Ton quota sera renouvelé le $renew_date.</p>
<p>Pour continuer d'ici là, tu peux acheter un pack de crédits ou passer à une formule supérieure.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Gérer mes crédits</a></p>
```

`config/emails/low_credits.en.txt` :

```
Subject: You have $remaining credits left this month
Hi $username,

You have $remaining of your $quota plan credits left this month (plus $pack pack credits).
Your quota renews on $renew_date. To keep going until then, you can buy a credit pack or move to a higher plan:

$link
```

`config/emails/low_credits.en.html` :

```html
<p>Hi $username,</p>
<p>You have <strong>$remaining of your $quota plan credits</strong> left this month (plus $pack pack credits). Your quota renews on $renew_date.</p>
<p>To keep going until then, you can buy a credit pack or move to a higher plan.</p>
<p><a href="$link" style="display:inline-block;padding:12px 20px;background:#7C3AED;color:#FFFFFF;border-radius:999px;text-decoration:none;font-weight:bold;">Manage my credits</a></p>
```

`config/emails/admin_alert.fr.txt` :

```
Subject: [Clipy] Alerte : $kind
Alerte de production ($when) — $kind

$text

Au plus une alerte de ce type par heure. Journaux : ssh clipy puis
cd /srv/clipy && docker compose logs --since 2h api worker-io backup
```

`config/emails/admin_alert.fr.html` :

```html
<p><strong>Alerte de production</strong> ($when) — $kind</p>
<pre style="white-space:pre-wrap;font-size:13px;background:#F5F5F4;padding:12px;border-radius:8px;">$text</pre>
<p style="font-size:13px;color:#57534E;">Au plus une alerte de ce type par heure. Journaux : <code>ssh clipy</code> puis <code>cd /srv/clipy &amp;&amp; docker compose logs --since 2h api worker-io backup</code></p>
```

(Les couleurs en dur des e-mails ne concernent pas le site : `web/src/rules.test.ts` ne lit que `web/src`.)

- [ ] **Étape 6 : worker et route d'administration**

`clipfactory/workers/run.py`, dans `main`, remplacer la fin (rôle io) par :

```python
    from clipfactory.mailer import deliver_loop
    from clipfactory.pipeline.cleanup import periodic

    with ThreadPoolExecutor(settings.io_concurrency + 2) as pool:
        pool.submit(periodic, sf)
        pool.submit(deliver_loop, sf)            # e-mails de la file (Brevo en prod, journaux ailleurs)
        for _ in range(settings.io_concurrency):
            pool.submit(_loop, sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
```

`clipfactory/api/admin.py` : imports `from clipfactory import mailer` et `EmailOutbox` (depuis
`clipfactory.db.models`), puis à la fin :

```python
@router.get("/mails")
def list_mails(s: SessionDep, to: str, limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    """E-mails mis en file pour une adresse (tests de bout en bout) ; jamais en prod, où les liens sont secrets."""
    if mailer._use_brevo():
        raise HTTPException(404, "indisponible en production")
    rows = s.scalars(select(EmailOutbox).where(EmailOutbox.to_email == normalize_email(to))
                     .order_by(EmailOutbox.id.desc()).limit(limit))
    return [{"id": r.id, "template": r.template, "locale": r.locale, "context": r.context,
             "created_at": r.created_at.isoformat(), "sent_at": r.sent_at.isoformat() if r.sent_at else None}
            for r in rows]
```

- [ ] **Étape 7 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_mailer.py tests/test_worker.py` — attendu : tout passe.

- [ ] **Étape 8 : commit**

```bash
git add clipfactory/mailer.py clipfactory/site_links.py config/emails clipfactory/workers/run.py \
  clipfactory/api/admin.py tests/test_mailer.py
git commit -m "feat(emails): modèles FR/EN, file d'envoi et Brevo"
```

---
### Tâche 5 : confirmation d'adresse, mot de passe oublié, CGU à l'inscription, comptes non confirmés bloqués

**Dépend de :** T3 (limites), T4 (file d'e-mails, `site_links`), T7 (`load_legal`), T9a (ordre de la file).
**File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `tests/api/test_email_flows.py`
- Modifier : `clipfactory/accounts.py`, `clipfactory/api/auth.py`, `clipfactory/api/deps.py`,
  `clipfactory/api/account.py`, `clipfactory/api/admin.py`, `clipfactory/api/billing.py` (D3),
  `clipfactory/api/videos.py` (D3), `tests/api/conftest.py`, `tests/api/test_auth.py`, `tests/api/test_account.py`,
  tout fichier de `tests/` qui appelle `/auth/signup`

**Interfaces :**
- Produit (`clipfactory.accounts`) : `VERIFY_TTL = 48 h`, `RESET_TTL = 1 h`, `TokenError(code)` (codes
  `invalid_token`, `expired_token`), `issue_token(s, user, purpose) -> str`, `consume_token(s, token, purpose) ->
  AppUser`, `purge_tokens(s) -> int`.
- Produit (`clipfactory.api.deps`) : `require_verified(user) -> AppUser` (403 `{"code": "email_unverified",
  "message": "Confirme ton adresse e-mail"}`), `verified_user(request, s) -> AppUser`.
- Produit (routes) :
  - `POST /auth/signup {email, password, username, accept_terms: true, locale?: "fr"|"en"}` → 201 `{"id", "email",
    "email_verified": false}` ; `accept_terms` absent ou faux → 422 (champ `accept_terms`, type `Literal[True]` :
    un booléen avec valeur par défaut ne serait jamais validé quand il manque) ; e-mail de confirmation
    mis en file dans la langue choisie ; `terms_accepted_at` et `terms_version` enregistrés ;
  - `POST /auth/verify {token}` → 200 `{"verified": true}` ; 400 `{"code": "invalid_token" | "expired_token"}` ;
  - `POST /auth/verify/resend` (session) → 204 ; 409 `{"code": "already_verified"}` ; 429 ;
  - `POST /auth/password/forgot {email}` → 202 `{"sent": true}` (même réponse que le compte existe ou non) ; 429 ;
  - `POST /auth/password/reset {token, new_password}` → 204, toutes les sessions fermées, cookie effacé, adresse
    considérée comme confirmée (le lien est arrivé dans la boîte) ; 400 ;
  - `GET /me` ajoute `email_verified: bool` et `notify_clips_ready: bool` ; `PATCH /me` accepte
    `notify_clips_ready: bool` ;
  - `POST /admin/users/{email}/verify` (jeton d'administration) → 204 (tests e2e, comptes de la bêta).
- Blocage : `POST /billing/checkout`, `POST /me/videos`, `POST /me/videos/probe`, `POST /me/uploads` (début d'un
  envoi) utilisent `verified_user` ; les parties et `…/complete` ne servent qu'à un envoi déjà ouvert.
- Fixture de test : `tests.api.conftest.make_user(..., verified=True)`.

- [ ] **Étape 1 : adapter les tests existants**

1. `tests/api/conftest.py`, `make_user` : ajouter le paramètre `verified: bool = True` et, dans la création,
   `email_verified_at=datetime.now(timezone.utc) if verified else None` (import `from datetime import datetime,
   timezone`).
2. Les inscriptions des tests reçoivent `"accept_terms": True` :

```bash
grep -rln '/auth/signup' tests | xargs sed -i -E 's/("username": ?("[^"]*"|[a-z_]+))\}/\1, "accept_terms": True}/g'
grep -rn '/auth/signup' tests | grep -v accept_terms   # à corriger à la main, sauf l'inscription sans pseudo
```

(La regex couvre `"username": "Moi_1"}` et `"username": username}` de `_signup` dans `tests/api/test_auth.py` ;
la ligne de `test_signup_invalid_or_reserved_username` sans pseudo reste telle quelle, elle attend 422. Les
inscriptions de `tests/api/test_rate_limits.py` envoient déjà `accept_terms`.)

3. `tests/api/test_account.py`, `test_me_and_locale` : la comparaison exacte du `GET /me` devient
   `assert {"email": "moi@ex.fr", "locale": "en", "username": "moi", "display_name": None, "email_verified": True,
   "notify_clips_ready": True}.items() <= client.get("/me").json().items()`.

- [ ] **Étape 2 : tests (ils échouent)** — `tests/api/test_email_flows.py` :

```python
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, EmailOutbox, EmailToken, UserSession
from tests.api.conftest import ORIGIN, login, make_user
from tests.stripe_fakes import fake_stripe  # noqa: F401  (fixture)


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def mails(sf, email: str, template: str) -> list[EmailOutbox]:
    with sf() as s:
        return s.query(EmailOutbox).filter_by(to_email=email, template=template).order_by(EmailOutbox.id).all()


def token_of(row: EmailOutbox) -> str:
    return parse_qs(urlsplit(row.context["link"]).query)["jeton"][0]


SIGNUP = {"email": "neuf@ex.fr", "password": "motdepasse", "username": "neuf"}


def test_signup_requires_terms_and_sends_confirmation_in_account_language(client, sf):
    r = client.post("/auth/signup", json=SIGNUP)
    assert r.status_code == 422 and "accept_terms" in r.text
    assert client.post("/auth/signup", json={**SIGNUP, "accept_terms": False}).status_code == 422
    r = client.post("/auth/signup", json={**SIGNUP, "accept_terms": True, "locale": "en"})
    assert r.status_code == 201 and r.json()["email_verified"] is False
    with sf() as s:
        u = s.query(AppUser).one()
        assert u.locale == "en" and u.terms_accepted_at is not None and u.terms_version
        assert u.email_verified_at is None
    [row] = mails(sf, "neuf@ex.fr", "verify_email")
    assert row.locale == "en" and "/en/confirm-email?jeton=" in row.context["link"]


def test_verify_link_once_and_expiry(client, sf):
    client.post("/auth/signup", json={**SIGNUP, "accept_terms": True})
    token = token_of(mails(sf, "neuf@ex.fr", "verify_email")[0])
    client.cookies.clear()                                   # le lien marche sans session
    assert client.post("/auth/verify", json={"token": token}).json() == {"verified": True}
    assert client.post("/auth/verify", json={"token": token}).json()["detail"] == {"code": "invalid_token"}
    with sf() as s:
        assert s.query(AppUser).one().email_verified_at is not None
    assert client.post("/auth/verify", json={"token": "x" * 43}).json()["detail"] == {"code": "invalid_token"}
    # lien expiré
    make_user(sf, "vieux@ex.fr", verified=False)
    login(client, "vieux@ex.fr")
    assert client.post("/auth/verify/resend").status_code == 204
    with sf() as s:
        s.query(EmailToken).filter_by(used_at=None).update(
            {EmailToken.expires_at: datetime.now(timezone.utc) - timedelta(seconds=1)})
        s.commit()
    old = token_of(mails(sf, "vieux@ex.fr", "verify_email")[-1])
    assert client.post("/auth/verify", json={"token": old}).json()["detail"] == {"code": "expired_token"}


def test_resend_replaces_previous_link_and_is_limited(client, sf):
    make_user(sf, "moi@ex.fr", verified=False)
    login(client, "moi@ex.fr")
    for _ in range(3):
        assert client.post("/auth/verify/resend").status_code == 204
    assert client.post("/auth/verify/resend").status_code == 429
    first, *_, last = mails(sf, "moi@ex.fr", "verify_email")
    assert client.post("/auth/verify", json={"token": token_of(first)}).json()["detail"] == {"code": "invalid_token"}
    assert client.post("/auth/verify", json={"token": token_of(last)}).status_code == 200
    assert client.post("/auth/verify/resend").json()["detail"] == {"code": "already_verified"}


def test_unverified_account_blocked_from_checkout_and_videos(client, sf, fake_stripe):
    make_user(sf, "moi@ex.fr", verified=False)
    login(client, "moi@ex.fr")
    for method, path, body in [("POST", "/billing/checkout", {"plan": "clippeur"}),
                               ("POST", "/me/videos", {"url": "https://www.youtube.com/watch?v=abcdefghijk",
                                                       "profile": "default"}),
                               ("POST", "/me/videos/probe", {"url": "https://www.youtube.com/watch?v=abcdefghijk"}),
                               ("POST", "/me/uploads", {"filename": "a.mp4", "size": 10})]:
        r = client.request(method, path, json=body)
        assert r.status_code == 403, path
        assert r.json()["detail"] == {"code": "email_unverified", "message": "Confirme ton adresse e-mail"}
    assert client.get("/me").status_code == 200                # le tableau de bord reste accessible
    client.post("/auth/verify/resend")
    client.post("/auth/verify", json={"token": token_of(mails(sf, "moi@ex.fr", "verify_email")[-1])})
    r = client.post("/billing/checkout", json={"plan": "clippeur"})
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")


def test_forgot_password_same_answer_and_no_mail_for_unknown(client, sf):
    make_user(sf, "moi@ex.fr")
    known = client.post("/auth/password/forgot", json={"email": " Moi@Ex.fr "})
    unknown = client.post("/auth/password/forgot", json={"email": "personne@ex.fr"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json() == {"sent": True}
    assert len(mails(sf, "moi@ex.fr", "reset_password")) == 1
    assert mails(sf, "personne@ex.fr", "reset_password") == []
    for _ in range(3):
        client.post("/auth/password/forgot", json={"email": "moi@ex.fr"})
    assert client.post("/auth/password/forgot", json={"email": "moi@ex.fr"}).status_code == 429   # 5/h par IP
    assert len(mails(sf, "moi@ex.fr", "reset_password")) == 3                                      # 3/h par e-mail


def test_reset_token_single_use_and_closes_sessions(client, sf):
    make_user(sf, "moi@ex.fr")
    other = TestClient(app, headers={"Origin": ORIGIN})
    login(client, "moi@ex.fr")
    login(other, "moi@ex.fr")
    with sf() as s:
        assert s.query(UserSession).count() == 2
    client.post("/auth/password/forgot", json={"email": "moi@ex.fr"})
    token = token_of(mails(sf, "moi@ex.fr", "reset_password")[-1])
    # un lien de confirmation ne vaut pas pour la réinitialisation
    client.post("/auth/verify/resend")                                   # déjà confirmé : 409, aucun jeton
    with sf() as s:
        u = s.query(AppUser).one()
        u.email_verified_at = None
        s.commit()
    client.post("/auth/verify/resend")
    verify_token = token_of(mails(sf, "moi@ex.fr", "verify_email")[-1])
    r = client.post("/auth/password/reset", json={"token": verify_token, "new_password": "nouveaumdp"})
    assert r.status_code == 400 and r.json()["detail"] == {"code": "invalid_token"}
    r = client.post("/auth/password/reset", json={"token": token, "new_password": "nouveaumdp"})
    assert r.status_code == 204
    with sf() as s:
        assert s.query(UserSession).count() == 0                           # toutes les sessions fermées
    assert other.get("/me").status_code == 401
    r = client.post("/auth/password/reset", json={"token": token, "new_password": "encoreunautre"})
    assert r.status_code == 400 and r.json()["detail"] == {"code": "invalid_token"}   # usage unique
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "motdepasse"}).status_code == 401
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "nouveaumdp"}).status_code == 200
    # lien expiré (1 h)
    client.post("/auth/password/forgot", json={"email": "moi@ex.fr"})
    with sf() as s:
        s.query(EmailToken).filter_by(purpose="reset", used_at=None).update(
            {EmailToken.expires_at: datetime.now(timezone.utc) - timedelta(seconds=1)})
        s.commit()
    late = token_of(mails(sf, "moi@ex.fr", "reset_password")[-1])
    r = client.post("/auth/password/reset", json={"token": late, "new_password": "nouveaumdp2"})
    assert r.json()["detail"] == {"code": "expired_token"}


def test_notify_flag_and_admin_verify(client, sf, admin_token):
    make_user(sf, "moi@ex.fr", verified=False)
    login(client, "moi@ex.fr")
    me = client.get("/me").json()
    assert me["email_verified"] is False and me["notify_clips_ready"] is True
    assert client.patch("/me", json={"notify_clips_ready": False}).json()["notify_clips_ready"] is False
    assert client.patch("/me", json={"notify_clips_ready": None}).status_code == 422
    r = client.post("/admin/users/moi@ex.fr/verify", headers={"X-Admin-Token": admin_token})
    assert r.status_code == 204 and client.get("/me").json()["email_verified"] is True
    assert client.post("/admin/users/absent@ex.fr/verify", headers={"X-Admin-Token": admin_token}).status_code == 404
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/api/test_email_flows.py` — attendu : 422 manquant, 404 sur
`/auth/verify`…

- [ ] **Étape 4 : jetons** — dans `clipfactory/accounts.py`, ajouter `EmailToken` à l'import des modèles, puis :

```python
VERIFY_TTL = timedelta(hours=48)
RESET_TTL = timedelta(hours=1)
_TTL = {"verify": VERIFY_TTL, "reset": RESET_TTL}


class TokenError(Exception):
    """Lien refusé : `invalid_token` (inconnu, déjà utilisé, autre usage) ou `expired_token`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def issue_token(s: Session, user: AppUser, purpose: str) -> str:
    """Nouveau lien (`verify` 48 h, `reset` 1 h) ; les liens précédents du même usage non utilisés ne valent plus."""
    s.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose,
                                       EmailToken.used_at.is_(None)))
    token = secrets.token_urlsafe(32)
    s.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=_digest(token),
                     expires_at=datetime.now(timezone.utc) + _TTL[purpose]))
    return token


def consume_token(s: Session, token: str, purpose: str) -> AppUser:
    """Compte du lien, marqué utilisé (verrou : deux clics simultanés n'en utilisent qu'un) ; TokenError sinon."""
    row = s.scalar(select(EmailToken).where(EmailToken.token_hash == _digest(token)).with_for_update())
    if row is None or row.purpose != purpose or row.used_at is not None:
        raise TokenError("invalid_token")
    now = datetime.now(timezone.utc)
    if row.expires_at <= now:
        raise TokenError("expired_token")
    row.used_at = now
    return row.user


def purge_tokens(s: Session) -> int:
    """Liens expirés ou utilisés depuis plus d'un jour."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=1)
    return s.execute(delete(EmailToken).where((EmailToken.expires_at < cutoff) | (EmailToken.used_at < cutoff))).rowcount
```

- [ ] **Étape 5 : dépendances** — dans `clipfactory/api/deps.py`, après `current_user` :

```python
def require_verified(user: AppUser) -> AppUser:
    """Paiement et ajout de vidéo : adresse e-mail confirmée exigée (le tableau de bord reste accessible)."""
    if user.email_verified_at is None:
        raise HTTPException(403, {"code": "email_unverified", "message": "Confirme ton adresse e-mail"})
    return user


def verified_user(request: Request, s: Session) -> AppUser:
    return require_verified(current_user(request, s))
```

Dans `clipfactory/api/billing.py` (route `checkout`) et dans `clipfactory/api/videos.py` (`add_video`,
`probe_link`, `start_upload`) : remplacer `user = current_user(request, s)` par `user = verified_user(request, s)`
(import depuis `clipfactory.api.deps`). La tâche 3 a placé `ratelimit.enforce` juste après : l'ordre devient compte
confirmé, puis limite.

- [ ] **Étape 6 : routes d'authentification** — dans `clipfactory/api/auth.py` :

Imports à ajouter : `from datetime import datetime, timezone`, `from typing import Literal`, `from clipfactory import
mailer, site_links`, `from clipfactory.accounts import TokenError, close_other_sessions, consume_token,
issue_token` (en plus des existants), `from clipfactory.legal import load_legal`.

Remplacer `SignupIn` et `_me` par :

```python
class SignupIn(Credentials):
    username: str = Field(max_length=64)
    accept_terms: Literal[True]          # absent ou faux : 422 sur le champ accept_terms
    locale: Literal["fr", "en"] = "fr"

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = normalize_username(v)
        if username_problem(v) is not None:
            raise ValueError("pseudo invalide ou réservé")
        return v


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(TokenIn):
    new_password: str = Field(min_length=8, max_length=128)


def _me(user: AppUser) -> dict:
    return {"id": user.id, "email": user.email, "email_verified": user.email_verified_at is not None}


def _send_verification(s, user: AppUser) -> None:
    token = issue_token(s, user, "verify")
    mailer.queue(s, user.email, "verify_email", user.locale, username=user.username,
                 link=site_links.link("verify", user.locale, jeton=token))
```

Dans `signup`, la création du compte devient :

```python
    user = AppUser(email=body.email, password_hash=hash_password(body.password), username=body.username,
                   locale=body.locale, terms_accepted_at=datetime.now(timezone.utc),
                   terms_version=load_legal(get_settings().config_dir).version)
```

et, juste avant `_set_cookie(response, open_session(s, user))`, ajouter `_send_verification(s, user)`.

Ajouter à la fin du fichier :

```python
@router.post("/verify")
def verify_email(body: TokenIn, request: Request, s: SessionDep) -> dict:
    ratelimit.enforce(s, "verify_ip", ratelimit.client_ip(request))
    try:
        user = consume_token(s, body.token, "verify")
    except TokenError as e:
        raise HTTPException(400, {"code": e.code})
    user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)
    s.commit()
    return {"verified": True}


@router.post("/verify/resend", status_code=204)
def resend_verification(request: Request, s: SessionDep) -> None:
    user = current_user(request, s)
    if user.email_verified_at is not None:
        raise HTTPException(409, {"code": "already_verified"})
    ratelimit.enforce(s, "resend_user", f"u{user.id}")
    _send_verification(s, user)
    s.commit()


@router.post("/password/forgot", status_code=202)
def forgot_password(body: ForgotIn, request: Request, s: SessionDep) -> dict:
    ratelimit.enforce(s, "forgot_ip", ratelimit.client_ip(request))
    email = normalize_email(body.email)
    user = s.scalar(select(AppUser).where(AppUser.email == email))
    # même réponse que le compte existe ou non ; au plus 3 liens par heure et par adresse (silencieux)
    if user is not None and not ratelimit.over(s, "forgot_email", email):
        ratelimit.record(s, "forgot_email", email)
        token = issue_token(s, user, "reset")
        mailer.queue(s, user.email, "reset_password", user.locale, username=user.username,
                     link=site_links.link("reset", user.locale, jeton=token))
        s.commit()
    return {"sent": True}


@router.post("/password/reset", status_code=204)
def reset_password(body: ResetIn, request: Request, s: SessionDep, response: Response) -> None:
    ratelimit.enforce(s, "reset_ip", ratelimit.client_ip(request))
    try:
        user = consume_token(s, body.token, "reset")
    except TokenError as e:
        raise HTTPException(400, {"code": e.code})
    user.password_hash = hash_password(body.new_password)
    user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)   # le lien est arrivé
    close_other_sessions(s, user, None)          # toutes les sessions, y compris celle de ce navigateur
    clear_failures(s, user.email)
    s.commit()
    response.delete_cookie(COOKIE, path="/")
```

- [ ] **Étape 7 : profil et administration**

`clipfactory/api/account.py` :
- `_me` renvoie en plus `"email_verified": u.email_verified_at is not None, "notify_clips_ready":
  u.notify_clips_ready` ;
- `MePatch` : champ `notify_clips_ready: bool | None = None`, et `_no_null_locale_or_username` vérifie
  `("locale", "username", "notify_clips_ready")` ;
- `patch_me` : avant le `try`, `if body.notify_clips_ready is not None: user.notify_clips_ready =
  body.notify_clips_ready`.

`clipfactory/api/admin.py`, après `delete_user` :

```python
@router.post("/users/{email}/verify", status_code=204)
def verify_user(email: str, s: SessionDep) -> Response:
    """Marque l'adresse d'un compte comme confirmée (tests de bout en bout, comptes de la bêta)."""
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, "compte inconnu")
    user.email_verified_at = user.email_verified_at or datetime.now(timezone.utc)
    s.commit()
    return Response(status_code=204)
```

(import `from datetime import datetime, timezone`).

- [ ] **Étape 8 : lancer les tests**

`docker compose run --rm test pytest -q tests/api tests/test_billing.py` — attendu : tout passe.

- [ ] **Étape 9 : commit**

```bash
git add clipfactory/accounts.py clipfactory/api/auth.py clipfactory/api/deps.py clipfactory/api/account.py \
  clipfactory/api/admin.py clipfactory/api/billing.py clipfactory/api/videos.py tests/api
git commit -m "feat(comptes): confirmation d'adresse, mot de passe oublié et CGU"
```

---

### Tâche 6 : notifications « clips prêts » et « crédits bas », alertes de l'administrateur

**Dépend de :** T4, T5. **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/notifications.py`, `clipfactory/alerts.py`, `tests/test_notifications.py`,
  `tests/test_alerts.py`
- Modifier : `clipfactory/pipeline/graph.py`, `clipfactory/credits.py`, `clipfactory/api/billing.py`,
  `clipfactory/workers/run.py`

**Interfaces :**
- Produit (`clipfactory.notifications`) : `LOW_RATIO = 0.10`, `clips_ready(s, video) -> bool`,
  `monthly_quota(s, user_id) -> int`, `low_credits(s, user_id, monthly_left) -> bool`.
- Produit (`clipfactory.alerts`) : `THROTTLE = 1 h`, `FAILED_TASKS_PER_HOUR = 5`, `admin_alert(s, kind, text) ->
  bool`, `check_failed_tasks(s, now=None) -> bool`, `housekeeping(s)`, `watch(sf, interval_s=300)`. Sujets :
  `failed_tasks`, `stripe_webhook`, `backup`.
- Appels : `update_video_state` → `clips_ready` au passage à `done` ; `credits.reserve` → `low_credits` ; webhook
  Stripe en erreur → `admin_alert("stripe_webhook")` ; worker io → `watch`.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_notifications.py` :

```python
from datetime import datetime, timedelta, timezone

from clipfactory import credits
from clipfactory.db.models import (
    AppUser, Clip, ClipState, EmailOutbox, Moment, Subscription, Task, TaskKind, TaskState, Video, VideoState,
)
from clipfactory.notifications import monthly_quota
from clipfactory.pipeline.graph import update_video_state


def user(s, name="moi", locale="fr", notify=True):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name, locale=locale, notify_clips_ready=notify,
                email_verified_at=datetime.now(timezone.utc))
    s.add(u)
    s.flush()
    return u


def video_with_clip(s, profile, owner, state=ClipState.TO_REVIEW):
    v = Video(profile_id=profile.id, owner_id=owner.id, title="Ma vidéo", state=VideoState.PROCESSING)
    s.add(v)
    s.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=20, score=8, hook="h", reason="r", title_idea="t", flags=[],
               selected=True, prompt_version="v1")
    s.add(m)
    s.flush()
    s.add(Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=20, state=state))
    s.flush()
    return v


def sent(s, template):
    return s.query(EmailOutbox).filter_by(template=template).all()


def test_clips_ready_sent_once_even_after_rerender(session, profile):
    u = user(session, locale="en")
    v = video_with_clip(session, profile, u)
    update_video_state(session, v.id)
    assert v.state == VideoState.DONE
    [mail] = sent(session, "clips_ready")
    assert mail.to_email == "moi@ex.fr" and mail.locale == "en" and mail.context["count"] == "1"
    clip = v.clips[0]
    t = Task(kind=TaskKind.RENDER, clip_id=clip.id, payload={"chain": False})   # nouveau rendu depuis l'éditeur
    session.add(t)
    session.flush()
    update_video_state(session, v.id)
    assert v.state == VideoState.PROCESSING
    t.state = TaskState.DONE
    session.flush()
    update_video_state(session, v.id)
    assert v.state == VideoState.DONE and len(sent(session, "clips_ready")) == 1


def test_clips_ready_respects_setting_and_needs_clips(session, profile):
    quiet = user(session, "calme", notify=False)
    update_video_state(session, video_with_clip(session, profile, quiet).id)
    empty = user(session, "vide")
    update_video_state(session, video_with_clip(session, profile, empty, state=ClipState.AUTO_REJECTED).id)
    assert sent(session, "clips_ready") == []


def subscribe(s, u, period_end):
    s.add(Subscription(user_id=u.id, stripe_customer_id=f"cus_{u.id}", stripe_subscription_id=f"sub_{u.id}",
                       plan="decouverte", status="active", current_period_end=period_end))
    s.flush()


def reserve(s, profile, u, minutes):
    v = Video(profile_id=profile.id, owner_id=u.id)
    s.add(v)
    s.flush()
    credits.reserve(s, u, v, minutes)


def test_low_credits_once_per_period(session, profile):
    u = user(session, locale="en")
    end1 = datetime(2026, 11, 12, tzinfo=timezone.utc)
    subscribe(session, u, end1)
    credits.renew(session, u.id, 120, "in_1")
    reserve(session, profile, u, 100)           # reste 20 ≥ 12 (10 % de 120)
    assert sent(session, "low_credits") == []
    reserve(session, profile, u, 9)             # reste 11 < 12
    [mail] = sent(session, "low_credits")
    assert mail.locale == "en" and mail.context["remaining"] == "11" and mail.context["quota"] == "120"
    reserve(session, profile, u, 1)             # toujours bas : pas de second e-mail cette période
    assert len(sent(session, "low_credits")) == 1
    sub = session.query(Subscription).one()
    sub.current_period_end = end1 + timedelta(days=30)
    credits.renew(session, u.id, 120, "in_2")   # nouvelle période
    reserve(session, profile, u, 110)
    assert len(sent(session, "low_credits")) == 2


def test_monthly_quota_after_upgrade_and_unlimited_never_alerts(session, profile):
    u = user(session)
    credits.renew(session, u.id, 120, "in_1")
    credits.upgrade(session, u.id, 120, 600, "sub_up_1")
    assert monthly_quota(session, u.id) == 600
    boss = user(session, "boss")
    boss.unlimited = True
    subscribe(session, boss, datetime(2026, 11, 12, tzinfo=timezone.utc))
    reserve(session, profile, boss, 500)
    assert sent(session, "low_credits") == []
```

`tests/test_alerts.py` :

```python
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory import alerts, billing
from clipfactory.db.models import EmailOutbox, Task, TaskState
from clipfactory.settings import get_settings
from tests.stripe_fakes import event, fake_stripe, signed  # noqa: F401


@pytest.fixture
def admin_email(monkeypatch):
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    yield "admin@clipy.fr"
    get_settings.cache_clear()


def failed(s, n, ago=timedelta(minutes=5)):
    for _ in range(n):
        s.add(Task(kind="ingest", state=TaskState.FAILED, finished_at=datetime.now(timezone.utc) - ago, error="x"))
    s.flush()


def test_failed_tasks_alert_above_five_per_hour_and_throttled(session, admin_email):
    failed(session, 5)
    failed(session, 3, ago=timedelta(hours=2))                     # hors de l'heure
    assert alerts.check_failed_tasks(session) is False
    failed(session, 1)
    assert alerts.check_failed_tasks(session) is True
    [mail] = session.query(EmailOutbox).filter_by(template="admin_alert").all()
    assert mail.to_email == "admin@clipy.fr" and mail.context["kind"] == "failed_tasks" and "6" in mail.context["text"]
    assert alerts.check_failed_tasks(session) is False             # au plus une par heure
    assert alerts.admin_alert(session, "backup", "pg_dump") is True   # autre sujet : envoyée


def test_without_admin_email_only_logs(session, caplog, monkeypatch):
    monkeypatch.delenv("CF_ADMIN_EMAIL", raising=False)
    get_settings.cache_clear()
    assert alerts.admin_alert(session, "backup", "pg_dump") is False
    assert session.query(EmailOutbox).count() == 0 and "pg_dump" in caplog.text


def test_webhook_error_alerts_admin(sf, data_dir, admin_email, fake_stripe, monkeypatch):
    from clipfactory.api.app import app, get_session

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override

    def boom(s, ev):
        raise RuntimeError("base injoignable")
    monkeypatch.setattr(billing, "handle_event", boom)
    try:
        client = TestClient(app, raise_server_exceptions=False)
        payload, signature = signed(event("invoice.paid", {"id": "in_1", "object": "invoice"}))
        r = client.post("/billing/webhook", content=payload, headers={"stripe-signature": signature})
        assert r.status_code == 500
    finally:
        app.dependency_overrides.clear()
    with sf() as s:
        [mail] = s.query(EmailOutbox).filter_by(template="admin_alert").all()
        assert mail.context["kind"] == "stripe_webhook" and "invoice.paid" in mail.context["text"]
```

(`event(type_, obj)` et `signed(payload) -> (corps, en-tête)` sont les fonctions de `tests/stripe_fakes.py` ; la
fixture `fake_stripe` règle `CF_STRIPE_WEBHOOK_SECRET=whsec_test`. Ne pas modifier `stripe_fakes.py` ici.)

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_notifications.py tests/test_alerts.py` — attendu :
`ImportError`.

- [ ] **Étape 3 : notifications** — `clipfactory/notifications.py` :

```python
"""E-mails déclenchés par le pipeline et les crédits (spec D4 §4) : « clips prêts » (une fois par vidéo,
désactivable) et « crédits bas » (solde du mois sous 10 % du quota, une fois par période d'abonnement)."""
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory import mailer, site_links
from clipfactory.db.models import AppUser, Clip, ClipState, CreditBalance, CreditEntry, CreditKind, Subscription, Video

LOW_RATIO = 0.10


def clips_ready(s: Session, video: Video) -> bool:
    """Vidéo terminée : marquée « notifiée » dans tous les cas (un nouveau rendu ne renvoie rien), e-mail si le compte
    le veut et qu'au moins un clip n'est pas rejeté."""
    if video.notified_at is not None or video.owner_id is None:
        return False
    video.notified_at = datetime.now(timezone.utc)
    owner = s.get(AppUser, video.owner_id)
    n = s.scalar(select(func.count()).select_from(Clip)
                 .where(Clip.video_id == video.id, Clip.state != ClipState.AUTO_REJECTED))
    if not owner.notify_clips_ready or n == 0:
        return False
    mailer.queue(s, owner.email, "clips_ready", owner.locale, username=owner.username, title=video.title or "—",
                 count=n, link=site_links.link("clips", owner.locale),
                 settings_link=site_links.link("settings", owner.locale, onglet="notifications"))
    return True


def monthly_quota(s: Session, user_id: int) -> int:
    """Quota de la période : octrois du mois depuis la dernière remise à zéro (renouvellement + formules supérieures)."""
    last_reset = s.scalar(select(func.max(CreditEntry.id)).where(
        CreditEntry.user_id == user_id, CreditEntry.kind == CreditKind.EXPIRE_MONTHLY))
    q = select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
        CreditEntry.user_id == user_id, CreditEntry.kind == CreditKind.GRANT_MONTHLY)
    if last_reset is not None:
        q = q.where(CreditEntry.id > last_reset)
    return int(s.scalar(q))


def _date(d: datetime, locale: str) -> str:
    return d.strftime("%d/%m/%Y") if locale != "en" else d.strftime("%Y-%m-%d")


def low_credits(s: Session, user_id: int, monthly_left: int) -> bool:
    sub = s.scalar(select(Subscription).where(Subscription.user_id == user_id))
    if sub is None or sub.status != "active" or sub.current_period_end is None:
        return False
    quota = monthly_quota(s, user_id)
    if quota <= 0 or monthly_left >= LOW_RATIO * quota or sub.low_credits_period_end == sub.current_period_end:
        return False
    sub.low_credits_period_end = sub.current_period_end
    user = s.get(AppUser, user_id)
    bal = s.get(CreditBalance, user_id)
    mailer.queue(s, user.email, "low_credits", user.locale, username=user.username, remaining=monthly_left,
                 quota=quota, pack=bal.pack if bal else 0, renew_date=_date(sub.current_period_end, user.locale),
                 link=site_links.link("settings", user.locale, onglet="billing"))
    return True
```

- [ ] **Étape 4 : branchements**

`clipfactory/pipeline/graph.py`, dans `update_video_state`, remplacer la dernière ligne par :

```python
    previous = video.state
    video.state = VideoState.DONE if n_open == 0 else VideoState.PROCESSING
    if video.state == VideoState.DONE and previous != VideoState.DONE:
        from clipfactory.notifications import clips_ready
        clips_ready(s, video)
```

`clipfactory/credits.py`, à la fin de `reserve` (après le prélèvement sur les packs, hors compte sans limite) :

```python
    from clipfactory.notifications import low_credits
    low_credits(s, user.id, bal.monthly)
```

`clipfactory/api/billing.py`, route `webhook`, remplacer la fonction interne `process` par :

```python
    def process() -> bool:
        try:
            new = billing.handle_event(s, event)
            s.commit()
            return new
        except Exception as e:
            s.rollback()   # 500 : Stripe renverra l'événement
            try:
                alerts.admin_alert(s, "stripe_webhook", f"{event.get('type')} {event.get('id')} : {e!r}")
                s.commit()
            except Exception:
                log.exception("alerte du webhook Stripe")
            raise
```

(import `from clipfactory import alerts, billing, credits`).

- [ ] **Étape 5 : alertes** — `clipfactory/alerts.py` :

```python
"""Alertes à l'administrateur (CF_ADMIN_EMAIL, spec D4 §7) : plus de 5 tâches en échec définitif en une heure,
webhook Stripe en erreur, sauvegarde échouée. Au plus une alerte par sujet et par heure (trace : les e-mails
`admin_alert` de la file). Le même fil fait le ménage des tables de passage (limites, liens, e-mails envoyés)."""
import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import mailer, ratelimit
from clipfactory.accounts import purge_tokens
from clipfactory.db.models import EmailOutbox, Task, TaskState
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.alerts")
THROTTLE = timedelta(hours=1)
FAILED_TASKS_PER_HOUR = 5


def admin_alert(s: Session, kind: str, text: str) -> bool:
    to = get_settings().admin_email
    if not to:
        log.warning("alerte %s (CF_ADMIN_EMAIL vide, rien n'est envoyé) : %s", kind, text)
        return False
    since = datetime.now(timezone.utc) - THROTTLE
    recent = s.scalar(select(EmailOutbox.id).where(
        EmailOutbox.template == "admin_alert", EmailOutbox.context["kind"].astext == kind,
        EmailOutbox.created_at > since).limit(1))
    if recent is not None:
        return False
    mailer.queue(s, to, "admin_alert", "fr", kind=kind, text=text[:3000],
                 when=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    return True


def check_failed_tasks(s: Session, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    n = s.scalar(select(func.count()).select_from(Task).where(
        Task.state == TaskState.FAILED, Task.finished_at > now - timedelta(hours=1)))
    if n <= FAILED_TASKS_PER_HOUR:
        return False
    return admin_alert(s, "failed_tasks", f"{n} tâches en échec définitif depuis une heure. Détail : "
                                          f"docker compose exec api clip status (ou GET /tasks?state=failed).")


def housekeeping(s: Session) -> None:
    ratelimit.purge(s)
    purge_tokens(s)
    mailer.purge_sent(s)


def watch(sf: sessionmaker[Session], interval_s: float = 300) -> None:
    while True:
        try:
            with sf() as s:
                check_failed_tasks(s)
                housekeeping(s)
                s.commit()
        except Exception:
            log.exception("surveillance")
        time.sleep(interval_s)
```

`clipfactory/workers/run.py` (rôle io) : `ThreadPoolExecutor(settings.io_concurrency + 3)` et, après
`pool.submit(deliver_loop, sf)`, `pool.submit(watch, sf)` (import `from clipfactory.alerts import watch`).

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_notifications.py tests/test_alerts.py tests/test_credits.py
tests/pipeline tests/api/test_billing_api.py tests/test_worker.py` — attendu : tout passe (les tests de D3 sur
`reserve` restent verts : sans abonnement, `low_credits` ne fait rien).

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/notifications.py clipfactory/alerts.py clipfactory/pipeline/graph.py clipfactory/credits.py \
  clipfactory/api/billing.py clipfactory/workers/run.py tests/test_notifications.py tests/test_alerts.py
git commit -m "feat(emails): clips prêts, crédits bas et alertes de l'administrateur"
```

---
### Tâche 7 : identité légale (`config/legal.yaml`, `GET /legal`) et case de renonciation au Checkout

**Dépend de :** T2 (ordre de la file). **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `config/legal.yaml`, `clipfactory/legal.py`, `tests/test_legal.py`
- Modifier : `clipfactory/api/me.py`, `clipfactory/billing.py`, `tests/test_billing.py`

**Interfaces :**
- Produit (`clipfactory.legal`) : `Editeur`, `Hebergeur(id, nom, adresse, site)`, `Mediateur(nom, site)`,
  `LegalInfo(version, editeur, hebergeurs, mediateur)`, `load_legal(config_dir) -> LegalInfo` (lève `ValueError` si
  le fichier manque ou est invalide).
- Produit (route publique) : `GET /legal` → `{"version", "editeur": {"denomination", "forme", "siren", "siret",
  "adresse", "email_contact", "directeur_publication", "tva"}, "hebergeurs": [{"id", "nom", "adresse", "site"}],
  "mediateur": {"nom", "site"}}`.
- Produit (`clipfactory.billing`) : `CHECKOUT_TERMS`, `checkout_terms(locale) -> str` ; chaque session Checkout
  porte `consent_collection.terms_of_service = "required"` et le texte de renonciation (avec lien vers les CGV).
- Les valeurs de l'éditeur viennent de la fiche société.com (SIREN 102 574 902, relevée le 2026-10-03) ; elles sont
  **validées par l'utilisateur à la tâche 19** (seul fichier à modifier).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_legal.py` :

```python
import re
from pathlib import Path

import pytest

from clipfactory.legal import load_legal

CONFIG = Path(__file__).resolve().parents[1] / "config"


def test_shipped_legal_file_is_complete():
    info = load_legal(CONFIG)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", info.version)
    e = info.editeur
    siren = e.siren.replace(" ", "")
    assert re.fullmatch(r"\d{9}", siren) and e.siret.replace(" ", "").startswith(siren)
    assert len(e.siret.replace(" ", "")) == 14
    assert "@" in e.email_contact and e.adresse and e.directeur_publication and e.denomination
    assert "293 B" in e.tva
    assert {h.id for h in info.hebergeurs} == {"hostinger", "cloudflare", "runpod"}


def test_invalid_or_missing_file_fails(tmp_path):
    with pytest.raises(ValueError):
        load_legal(tmp_path)
    (tmp_path / "legal.yaml").write_text("version: x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_legal(tmp_path)


def test_legal_route(sf, data_dir):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app
    body = TestClient(app).get("/legal").json()
    assert body["editeur"]["siren"] == load_legal(CONFIG).editeur.siren
    assert body["version"] and {h["id"] for h in body["hebergeurs"]} == {"hostinger", "cloudflare", "runpod"}
```

`tests/test_billing.py` (D3), ajouter :

```python
@pytest.mark.parametrize("locale, waiver, link", [
    ("fr", "je renonce à mon droit de rétractation", "(http://localhost:3010/fr/cgv)"),
    ("en", "waive my right of withdrawal", "(http://localhost:3010/en/terms)"),
])
def test_checkout_requires_terms_and_waiver(session, fake_stripe, locale, waiver, link):
    u = make_user(session, locale=locale)
    url = billing.checkout_url(session, u, plan="clippeur")
    p = fake_stripe.sessions[url.rsplit("/", 1)[1]]
    assert p["consent_collection"] == {"terms_of_service": "required"}
    message = p["custom_text"]["terms_of_service_acceptance"]["message"]
    assert waiver in message and link in message
```

(`make_user(s, name="moi", locale="fr")` est l'aide de `tests/test_billing.py` ; `fake_stripe.sessions[id]` garde
les paramètres de `create_checkout`.)

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_legal.py tests/test_billing.py` — attendu : `ImportError` sur
`clipfactory.legal`, `KeyError: 'consent_collection'`.

- [ ] **Étape 3 : fichier de l'éditeur** — `config/legal.yaml` :

```yaml
# Identité de l'éditeur et prestataires : pages légales du site (GET /legal), version des CGU/CGV acceptée à
# l'inscription. Source : fiche société.com de la micro-entreprise (SIREN 102 574 902), relevée le 2026-10-03.
# À VALIDER PAR L'EXPLOITANT (plan D4, tâche 19) avant la mise en ligne. Toute correction se fait ici, et seulement ici.
version: "2026-10-03"          # changer la date à chaque modification des CGU/CGV (gardée en base à l'inscription)
editeur:
  denomination: "Elies Hariate EI"            # fiche : « MONSIEUR ELIES HARIATE » ; mention EI obligatoire
  forme: "entrepreneur individuel (micro-entreprise)"
  siren: "102 574 902"
  siret: "102 574 902 00015"
  adresse: "45 rue Léon Gambetta, 59188 Saint-Aubert, France"
  email_contact: "elieshariate@outlook.fr"           # à créer (ou remplacer) à la tâche 19
  directeur_publication: "Elies Hariate"
  tva: "TVA non applicable, art. 293 B du CGI"
hebergeurs:
  - id: hostinger
    nom: "Hostinger International Ltd"
    adresse: "61 Lordou Vironos Street, 6023 Larnaca, Chypre"    # à vérifier (tâche 19)
    site: "https://www.hostinger.fr"
  - id: cloudflare
    nom: "Cloudflare, Inc."
    adresse: "101 Townsend Street, San Francisco, CA 94107, États-Unis"   # à vérifier (tâche 19)
    site: "https://www.cloudflare.com"
  - id: runpod
    nom: "RunPod"
    adresse: null                                                 # à compléter (tâche 19)
    site: "https://www.runpod.io"
mediateur:                     # médiateur de la consommation : obligatoire avant l'ouverture (tâche 19)
  nom: null
  site: null
```

- [ ] **Étape 4 : code** — `clipfactory/legal.py` :

```python
"""Identité de l'éditeur et prestataires (config/legal.yaml) : pages légales du site (route GET /legal) et version
des CGU/CGV acceptée à l'inscription. Pas de valeur par défaut : un fichier absent ou incomplet est une erreur."""
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError


class Editeur(BaseModel):
    denomination: str = Field(min_length=1)
    forme: str = Field(min_length=1)
    siren: str = Field(pattern=r"^\d{3} ?\d{3} ?\d{3}$")
    siret: str = Field(pattern=r"^\d{3} ?\d{3} ?\d{3} ?\d{5}$")
    adresse: str = Field(min_length=1)
    email_contact: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    directeur_publication: str = Field(min_length=1)
    tva: str = Field(min_length=1)


class Hebergeur(BaseModel):
    id: Literal["hostinger", "cloudflare", "runpod"]
    nom: str = Field(min_length=1)
    adresse: str | None = None
    site: str = Field(pattern=r"^https://")


class Mediateur(BaseModel):
    nom: str | None = None
    site: str | None = None


class LegalInfo(BaseModel):
    version: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    editeur: Editeur
    hebergeurs: list[Hebergeur]
    mediateur: Mediateur = Mediateur()


def load_legal(config_dir: Path) -> LegalInfo:
    path = config_dir / "legal.yaml"
    try:
        return LegalInfo.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (OSError, yaml.YAMLError, ValidationError) as e:
        raise ValueError(f"config/legal.yaml absent ou invalide : {e}") from e
```

`clipfactory/api/me.py` (à côté de `/landing`) :

```python
@router.get("/legal")
def legal() -> dict:
    """Identité de l'éditeur et prestataires, lus par les pages légales du site."""
    return load_legal(get_settings().config_dir).model_dump()
```

(import `from clipfactory.legal import load_legal`).

`clipfactory/billing.py`, après `FOOTER` :

```python
# Case obligatoire du Checkout (texte personnalisé de Stripe, lien Markdown vers les CGV) : exécution immédiate et
# renonciation au droit de rétractation (spec D4 §5 ; art. L221-25 et L221-28 du Code de la consommation)
CHECKOUT_TERMS = {
    "fr": "Je demande l'exécution immédiate du service et je renonce à mon droit de rétractation dès l'utilisation "
          "de mes crédits. J'accepte les [CGU/CGV]({terms}).",
    "en": "I request immediate performance of the service and waive my right of withdrawal as soon as I use my "
          "credits. I accept the [Terms of service]({terms}).",
}


def checkout_terms(locale: str) -> str:
    loc = locale if locale in CHECKOUT_TERMS else "fr"
    return CHECKOUT_TERMS[loc].format(terms=f"{_site()}/{loc}/{'cgv' if loc == 'fr' else 'terms'}")
```

et dans `checkout_url`, ajouter au dictionnaire `params` :

```python
        "consent_collection": {"terms_of_service": "required"},
        "custom_text": {"terms_of_service_acceptance": {"message": checkout_terms(loc)}},
```

Stripe exige l'adresse des CGV dans les « Public details » du compte pour `consent_collection` : réglé avec
l'utilisateur à la tâche 20 (en mode test) et 23 (mode réel). Le faux Stripe ne la vérifie pas.

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_legal.py tests/test_billing.py` — attendu : tout passe.

- [ ] **Étape 6 : commit**

```bash
git add config/legal.yaml clipfactory/legal.py clipfactory/api/me.py clipfactory/billing.py tests/test_legal.py \
  tests/test_billing.py
git commit -m "feat(legal): identité de l'éditeur et renonciation au Checkout"
```

---

### Tâche 8 : suppression du compte depuis les paramètres

**Dépend de :** T3, T5, T6. **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/account_deletion.py`, `tests/api/test_delete_account.py`
- Modifier : `clipfactory/api/account.py`, `tests/stripe_fakes.py`

**Interfaces :**
- Consomme (D3, déjà en place) : `billing.cancel_for_deletion(s, user_id)` (résilie tout de suite l'abonnement
  `active`/`past_due` par `api.cancel_subscription` ; lève `BillingUnavailable` si Stripe ne répond pas),
  `FakeStripe.cancel_subscription` (appel noté dans `calls`).
- Produit (`tests.stripe_fakes.FakeStripe`) : attribut `fail_cancel = False` (vrai → `BillingUnavailable`).
- Produit (`clipfactory.account_deletion`) : `busy(s, user_id) -> bool` (une tâche ouverte sur une vidéo ou un clip
  du compte), `delete_account(s, user) -> None` (ne valide pas ; lève `billing.BillingUnavailable` ou
  `blobstore.StorageUnavailable` avant toute suppression en base).
- Produit (route) : `DELETE /me {password}` → 204 (cookie effacé) ; 400 `Mot de passe incorrect` ; 429 après 5
  échecs en 15 min ; 409 `{"code": "videos_processing"}` tant qu'une vidéo est en traitement ; 503
  `{"code": "billing_unavailable"}` ou `Stockage indisponible, réessaie dans un instant`.
- `DELETE /admin/users/{email}` (D3) reste inchangée.

- [ ] **Étape 1 : faux Stripe** — dans `tests/stripe_fakes.py`, classe `FakeStripe` : ajouter
  `self.fail_cancel = False` dans `__init__` et compléter la méthode **existante** `cancel_subscription` :

```python
    def cancel_subscription(self, subscription_id):
        self.calls.append(("cancel_subscription", subscription_id))
        if self.fail_cancel:
            raise billing.BillingUnavailable("Stripe : panne simulée")
```

- [ ] **Étape 2 : tests (ils échouent)** — `tests/api/test_delete_account.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Clip, Moment, Subscription, Task, UsageCost, UserSession, Video
from tests.api.conftest import ORIGIN, login, make_user
from tests.stripe_fakes import fake_stripe  # noqa: F401


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def owned_video(sf, store, profile_id: int, email: str) -> int:
    with sf() as s:
        user = s.query(AppUser).filter_by(email=email).one()
        v = Video(profile_id=profile_id, owner_id=user.id, title="v")
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=5, score=8, hook="h", reason="r", title_idea="t", flags=[],
                   selected=True, prompt_version="v1")
        s.add(m)
        s.flush()
        s.add(Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=5, state="to_review"))
        s.add(UsageCost(user_id=user.id, video_id=v.id, kind="ingest", duration_ms=10, worker="local", gpu_eur=0,
                        brain_input_tokens=0, brain_output_tokens=0, brain_eur=0))
        s.commit()
        store.put_bytes(f"videos/{v.id}/source.mp4", b"x")
        store.put_bytes(f"videos/{v.id}/clips/1/renders/classic.mp4", b"x")
        return v.id


def test_delete_account_removes_only_own_data(client, sf, store, profile, fake_stripe):
    make_user(sf, "moi@ex.fr")
    make_user(sf, "autre@ex.fr")
    mine, theirs = owned_video(sf, store, profile.id, "moi@ex.fr"), owned_video(sf, store, profile.id, "autre@ex.fr")
    with sf() as s:
        me = s.query(AppUser).filter_by(email="moi@ex.fr").one()
        s.add(Subscription(user_id=me.id, stripe_customer_id="cus_moi", stripe_subscription_id="sub_moi",
                           plan="clippeur", status="active"))
        s.commit()
        my_id = me.id
    store.put_bytes(f"uploads/{my_id}/{'a' * 32}.mp4", b"x")
    login(client, "moi@ex.fr")
    r = client.request("DELETE", "/me", json={"password": "mauvais!!"})
    assert r.status_code == 400 and list(store.list_keys(f"videos/{mine}/"))
    r = client.request("DELETE", "/me", json={"password": "motdepasse"})
    assert r.status_code == 204 and "cf_session=" in r.headers["set-cookie"]
    assert ("cancel_subscription", "sub_moi") in fake_stripe.calls
    with sf() as s:
        assert [u.email for u in s.query(AppUser)] == ["autre@ex.fr"]
        assert [v.id for v in s.query(Video)] == [theirs]
        assert s.query(Subscription).count() == 0 and s.query(UserSession).count() == 0
        costs = {c.video_id: c.user_id for c in s.query(UsageCost)}
        assert costs[mine] is None and costs[theirs] is not None        # coûts gardés, anonymisés
    assert list(store.list_keys(f"videos/{mine}/")) == [] and list(store.list_keys(f"uploads/{my_id}/")) == []
    assert len(list(store.list_keys(f"videos/{theirs}/"))) == 2
    assert client.get("/me").status_code == 401


def test_delete_account_stripe_failure_keeps_everything(client, sf, store, profile, fake_stripe):
    make_user(sf, "moi@ex.fr")
    mine = owned_video(sf, store, profile.id, "moi@ex.fr")
    with sf() as s:
        me = s.query(AppUser).one()
        s.add(Subscription(user_id=me.id, stripe_customer_id="cus_moi", stripe_subscription_id="sub_moi",
                           plan="pro", status="active"))
        s.commit()
    fake_stripe.fail_cancel = True
    login(client, "moi@ex.fr")
    r = client.request("DELETE", "/me", json={"password": "motdepasse"})
    assert r.status_code == 503 and r.json()["detail"] == {"code": "billing_unavailable"}
    with sf() as s:
        assert s.query(AppUser).count() == 1 and s.query(Video).count() == 1
    assert len(list(store.list_keys(f"videos/{mine}/"))) == 2
    assert client.get("/me").status_code == 200


def test_delete_account_refused_while_a_video_is_processing(client, sf, store, profile, fake_stripe):
    make_user(sf, "moi@ex.fr")
    mine = owned_video(sf, store, profile.id, "moi@ex.fr")
    with sf() as s:
        clip_id = s.query(Clip).filter_by(video_id=mine).one().id
        s.add(Task(kind="render", clip_id=clip_id, payload={"chain": False}))      # rendu lancé depuis l'éditeur
        s.commit()
    login(client, "moi@ex.fr")
    r = client.request("DELETE", "/me", json={"password": "motdepasse"})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "videos_processing"}
    with sf() as s:
        assert s.query(AppUser).count() == 1 and s.query(Video).count() == 1
    assert len(list(store.list_keys(f"videos/{mine}/"))) == 2 and fake_stripe.calls == []


def test_delete_account_without_subscription_and_limits(client, sf, store, fake_stripe):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    assert TestClient(app).request("DELETE", "/me", json={"password": "motdepasse"}).status_code == 401
    for _ in range(5):
        assert client.request("DELETE", "/me", json={"password": "mauvais!!"}).status_code == 400
    assert client.request("DELETE", "/me", json={"password": "motdepasse"}).status_code == 429
    assert not [c for c in fake_stripe.calls if c[0] == "cancel_subscription"]
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/api/test_delete_account.py` — attendu : 405 sur `DELETE /me`.

- [ ] **Étape 4 : code**

(`StripeApi.cancel_subscription` et `billing.cancel_for_deletion` existent déjà dans D3 : ne pas les recréer.)

`clipfactory/account_deletion.py` :

```python
"""Suppression d'un compte par son titulaire (spec D4 §5). Refusée tant qu'une tâche tourne sur une vidéo du compte
(elle écrirait des fichiers après la suppression). Ordre : abonnement résilié chez Stripe (en échec, rien n'est
supprimé), fichiers du stockage (vidéos du compte, envois), puis base (vidéos, puis compte : sessions, retours,
jetons, crédits, abonnement suivent en cascade). Restent : factures chez Stripe (obligation légale) et coûts par
tâche, anonymisés. L'appelant valide la transaction."""
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from clipfactory import billing, blobstore
from clipfactory.db.models import AppUser, EmailOutbox, LoginAttempt, UsageCost, Video
from clipfactory.pipeline.cleanup import has_open_tasks
from clipfactory.storage import upload_key, video_prefix


def busy(s: Session, user_id: int) -> bool:
    return any(has_open_tasks(s, vid) for vid in s.scalars(select(Video.id).where(Video.owner_id == user_id)))


def delete_account(s: Session, user: AppUser) -> None:
    billing.cancel_for_deletion(s, user.id)          # Stripe d'abord : en échec, BillingUnavailable, rien de supprimé
    video_ids = list(s.scalars(select(Video.id).where(Video.owner_id == user.id)))
    for video_id in video_ids:
        blobstore.delete_prefix(video_prefix(video_id))
    blobstore.delete_prefix(upload_key(user.id, ""))
    s.execute(update(UsageCost).where(UsageCost.user_id == user.id).values(user_id=None))
    if video_ids:
        s.execute(update(Video).where(Video.duplicate_of.in_(video_ids)).values(duplicate_of=None))
        s.execute(delete(Video).where(Video.id.in_(video_ids)))      # moments, clips, rendus, tâches en cascade
    s.execute(delete(EmailOutbox).where(EmailOutbox.to_email == user.email))
    s.execute(delete(LoginAttempt).where(LoginAttempt.email == user.email))
    s.delete(user)
```

`clipfactory/api/account.py` : imports `from fastapi import APIRouter, HTTPException, Request, Response`, `from
clipfactory import billing, blobstore` et `from clipfactory.account_deletion import busy, delete_account`, puis :

```python
class DeleteIn(BaseModel):
    password: str = Field(max_length=128)


@router.delete("/me", status_code=204)
def delete_me(body: DeleteIn, request: Request, s: SessionDep, response: Response) -> None:
    """Suppression définitive du compte, confirmée par le mot de passe."""
    user = current_user(request, s)
    key = f"u{user.id}"
    if ratelimit.over(s, "account_delete_user", key):
        raise ratelimit.too_many("account_delete_user")
    if not verify_password(user.password_hash, body.password):
        ratelimit.record(s, "account_delete_user", key)
        s.commit()
        raise HTTPException(400, "Mot de passe incorrect")
    if busy(s, user.id):
        raise HTTPException(409, {"code": "videos_processing"})
    try:
        delete_account(s, user)
    except billing.BillingUnavailable:
        s.rollback()
        raise HTTPException(503, {"code": "billing_unavailable"})
    except blobstore.StorageUnavailable:
        s.rollback()
        raise HTTPException(503, "Stockage indisponible, réessaie dans un instant")
    s.commit()
    response.delete_cookie(COOKIE, path="/")
```

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/api tests/test_billing.py` — attendu : tout passe.

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/account_deletion.py clipfactory/api/account.py tests/stripe_fakes.py \
  tests/api/test_delete_account.py
git commit -m "feat(comptes): suppression du compte par son titulaire"
```

---

### Tâche 9a : route `GET /health`

**Dépend de :** T1, T4 (ordre de la file). **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/api/health.py`, `tests/api/test_health.py`
- Modifier : `clipfactory/api/app.py`, `clipfactory/blobstore.py`

**Interfaces :**
- Produit (`clipfactory.blobstore`) : `ping() -> bool` (jamais d'exception).
- Produit (route publique) : `GET /health` → 200 `{"status": "ok", "db": true, "storage": true,
  "oldest_pending_s": int}` ; 503 `{"status": "error", …}` si la base ou le stockage ne répond pas. L'âge de la plus
  vieille tâche en attente (prête à partir) est informatif : le worker GPU peut être éteint (D2).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/api/test_health.py` :

```python
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory import blobstore
from clipfactory.api.app import app, get_session
from clipfactory.db.models import Task


@pytest.fixture
def client(sf, data_dir):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_ok_and_oldest_pending(client, sf):
    assert client.get("/health").json() == {"status": "ok", "db": True, "storage": True, "oldest_pending_s": 0}
    with sf() as s:
        now = datetime.now(timezone.utc)
        s.add_all([Task(kind="render", created_at=now - timedelta(minutes=10)),
                   Task(kind="render", created_at=now - timedelta(hours=5), not_before=now + timedelta(hours=1)),
                   Task(kind="render", state="done", created_at=now - timedelta(days=1))])
        s.commit()
    oldest = client.get("/health").json()["oldest_pending_s"]
    assert 595 <= oldest <= 660            # la tâche reportée et la tâche finie ne comptent pas


def test_health_503_when_storage_down(client, monkeypatch):
    monkeypatch.setattr(blobstore, "ping", lambda: False)
    r = client.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "error" and r.json()["storage"] is False


def test_ping(store):
    assert blobstore.ping() is True
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/api/test_health.py` — attendu : 404.

- [ ] **Étape 3 : code**

`clipfactory/blobstore.py`, après `ensure_bucket` :

```python
def ping() -> bool:
    """Le bucket répond (surveillance, /health) ; ne lève jamais."""
    try:
        _s3().head_bucket(Bucket=_bucket())
        return True
    except Exception:
        return False
```

`clipfactory/api/health.py` :

```python
"""État du service pour la surveillance externe et deploy.sh (spec D4 §7) : base, stockage, âge de la plus vieille
tâche en attente. Public, sans donnée personnelle."""
from datetime import datetime, timezone

from fastapi import APIRouter, Response
from sqlalchemy import func, or_, select, text

from clipfactory import blobstore
from clipfactory.api.deps import SessionDep
from clipfactory.db.models import Task, TaskState

router = APIRouter()


@router.get("/health")
def health(s: SessionDep, response: Response) -> dict:
    db = True
    oldest = None
    try:
        s.execute(text("SELECT 1"))
        now = datetime.now(timezone.utc)
        created = s.scalar(select(func.min(Task.created_at)).where(
            Task.state == TaskState.PENDING, or_(Task.not_before.is_(None), Task.not_before <= now)))
        oldest = round((now - created).total_seconds()) if created else 0
    except Exception:
        db = False
        s.rollback()
    storage = blobstore.ping()
    ok = db and storage
    if not ok:
        response.status_code = 503
    return {"status": "ok" if ok else "error", "db": db, "storage": storage, "oldest_pending_s": oldest}
```

`clipfactory/api/app.py`, avec les autres routeurs : `from clipfactory.api.health import router as health_router  #
noqa: E402` et `app.include_router(health_router)`.

- [ ] **Étape 4 : lancer les tests**

`docker compose run --rm test pytest -q tests/api/test_health.py tests/test_blobstore.py` — attendu : tout passe.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/api/health.py clipfactory/api/app.py clipfactory/blobstore.py tests/api/test_health.py
git commit -m "feat(api): route /health pour la surveillance"
```

---

### Tâche 9b : sauvegarde nocturne de la base vers R2, restauration

**Dépend de :** T1, T6 (`alerts.admin_alert`), T8. **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `clipfactory/backup.py`, `scripts/restore.sh`, `tests/test_backup.py`
- Modifier : `docker/app.Dockerfile`, `pyproject.toml`

**Interfaces :**
- Produit (`clipfactory.backup`) : `BackupError`, `BackupInfo(key, size, last_modified)`, `run_backup(label=None,
  now=None) -> str` (clé `db/clip-AAAA-MM-JJTHHMMSSZ[-label].dump`), `list_backups() -> list[BackupInfo]`,
  `find(ref) -> str` (date `AAAA-MM-JJ` : la plus récente du jour, ou clé complète), `restore(ref, database, *,
  production=False) -> str`, `lifecycle_rules(days) -> dict`, `set_lifecycle(days)`, `next_run(now, hour) ->
  datetime` (heure de Paris), `nightly() -> bool` (alerte en cas d'échec), `loop()`, `main(argv)`.
- Ligne de commande (dans le conteneur `backup` ou `api`) : `python -m clipfactory.backup run [--label L] | nightly
  | list | restore <date|clé> --database <nom> [--production] | lifecycle [--days 30] | loop`.
- Script VPS : `scripts/restore.sh <AAAA-MM-JJ> [--production]`, `scripts/restore.sh --liste`.
- Image `app` (dev, tests) : `postgresql-client-16` (dépôt PGDG). Dépendance `tzdata`.

- [ ] **Étape 1 : image et dépendance**

`pyproject.toml` : ajouter `"tzdata>=2024.1",` à la fin de `dependencies`.

`docker/app.Dockerfile`, après le premier `RUN apt-get …` :

```dockerfile
# pg_dump / pg_restore de la même version majeure que le serveur (PostgreSQL 16) pour les sauvegardes
RUN apt-get update && apt-get install -y --no-install-recommends gnupg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
```

Puis `docker compose build api worker-io test minio-init` et vérifier : `docker compose run --rm test pg_dump --version` →
`pg_dump (PostgreSQL) 16.x`.

- [ ] **Étape 2 : tests (ils échouent)** — `tests/test_backup.py` :

```python
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from clipfactory import backup
from clipfactory.db.models import EmailOutbox
from clipfactory.settings import get_settings

SRC, DST = "clip_backup_src", "clip_backup_dst"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def backup_env(monkeypatch, store):
    url = make_url(get_settings().database_url)
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as c:
        for db in (SRC, DST):
            c.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
            c.execute(text(f"CREATE DATABASE {db}"))
    src = create_engine(url.set(database=SRC))
    with src.begin() as c:
        c.execute(text("CREATE TABLE t (id int PRIMARY KEY, v text)"))
        c.execute(text("INSERT INTO t SELECT g, 'ligne ' || g FROM generate_series(1, 50) g"))
    src.dispose()
    monkeypatch.setenv("CF_DATABASE_URL", url.set(database=SRC).render_as_string(hide_password=False))
    monkeypatch.setenv("CF_BACKUP_BUCKET", "clipy-test-backups")
    get_settings.cache_clear()
    client = backup._client()
    backup._ensure_bucket(client)
    for info in backup.list_backups():
        client.delete_object(Bucket="clipy-test-backups", Key=info.key)
    yield url
    get_settings.cache_clear()
    with server.connect() as c:
        for db in (SRC, DST):
            c.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
    server.dispose()


def test_backup_and_restore_on_a_disposable_database(backup_env):
    key = backup.run_backup(now=datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc))
    assert key == "db/clip-2026-10-03T010000Z.dump"
    assert [b.key for b in backup.list_backups()] == [key] and backup.list_backups()[0].size > 0
    assert backup.find("2026-10-03") == key and backup.find(key) == key
    assert backup.restore("2026-10-03", DST) == key
    dst = create_engine(backup_env.set(database=DST))
    with dst.connect() as c:
        assert c.execute(text("SELECT count(*), max(v) FROM t")).one() == (50, "ligne 9")
    dst.dispose()


def test_find_takes_latest_of_the_day_and_labels(backup_env):
    backup.run_backup(now=datetime(2026, 10, 2, 1, 0, tzinfo=timezone.utc))
    late = backup.run_backup(label="predeploy", now=datetime(2026, 10, 2, 18, 30, tzinfo=timezone.utc))
    assert late == "db/clip-2026-10-02T183000Z-predeploy.dump" and backup.find("2026-10-02") == late
    with pytest.raises(backup.BackupError, match="2026-10-05"):
        backup.find("2026-10-05")
    with pytest.raises(backup.BackupError):
        backup.run_backup(label="pas valide !")


def test_restore_refuses_the_live_database_without_flag(backup_env):
    backup.run_backup()
    with pytest.raises(backup.BackupError, match="--production"):
        backup.restore(backup.list_backups()[-1].key, SRC)


def test_nightly_failure_alerts_admin(sf, monkeypatch):
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()

    def boom(**_):
        raise backup.BackupError("pg_dump : connexion refusée")
    monkeypatch.setattr(backup, "run_backup", boom)
    assert backup.nightly() is False
    with sf() as s:
        [mail] = s.query(EmailOutbox).filter_by(template="admin_alert").all()
        assert mail.context["kind"] == "backup" and "connexion refusée" in mail.context["text"]
    get_settings.cache_clear()


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 10, 3, 0, 30, tzinfo=timezone.utc), datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc)),
    (datetime(2026, 10, 24, 2, 0, tzinfo=timezone.utc), datetime(2026, 10, 25, 2, 0, tzinfo=timezone.utc)),  # heure d'hiver
    (datetime(2026, 3, 28, 12, 0, tzinfo=timezone.utc), datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc)),   # heure d'été
])
def test_next_run_is_3am_paris(now, expected):
    assert backup.next_run(now, 3) == expected


def test_lifecycle_rules():
    assert backup.lifecycle_rules(30) == {"Rules": [{"ID": "clipy-backups-30j", "Status": "Enabled",
                                                     "Filter": {"Prefix": "db/"}, "Expiration": {"Days": 30}}]}


def test_restore_script_syntax_and_help():
    script = ROOT / "scripts" / "restore.sh"
    assert subprocess.run(["bash", "-n", str(script)]).returncode == 0
    out = subprocess.run(["bash", str(script), "--help"], capture_output=True, text=True)
    assert out.returncode == 0 and "--production" in out.stdout and "clip_restore_check" in out.stdout
```

Le test `test_nightly_failure_alerts_admin` écrit dans la base de test par `session_factory()` (même base que la
fixture `sf` : `CF_DATABASE_URL` = `CF_TEST_DATABASE_URL` dans le service `test`).

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_backup.py` — attendu : `ImportError`.

- [ ] **Étape 4 : code** — `clipfactory/backup.py` :

```python
"""Sauvegarde de la base (spec D4 §7) : pg_dump chaque nuit à 3 h (Paris), format compressé de pg_restore, envoyé
dans le bucket des sauvegardes (R2 `clipy-backups`, clé dédiée ; en local, bucket du serveur S3 de Compose). Les
sauvegardes sont gardées 30 jours (règle de cycle de vie du bucket, préfixe db/). Restauration : `restore.sh`.

    python -m clipfactory.backup run [--label predeploy]   sauvegarde maintenant
    python -m clipfactory.backup nightly                  idem, avec alerte à l'administrateur en cas d'échec
    python -m clipfactory.backup list
    python -m clipfactory.backup restore <AAAA-MM-JJ|clé> --database <nom> [--production]
    python -m clipfactory.backup lifecycle [--days 30]
    python -m clipfactory.backup loop                      service `backup` de compose.prod.yaml
"""
import argparse
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError
from sqlalchemy.engine import make_url

from clipfactory import blobstore
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.backup")
PARIS = ZoneInfo("Europe/Paris")
PREFIX = "db/"
LABEL = re.compile(r"^[a-z0-9-]{1,20}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class BackupInfo:
    key: str
    size: int
    last_modified: datetime


def _client():
    st = get_settings()
    return blobstore._client(st.s3_endpoint, st.s3_region, st.backup_access_key_id or st.s3_access_key_id,
                             st.backup_secret_access_key or st.s3_secret_access_key)


def _bucket() -> str:
    return get_settings().backup_bucket


def _ensure_bucket(client) -> None:
    try:
        client.head_bucket(Bucket=_bucket())
    except ClientError:
        if get_settings().env == "prod":       # R2 : bucket créé dans Cloudflare (tâche 20), jamais par le code
            raise BackupError(f"bucket {_bucket()} introuvable ou clé sans droit")
        client.create_bucket(Bucket=_bucket())


def _pg(database_url: str) -> tuple[list[str], dict]:
    """Arguments de connexion et environnement (mot de passe hors de la ligne de commande)."""
    u = make_url(database_url)
    args = ["-h", u.host or "db", "-p", str(u.port or 5432), "-U", u.username or "clip"]
    return args, {**os.environ, "PGPASSWORD": u.password or ""}


def run_backup(label: str | None = None, now: datetime | None = None) -> str:
    if label is not None and not LABEL.match(label):
        raise BackupError(f"étiquette invalide : {label!r} (minuscules, chiffres et -, 20 caractères au plus)")
    now = now or datetime.now(timezone.utc)
    key = f"{PREFIX}clip-{now:%Y-%m-%dT%H%M%SZ}{'-' + label if label else ''}.dump"
    url = get_settings().database_url
    args, env = _pg(url)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "clip.dump"
        r = subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--no-privileges", "-f", str(path), *args,
                            "-d", make_url(url).database], env=env, capture_output=True, text=True)
        if r.returncode != 0:
            raise BackupError(f"pg_dump : {r.stderr.strip()[:500]}")
        if path.stat().st_size == 0:
            raise BackupError("pg_dump : fichier vide")
        client = _client()
        _ensure_bucket(client)
        client.upload_file(str(path), _bucket(), key)
        size = path.stat().st_size
    log.info("sauvegarde %s envoyée (%s octets)", key, size)
    return key


def list_backups() -> list[BackupInfo]:
    client = _client()
    out: list[BackupInfo] = []
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=PREFIX):
        out += [BackupInfo(o["Key"], o["Size"], o["LastModified"]) for o in page.get("Contents", [])]
    return sorted(out, key=lambda b: b.key)


def find(ref: str) -> str:
    keys = [b.key for b in list_backups()]
    if ref in keys:
        return ref
    if DATE.match(ref):
        day = [k for k in keys if k.startswith(f"{PREFIX}clip-{ref}T")]
        if day:
            return day[-1]
    raise BackupError(f"aucune sauvegarde pour {ref} (voir : python -m clipfactory.backup list)")


def restore(ref: str, database: str, *, production: bool = False) -> str:
    """Restaure la sauvegarde dans la base `database` (créée vide au préalable) ; la base de production seulement
    avec `production=True` (restore.sh --production arrête d'abord les services)."""
    url = make_url(get_settings().database_url)
    if database == url.database and not production:
        raise BackupError(f"{database} est la base en service : restore.sh --production pour la remplacer")
    key = find(ref)
    args, env = _pg(url.render_as_string(hide_password=False))
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "clip.dump"
        _client().download_file(_bucket(), key, str(path))
        r = subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
                            "--exit-on-error", *args, "-d", database, str(path)], env=env, capture_output=True,
                           text=True)
    if r.returncode != 0:
        raise BackupError(f"pg_restore : {r.stderr.strip()[:500]}")
    log.info("sauvegarde %s restaurée dans %s", key, database)
    return key


def lifecycle_rules(days: int) -> dict:
    return {"Rules": [{"ID": f"clipy-backups-{days}j", "Status": "Enabled", "Filter": {"Prefix": PREFIX},
                       "Expiration": {"Days": days}}]}


def set_lifecycle(days: int) -> None:
    _client().put_bucket_lifecycle_configuration(Bucket=_bucket(), LifecycleConfiguration=lifecycle_rules(days))


def next_run(now: datetime, hour: int) -> datetime:
    local = now.astimezone(PARIS)
    target = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target = (local + timedelta(days=1)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return target.astimezone(timezone.utc)


def _alert(text: str) -> None:
    """Alerte par la file d'e-mails ; si la base ne répond pas (cause probable de l'échec), envoi direct."""
    from clipfactory import alerts, mailer
    try:
        from clipfactory.db.session import session_factory
        with session_factory()() as s:
            alerts.admin_alert(s, "backup", text)
            s.commit()
        return
    except Exception:
        log.exception("alerte de sauvegarde par la file")
    to = get_settings().admin_email
    if to:
        try:
            mailer.send(to, mailer.render("admin_alert", "fr", {
                "kind": "backup", "text": text, "when": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}))
        except Exception:
            log.exception("alerte de sauvegarde directe")


def nightly() -> bool:
    try:
        run_backup()
        return True
    except Exception as e:
        log.exception("sauvegarde échouée")
        _alert(f"Sauvegarde de la base échouée : {e}")
        return False


def loop() -> None:
    hour = get_settings().backup_hour
    while True:
        wait = (next_run(datetime.now(timezone.utc), hour) - datetime.now(timezone.utc)).total_seconds()
        log.info("prochaine sauvegarde dans %.0f s", wait)
        time.sleep(max(1.0, wait))
        nightly()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    get_settings()                                   # en prod : refus si un réglage requis manque
    p = argparse.ArgumentParser(prog="python -m clipfactory.backup")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--label")
    sub.add_parser("nightly")
    sub.add_parser("list")
    rest = sub.add_parser("restore")
    rest.add_argument("ref")
    rest.add_argument("--database", required=True)
    rest.add_argument("--production", action="store_true")
    life = sub.add_parser("lifecycle")
    life.add_argument("--days", type=int, default=get_settings().backup_retention_days)
    sub.add_parser("loop")
    a = p.parse_args(argv)
    try:
        if a.cmd == "run":
            print(run_backup(a.label))
        elif a.cmd == "nightly":
            return 0 if nightly() else 1
        elif a.cmd == "list":
            for b in list_backups():
                print(f"{b.key}  {b.size / 1e6:.1f} Mo  {b.last_modified:%Y-%m-%d %H:%M}")
        elif a.cmd == "restore":
            print(f"restaurée : {restore(a.ref, a.database, production=a.production)}")
        elif a.cmd == "lifecycle":
            try:
                set_lifecycle(a.days)
                print(f"expiration à {a.days} jours (préfixe {PREFIX}) appliquée à {_bucket()}")
            except ClientError:
                print(f"la clé n'a pas le droit de régler le bucket : dans Cloudflare (R2 > {_bucket()} > Settings > "
                      f"Object lifecycle rules), ajouter « supprimer après {a.days} jours », préfixe {PREFIX}")
        elif a.cmd == "loop":
            loop()
    except BackupError as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Étape 5 : script de restauration** — `scripts/restore.sh` (exécutable : `chmod +x`) :

```bash
#!/usr/bin/env bash
# Restauration d'une sauvegarde de la base, à lancer sur le VPS dans /srv/clipy (deploy.sh y copie ce script).
#   ./restore.sh AAAA-MM-JJ               vérification : restaure dans la base jetable clip_restore_check,
#                                         affiche le nombre de comptes, vidéos et clips, puis la supprime
#   ./restore.sh AAAA-MM-JJ --production  remplace la base de production (api, web, worker-io et backup arrêtés
#                                         pendant l'opération ; une sauvegarde « prerestore » est faite avant)
#   ./restore.sh --liste                  sauvegardes disponibles
set -euo pipefail
usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; }
case "${1:-}" in
  ""|-h|--help) usage; exit 0 ;;
  --liste) exec docker compose run --rm -T backup python -m clipfactory.backup list ;;
esac
DATE="$1"; MODE="${2:-}"
[[ "$DATE" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { usage >&2; exit 2; }
psql() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clip -d postgres -c "$1"; }
bk() { docker compose run --rm -T backup python -m clipfactory.backup "$@"; }

if [ "$MODE" = "--production" ]; then
  read -r -p "Remplacer la base de production par la sauvegarde du $DATE ? Taper « oui » : " ok
  [ "$ok" = "oui" ] || { echo "Abandon."; exit 1; }
  bk run --label prerestore
  docker compose stop api web worker-io backup
  psql "DROP DATABASE IF EXISTS clip WITH (FORCE)"
  psql "CREATE DATABASE clip OWNER clip"
  bk restore "$DATE" --database clip --production
  docker compose up -d api web worker-io backup
  echo "Base de production restaurée depuis la sauvegarde du $DATE."
  exit 0
fi
[ -z "$MODE" ] || { usage >&2; exit 2; }
psql "DROP DATABASE IF EXISTS clip_restore_check WITH (FORCE)"
psql "CREATE DATABASE clip_restore_check OWNER clip"
bk restore "$DATE" --database clip_restore_check
docker compose exec -T db psql -U clip -d clip_restore_check -c \
  "SELECT (SELECT count(*) FROM app_user) AS comptes, (SELECT count(*) FROM video) AS videos, (SELECT count(*) FROM clip) AS clips"
psql "DROP DATABASE clip_restore_check WITH (FORCE)"
echo "Vérification réussie : la sauvegarde du $DATE se restaure."
```

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_backup.py` — attendu : tout passe.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/backup.py scripts/restore.sh docker/app.Dockerfile pyproject.toml tests/test_backup.py
git commit -m "feat(sauvegarde): pg_dump nocturne vers R2 et restauration"
```

---
### Tâche 10 : site — textes FR/EN de D4, adresses localisées, liens légaux, types de session

**Dépend de :** rien (contrats d'API fixés dans ce plan). **File du site (1ʳᵉ tâche)** : tourne en même temps que la
file Python ; ne lance aucun `pytest`.

**Fichiers :**
- Créer : `web/src/components/legal/LegalLinks.tsx`, `web/src/components/legal/LegalLinks.test.tsx`
- Modifier : `web/messages/fr.json`, `web/messages/en.json`, `web/src/i18n/messages.test.ts`,
  `web/src/i18n/routing.ts`, `web/src/lib/session.ts`

**Interfaces :**
- Produit (adresses) : `/mentions-legales` (en `/legal-notice`), `/cgv` (en `/terms`), `/confidentialite` (en
  `/privacy`), `/mot-de-passe-oublie` (en `/forgot-password`), `/nouveau-mot-de-passe` (en `/reset-password`),
  `/confirmer-email` (en `/confirm-email`) — identiques à `clipfactory/site_links.PATHS`.
- Produit (messages) : espace de noms `legal` ; clés `auth.terms`, `auth.forgotLink`, `auth.forgot.*`,
  `auth.reset.*`, `auth.confirm.*`, `auth.verifyBanner.*`, `settings.tabs.notifications`, `settings.tabs.account`,
  `settings.notifications.*`, `settings.account.*`, `errors.termsRequired`, `errors.emailUnverified`,
  `errors.passwordWrong`, `errors.invalidToken`, `errors.expiredToken`, `errors.videosProcessing` ; codes d'API
  affichés par les écrans de D3 : `billing.errors.email_unverified` (Checkout), `addVideo.errors.email_unverified`
  et `addVideo.errors.rate_limited` (aperçu, envoi, ajout). Les écrans de D3 lisent déjà `billing.errors.<code>` et
  `addVideo.errors.<code>` : ces clés suffisent, sans modifier leurs composants.
- Produit (`@/lib/session`) : `User.email_verified: boolean`, `User.notify_clips_ready: boolean` ; types `Legal`,
  `LegalHost` ; `getLegal(): Promise<Legal>` (lève `ServiceUnavailable` si l'API ne répond pas).
- Produit (composant) : `LegalLinks({ className? })` — trois liens (mentions, CGU/CGV, confidentialité).

- [ ] **Étape 1 : tests (ils échouent)**

(Le contrôle croisé Python « liens des e-mails = adresses du site », `tests/test_site_links.py`, est écrit à la
tâche 18 : cette tâche du site ne lance aucun `pytest`.)

`web/src/components/legal/LegalLinks.test.tsx` :

```tsx
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

import LegalLinks from "./LegalLinks";

afterEach(cleanup);

it.each([["fr", fr, ["Mentions légales", "CGU / CGV", "Confidentialité"]],
         ["en", en, ["Legal notice", "Terms", "Privacy"]]] as const)("trois liens légaux (%s)", (locale, messages, names) => {
  render(<NextIntlClientProvider locale={locale} messages={messages}><LegalLinks /></NextIntlClientProvider>);
  const links = screen.getAllByRole("link");
  expect(links.map((a) => a.textContent)).toEqual(names);
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["/mentions-legales", "/cgv", "/confidentialite"]);
  expect(screen.getByRole("navigation").getAttribute("aria-label")).toBeTruthy();
});
```

`web/src/i18n/messages.test.ts` : ajouter `"legal"` à la liste `NS`.

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm --no-deps web npm test -- src/components/legal src/i18n` — attendu : échecs (module
absent, espace de noms `legal` manquant).

- [ ] **Étape 3 : adresses** — `web/src/i18n/routing.ts`, dans `pathnames`, ajouter :

```ts
    "/mentions-legales": { fr: "/mentions-legales", en: "/legal-notice" },
    "/cgv": { fr: "/cgv", en: "/terms" },
    "/confidentialite": { fr: "/confidentialite", en: "/privacy" },
    "/mot-de-passe-oublie": { fr: "/mot-de-passe-oublie", en: "/forgot-password" },
    "/nouveau-mot-de-passe": { fr: "/nouveau-mot-de-passe", en: "/reset-password" },
    "/confirmer-email": { fr: "/confirmer-email", en: "/confirm-email" },
```

- [ ] **Étape 4 : textes** — écrire les deux fragments ci-dessous dans `web/messages/d4.fr.json` et
`web/messages/d4.en.json`, les fusionner (le script refuse d'écraser une clé existante), puis supprimer les
fragments :

```bash
for l in fr en; do
docker compose run --rm --no-deps web node -e '
const fs = require("fs"); const [f, p] = process.argv.slice(1);
const a = JSON.parse(fs.readFileSync(f, "utf8")), b = JSON.parse(fs.readFileSync(p, "utf8"));
const merge = (x, y, path) => { for (const k of Object.keys(y)) {
  if (y[k] && typeof y[k] === "object" && x[k] && typeof x[k] === "object") merge(x[k], y[k], path + k + ".");
  else if (k in x) throw new Error("clé déjà présente : " + path + k); else x[k] = y[k]; } };
merge(a, b, ""); fs.writeFileSync(f, JSON.stringify(a, null, 2) + "\n");' messages/$l.json messages/d4.$l.json
done
rm web/messages/d4.fr.json web/messages/d4.en.json
```

Les textes contiennent des variables ICU (`{name}`…) : ne jamais placer une apostrophe juste avant `{` ou `<`
(l'apostrophe y échappe la suite en ICU).

`web/messages/d4.fr.json` :

```json
{
  "auth": {
    "terms": "J'accepte les <terms>CGU/CGV</terms> et la <privacy>politique de confidentialité</privacy>",
    "forgotLink": "Mot de passe oublié ?",
    "forgot": {
      "title": "Mot de passe oublié",
      "subtitle": "Indique l'e-mail de ton compte : nous t'enverrons un lien pour choisir un nouveau mot de passe.",
      "submit": "Envoyer le lien",
      "sent": "Si un compte existe pour cette adresse, un e-mail vient de partir. Le lien est valable 1 heure.",
      "back": "Retour à la connexion"
    },
    "reset": {
      "title": "Nouveau mot de passe",
      "subtitle": "Choisis un nouveau mot de passe. Toutes tes sessions seront fermées.",
      "password": "Nouveau mot de passe",
      "passwordHint": "8 à 128 caractères",
      "confirm": "Confirmer le mot de passe",
      "submit": "Enregistrer le mot de passe",
      "done": "Mot de passe modifié. Connecte-toi avec le nouveau.",
      "toLogin": "Se connecter",
      "missing": "Ce lien est incomplet.",
      "requestNew": "Demander un nouveau lien"
    },
    "confirm": {
      "title": "Confirmation de l'adresse e-mail",
      "checking": "Confirmation en cours…",
      "done": "Ton adresse e-mail est confirmée. Tu peux choisir une formule et ajouter tes vidéos.",
      "toApp": "Aller au tableau de bord",
      "missing": "Ce lien est incomplet."
    },
    "verifyBanner": {
      "text": "Confirme ton adresse e-mail pour payer et ajouter des vidéos : un lien a été envoyé à {email}.",
      "resend": "Renvoyer le lien",
      "sent": "Lien envoyé. Pense à regarder dans les courriers indésirables."
    }
  },
  "settings": {
    "tabs": { "notifications": "Notifications", "account": "Compte" },
    "notifications": {
      "title": "Notifications",
      "text": "Choisis les e-mails facultatifs. Les e-mails liés à ton compte (confirmation, mot de passe, crédits bas) sont toujours envoyés.",
      "clipsReady": "Clips prêts",
      "clipsReadyHint": "Un e-mail quand le traitement d'une vidéo est terminé.",
      "saved": "Préférence enregistrée"
    },
    "account": {
      "title": "Compte",
      "text": "La suppression du compte est définitive.",
      "deleteTitle": "Supprimer mon compte",
      "deleteText": "Ton abonnement est résilié tout de suite ; tes vidéos, tes clips et tes données personnelles sont supprimés et les crédits restants sont perdus. Seules les factures restent chez Stripe, comme la loi l'impose.",
      "password": "Mot de passe",
      "submit": "Supprimer définitivement mon compte",
      "done": "Ton compte a été supprimé."
    }
  },
  "errors": {
    "termsRequired": "Accepte les CGU/CGV pour créer ton compte",
    "emailUnverified": "Confirme ton adresse e-mail",
    "passwordWrong": "Mot de passe incorrect",
    "invalidToken": "Ce lien n'est plus valable : il a déjà servi ou un lien plus récent l'a remplacé.",
    "expiredToken": "Ce lien a expiré. Demandes-en un nouveau.",
    "videosProcessing": "Attends la fin du traitement de tes vidéos avant de supprimer ton compte."
  },
  "billing": {
    "errors": { "email_unverified": "Confirme ton adresse e-mail avant de choisir une formule : un lien t'a été envoyé." }
  },
  "addVideo": {
    "errors": {
      "email_unverified": "Confirme ton adresse e-mail avant d'ajouter une vidéo : un lien t'a été envoyé.",
      "rate_limited": "Trop de tentatives, réessaie dans quelques minutes."
    }
  },
  "legal": {
    "links": { "aria": "Informations légales", "mentions": "Mentions légales", "terms": "CGU / CGV", "privacy": "Confidentialité" },
    "updated": "Version du {date}",
    "hosts": {
      "hostinger": "Hébergement du site, de l'API et de la base de données (serveur privé virtuel)",
      "cloudflare": "Stockage des fichiers vidéo (Cloudflare R2)",
      "runpod": "Calcul sur processeurs graphiques pour le traitement des vidéos"
    },
    "mentions": {
      "title": "Mentions légales",
      "description": "Éditeur, hébergeurs et contact du site Clipy.",
      "sections": {
        "editor": { "title": "Éditeur du site", "body": "Le site {site} et le service {product} sont édités par {name}, {form}.\n\nSIREN : {siren} — SIRET : {siret}\n\nAdresse : {address}\n\nE-mail : {email}\n\n{vat}." },
        "publication": { "title": "Directeur de la publication", "body": "Le directeur de la publication est {director}." },
        "hosting": { "title": "Hébergement", "body": "Le site, ses données et les fichiers des utilisateurs sont hébergés par les prestataires suivants :" },
        "contact": { "title": "Contact", "body": "Pour toute question sur le site ou le service, écris à {email}." },
        "ip": { "title": "Propriété intellectuelle", "body": "La marque {product}, le site, ses textes, son code et ses éléments graphiques sont protégés par le droit de la propriété intellectuelle. Toute reproduction sans autorisation écrite est interdite. Les vidéos et les clips des utilisateurs restent leur propriété (voir les CGU/CGV)." },
        "data": { "title": "Données personnelles", "body": "Le traitement des données personnelles et les cookies utilisés sont décrits dans la politique de confidentialité." }
      }
    },
    "terms": {
      "title": "Conditions générales d'utilisation et de vente",
      "description": "Conditions d'utilisation du service Clipy, formules, crédits, paiement et droit de rétractation.",
      "sections": {
        "purpose": { "title": "Objet et acceptation", "body": "Les présentes conditions générales d'utilisation et de vente (« CGU/CGV ») régissent l'utilisation du service {product}, accessible sur {site} et édité par {name} (voir les mentions légales). Créer un compte implique de les avoir lues et acceptées ; la date et la version acceptées sont conservées." },
        "service": { "title": "Le service", "body": "{product} transforme des vidéos longues fournies par l'utilisateur (lien vers une plateforme de vidéo ou fichier envoyé) en courts extraits verticaux sous-titrés (« clips »), prêts à publier sur TikTok, YouTube Shorts ou Instagram Reels. Les moments sont choisis automatiquement à l'aide d'outils d'analyse, dont l'intelligence artificielle ; leur choix et leur qualité peuvent varier. L'utilisateur peut revoir, retoucher et télécharger ses clips depuis son espace.\n\nLe service est réservé aux personnes majeures. Il s'adresse aux particuliers comme aux professionnels ; les dispositions propres aux consommateurs ne s'appliquent qu'aux personnes qui agissent à des fins non professionnelles." },
        "account": { "title": "Compte", "body": "L'utilisateur fournit une adresse e-mail valide et la confirme par le lien reçu ; le paiement et l'ajout de vidéos sont réservés aux comptes confirmés. Il garde son mot de passe confidentiel et reste responsable de l'usage de son compte. Il peut supprimer son compte à tout moment depuis ses paramètres : son abonnement est alors résilié, ses fichiers et ses données personnelles sont supprimés et ses crédits restants sont perdus." },
        "plans": { "title": "Formules et prix", "body": "Le service est proposé par abonnement mensuel. Les formules, leur prix et le nombre de crédits inclus sont présentés sur le site et au moment de la commande ; à la date de cette version : Découverte (9 € par mois, 120 crédits), Clippeur (29 € par mois, 600 crédits) et Pro (79 € par mois, 2 000 crédits). Les abonnés peuvent acheter des packs de crédits : 100 crédits pour 4,99 €, 500 crédits pour 18,99 €, 1 500 crédits pour 54,99 €.\n\nLes prix sont indiqués en euros, nets : {vat}. Le prix affiché au moment de la commande s'applique. Une hausse du prix d'un abonnement en cours est annoncée par e-mail au moins 30 jours avant de s'appliquer ; l'utilisateur peut résilier avant cette date." },
        "credits": { "title": "Crédits", "body": "Un crédit correspond à une minute, commencée, de la portion de vidéo traitée (la plage choisie, ou la vidéo entière). Le coût est affiché avant de confirmer l'ajout et les crédits sont réservés à ce moment.\n\nLes crédits de l'abonnement sont remis à zéro à chaque date anniversaire de l'abonnement : ceux qui n'ont pas servi pendant la période ne sont pas reportés. Les crédits des packs ne sont jamais remis à zéro et restent utilisables après la fin de l'abonnement ; ils ne peuvent être achetés que par un abonné. Les crédits de l'abonnement sont utilisés en premier.\n\nSi le traitement d'une vidéo échoue avant la sélection des moments, ou si la même vidéo a déjà été ajoutée par le compte, les crédits réservés sont rendus automatiquement (ceux de l'abonnement seulement si la période pendant laquelle ils ont été réservés n'est pas terminée). Une fois les moments sélectionnés, les crédits sont considérés comme utilisés, quel que soit le nombre de clips obtenus. Les retouches dans l'éditeur sont gratuites. Les crédits n'ont pas de valeur monétaire : ils ne sont ni remboursables, ni cessibles." },
        "payment": { "title": "Paiement et factures", "body": "Le paiement se fait par carte bancaire auprès de Stripe, prestataire de paiement ; {product} n'a jamais accès aux numéros de carte. L'abonnement est payé d'avance et renouvelé automatiquement chaque mois, à sa date anniversaire, jusqu'à sa résiliation. En cas d'échec de paiement, aucun nouveau crédit d'abonnement n'est accordé tant que le paiement n'est pas régularisé. Les factures sont envoyées par e-mail par Stripe et restent consultables depuis l'espace de gestion de l'abonnement." },
        "planChanges": { "title": "Changement de formule et résiliation", "body": "Le passage à une formule supérieure prend effet immédiatement : la différence de prix est facturée au prorata de la période restante et la différence de crédits est accordée aussitôt. Le passage à une formule inférieure prend effet à la fin de la période en cours.\n\nL'utilisateur peut résilier son abonnement à tout moment depuis ses paramètres (espace de gestion de l'abonnement). La résiliation prend effet à la fin de la période payée, jusqu'à laquelle le service reste accessible ; la période entamée n'est pas remboursée, sauf exercice du droit de rétractation dans les conditions ci-dessous." },
        "withdrawal": { "title": "Droit de rétractation", "body": "L'utilisateur consommateur dispose en principe d'un délai de quatorze jours pour se rétracter d'un contrat conclu à distance (articles L221-18 et suivants du Code de la consommation).\n\nLe service étant fourni dès le paiement, l'utilisateur demande, au moment de payer, l'exécution immédiate du contrat et reconnaît perdre son droit de rétractation dès l'utilisation de ses crédits, en cochant la case prévue à cet effet (articles L221-25 et L221-28 du Code de la consommation). Tant qu'aucun crédit de l'achat concerné n'a été utilisé, il peut se rétracter dans le délai de quatorze jours en écrivant à {email} ; il est alors remboursé, par le même moyen de paiement, dans les quatorze jours qui suivent sa demande." },
        "content": { "title": "Vidéos et droits", "body": "L'utilisateur ne soumet que des vidéos sur lesquelles il détient les droits nécessaires (droit d'auteur, droits voisins, droit à l'image des personnes filmées, musique) ou dont l'ayant droit l'autorise à tirer des extraits, notamment dans le cadre d'un programme de rémunération de clips. Il garantit {name} contre toute réclamation d'un tiers à ce sujet.\n\n{product} ne revendique aucun droit sur les vidéos ni sur les clips : l'utilisateur concède seulement, pour la durée du traitement et de la conservation, le droit technique de les copier, de les transformer et de les stocker afin de fournir le service. Les fichiers sont gardés pour une durée limitée (vidéos sources : 30 jours ; clips : 90 jours après leur dernier rendu), puis supprimés : il appartient à l'utilisateur de télécharger ses clips." },
        "acceptableUse": { "title": "Usage acceptable", "body": "Il est interdit d'utiliser le service pour des contenus illicites (notamment haineux, violents, pédopornographiques ou portant atteinte à la vie privée), pour contourner les protections des plateformes de vidéo ou pour perturber le fonctionnement du service (envois automatisés, tentatives d'intrusion). En cas de manquement, {name} peut suspendre ou fermer le compte après en avoir informé l'utilisateur, sauf urgence ou obligation légale ; les crédits d'un compte fermé pour manquement ne sont pas remboursés." },
        "availability": { "title": "Disponibilité", "body": "Le service est fourni avec une obligation de moyens. Il peut être interrompu pour maintenance ou en cas de panne d'un prestataire ; {name} s'efforce de limiter ces interruptions. Le service est en phase de lancement et ses fonctions peuvent évoluer." },
        "liability": { "title": "Responsabilité", "body": "{name} n'est pas responsable de l'usage que l'utilisateur fait de ses clips, ni des décisions des plateformes de diffusion ou des programmes de rémunération (refus, retrait, absence de gains). Sauf faute lourde ou intentionnelle et sauf dommage corporel, la responsabilité de {name} envers un utilisateur professionnel est limitée aux sommes payées par lui au cours des douze derniers mois. Rien dans ces conditions ne limite les droits que le consommateur tient de la loi, notamment la garantie légale de conformité des contenus et services numériques (articles L224-25-12 et suivants du Code de la consommation)." },
        "changes": { "title": "Modification des conditions", "body": "Ces conditions peuvent évoluer. Toute modification est annoncée par e-mail au moins 30 jours avant son entrée en vigueur ; l'utilisateur qui la refuse peut résilier son abonnement avant cette date." },
        "law": { "title": "Droit applicable et litiges", "body": "Ces conditions sont soumises au droit français. En cas de litige, l'utilisateur écrit d'abord à {email} pour rechercher une solution amiable. Le consommateur peut ensuite recourir gratuitement au médiateur de la consommation indiqué ci-dessous et saisir la juridiction compétente selon les règles de droit commun. Entre professionnels, les tribunaux du ressort du domicile de l'éditeur sont seuls compétents." },
        "mediation": { "title": "Médiation de la consommation", "body": "Conformément aux articles L612-1 et suivants du Code de la consommation, le consommateur peut recourir gratuitement au médiateur suivant, après avoir adressé une réclamation écrite à {name} : {mediatorName} ({mediatorSite})." },
        "contact": { "title": "Contact", "body": "Pour toute question sur ces conditions ou sur ta commande : {email}." }
      }
    },
    "privacy": {
      "title": "Politique de confidentialité",
      "description": "Données traitées par Clipy, finalités, durées de conservation, sous-traitants et droits.",
      "sections": {
        "controller": { "title": "Responsable du traitement", "body": "{name}, {form}, {address} (SIREN {siren}), joignable à {email}, est responsable des traitements décrits ici." },
        "data": { "title": "Données traitées", "body": "Compte : adresse e-mail, pseudo, nom affiché (facultatif), mot de passe (conservé sous forme hachée, jamais en clair), langue, préférences de notification, date et version des conditions acceptées.\n\nUtilisation : liens et fichiers vidéo envoyés, transcriptions, moments sélectionnés, clips, titres et descriptions générés, montages, retours envoyés depuis la page d'aide, historique des crédits.\n\nPaiement : formule, état de l'abonnement et identifiants Stripe ; les données de carte sont traitées par Stripe uniquement.\n\nTechnique : adresse IP et date des tentatives d'inscription, de connexion et d'autres actions sensibles, pour limiter les abus ; journaux techniques du serveur." },
        "purposes": { "title": "Finalités et bases légales", "body": "Fournir le service et gérer le compte (exécution du contrat) ; encaisser les paiements et tenir la comptabilité (exécution du contrat et obligation légale) ; envoyer les e-mails liés au compte : confirmation d'adresse, mot de passe oublié, clips prêts, crédits bas (exécution du contrat ; l'e-mail « clips prêts » se désactive dans les paramètres) ; sécuriser le service et prévenir les abus (intérêt légitime). Aucune donnée n'est vendue, ni utilisée pour de la publicité ou de la mesure d'audience." },
        "retention": { "title": "Durées de conservation", "body": "Vidéos sources et transcriptions : 30 jours après l'ajout. Fichiers des clips : 90 jours après leur dernier rendu. Compte et données associées : jusqu'à la suppression du compte. Traces des tentatives (adresses IP) : 24 heures. Sauvegardes de la base de données : 30 jours. Factures et pièces comptables : 10 ans, comme la loi l'impose.\n\nÀ la suppression du compte, les fichiers et les données personnelles sont effacés ; ils peuvent subsister jusqu'à 30 jours dans les sauvegardes, avant leur rotation." },
        "processors": { "title": "Sous-traitants", "body": "Ces prestataires traitent des données pour le compte de l'éditeur, chacun pour sa mission : Hostinger (hébergement du serveur et de la base de données) ; Cloudflare (stockage des fichiers vidéo) ; RunPod (calcul pour la transcription et le rendu des vidéos) ; Anthropic (analyse du texte des transcriptions pour choisir les moments et rédiger titres et descriptions) ; Stripe (paiement et factures) ; Brevo (envoi des e-mails)." },
        "transfers": { "title": "Transferts hors de l'Union européenne", "body": "Certains prestataires (Cloudflare, RunPod, Anthropic, Stripe) sont établis aux États-Unis ou peuvent y traiter des données. Ces transferts sont encadrés, selon le prestataire, par les clauses contractuelles types de la Commission européenne ou par le cadre de protection des données UE–États-Unis." },
        "security": { "title": "Sécurité", "body": "Connexions chiffrées (HTTPS), mots de passe hachés (Argon2), accès aux fichiers par liens temporaires signés, base de données non exposée sur Internet, sauvegardes quotidiennes, limitation des tentatives." },
        "rights": { "title": "Tes droits", "body": "Tu disposes d'un droit d'accès, de rectification, d'effacement, de limitation, d'opposition et de portabilité de tes données, ainsi que du droit de définir des directives sur leur sort après ton décès. Tu peux supprimer ton compte à tout moment depuis les paramètres ; pour toute autre demande, écris à {email} (une preuve d'identité peut être demandée en cas de doute). Tu peux aussi adresser une réclamation à la CNIL (www.cnil.fr)." },
        "cookies": { "title": "Cookies", "body": "Le site n'utilise que des cookies indispensables à son fonctionnement, sans statistiques ni publicité ; ils ne demandent donc pas de consentement : cf_session (session de connexion, 30 jours), NEXT_LOCALE (langue choisie, 1 an), theme (thème clair ou sombre, 1 an) et sidebar_state (barre latérale repliée ou non). Le paiement se déroule sur les pages de Stripe, qui dépose ses propres cookies, nécessaires à la sécurité du paiement." }
      }
    }
  }
}
```

`web/messages/d4.en.json` :

```json
{
  "auth": {
    "terms": "I accept the <terms>Terms of service</terms> and the <privacy>Privacy policy</privacy>",
    "forgotLink": "Forgot your password?",
    "forgot": {
      "title": "Forgot your password",
      "subtitle": "Enter your account email: we will send you a link to choose a new password.",
      "submit": "Send the link",
      "sent": "If an account exists for this address, an email is on its way. The link is valid for 1 hour.",
      "back": "Back to sign in"
    },
    "reset": {
      "title": "New password",
      "subtitle": "Choose a new password. All your sessions will be signed out.",
      "password": "New password",
      "passwordHint": "8 to 128 characters",
      "confirm": "Confirm the password",
      "submit": "Save the password",
      "done": "Password changed. Sign in with the new one.",
      "toLogin": "Sign in",
      "missing": "This link is incomplete.",
      "requestNew": "Ask for a new link"
    },
    "confirm": {
      "title": "Email confirmation",
      "checking": "Confirming…",
      "done": "Your email address is confirmed. You can now choose a plan and add your videos.",
      "toApp": "Go to the dashboard",
      "missing": "This link is incomplete."
    },
    "verifyBanner": {
      "text": "Confirm your email address to pay and add videos: a link was sent to {email}.",
      "resend": "Resend the link",
      "sent": "Link sent. Remember to check your spam folder."
    }
  },
  "settings": {
    "tabs": { "notifications": "Notifications", "account": "Account" },
    "notifications": {
      "title": "Notifications",
      "text": "Choose the optional emails. Account emails (confirmation, password, low credits) are always sent.",
      "clipsReady": "Clips ready",
      "clipsReadyHint": "An email when a video has been processed.",
      "saved": "Preference saved"
    },
    "account": {
      "title": "Account",
      "text": "Deleting your account is permanent.",
      "deleteTitle": "Delete my account",
      "deleteText": "Your subscription is cancelled right away; your videos, clips and personal data are deleted and your remaining credits are lost. Only invoices remain at Stripe, as required by law.",
      "password": "Password",
      "submit": "Permanently delete my account",
      "done": "Your account has been deleted."
    }
  },
  "errors": {
    "termsRequired": "Accept the Terms of service to create your account",
    "emailUnverified": "Confirm your email address",
    "passwordWrong": "Wrong password",
    "invalidToken": "This link is no longer valid: it has already been used or a newer link replaced it.",
    "expiredToken": "This link has expired. Ask for a new one.",
    "videosProcessing": "Wait until your videos have finished processing before deleting your account."
  },
  "billing": {
    "errors": { "email_unverified": "Confirm your email address before choosing a plan: a link was sent to you." }
  },
  "addVideo": {
    "errors": {
      "email_unverified": "Confirm your email address before adding a video: a link was sent to you.",
      "rate_limited": "Too many attempts, try again in a few minutes."
    }
  },
  "legal": {
    "links": { "aria": "Legal information", "mentions": "Legal notice", "terms": "Terms", "privacy": "Privacy" },
    "updated": "Version of {date}",
    "hosts": {
      "hostinger": "Hosting of the website, API and database (virtual private server)",
      "cloudflare": "Storage of video files (Cloudflare R2)",
      "runpod": "GPU computing for video processing"
    },
    "mentions": {
      "title": "Legal notice",
      "description": "Publisher, hosting providers and contact of the Clipy website.",
      "sections": {
        "editor": { "title": "Publisher", "body": "The website {site} and the {product} service are published by {name}, {form}.\n\nSIREN: {siren} — SIRET: {siret}\n\nAddress: {address}\n\nEmail: {email}\n\n{vat} (VAT not applicable)." },
        "publication": { "title": "Publication director", "body": "The publication director is {director}." },
        "hosting": { "title": "Hosting", "body": "The website, its data and users' files are hosted by the following providers:" },
        "contact": { "title": "Contact", "body": "For any question about the website or the service, write to {email}." },
        "ip": { "title": "Intellectual property", "body": "The {product} brand, the website, its texts, code and graphic elements are protected by intellectual property law. Any reproduction without written permission is forbidden. Users' videos and clips remain their property (see the Terms of service)." },
        "data": { "title": "Personal data", "body": "The processing of personal data and the cookies used are described in the Privacy policy." }
      }
    },
    "terms": {
      "title": "Terms of service and sale",
      "description": "Terms of use of the Clipy service, plans, credits, payment and right of withdrawal.",
      "sections": {
        "purpose": { "title": "Purpose and acceptance", "body": "These terms of service and sale (\"Terms\") govern the use of the {product} service, available at {site} and published by {name} (see the Legal notice). Creating an account means you have read and accepted them; the accepted date and version are recorded. The French version prevails in case of discrepancy." },
        "service": { "title": "The service", "body": "{product} turns long videos provided by the user (a link to a video platform or an uploaded file) into short vertical subtitled excerpts (\"clips\"), ready to post on TikTok, YouTube Shorts or Instagram Reels. Moments are chosen automatically with analysis tools, including artificial intelligence; their choice and quality may vary. The user can review, edit and download their clips from their space.\n\nThe service is reserved for adults. It is open to consumers and businesses; consumer provisions only apply to people acting for non-professional purposes." },
        "account": { "title": "Account", "body": "The user provides a valid email address and confirms it with the link received; payment and adding videos are reserved for confirmed accounts. The user keeps their password confidential and remains responsible for the use of their account. They can delete their account at any time from the settings: their subscription is then cancelled, their files and personal data are deleted and their remaining credits are lost." },
        "plans": { "title": "Plans and prices", "body": "The service is offered as a monthly subscription. Plans, prices and included credits are shown on the website and at checkout; at the date of this version: Découverte (€9 per month, 120 credits), Clippeur (€29 per month, 600 credits) and Pro (€79 per month, 2,000 credits). Subscribers can buy credit packs: 100 credits for €4.99, 500 credits for €18.99, 1,500 credits for €54.99.\n\nPrices are in euros, net: {vat} (VAT not applicable). The price shown at checkout applies. An increase of the price of an ongoing subscription is announced by email at least 30 days before it applies; the user can cancel before that date." },
        "credits": { "title": "Credits", "body": "One credit equals one started minute of the processed part of the video (the chosen range, or the whole video). The cost is shown before confirming and the credits are reserved at that moment.\n\nSubscription credits are reset on each anniversary date of the subscription: credits not used during the period are not carried over. Pack credits are never reset and remain usable after the subscription ends; packs can only be bought by subscribers. Subscription credits are used first.\n\nIf processing fails before moments are selected, or if the same video was already added by the account, the reserved credits are returned automatically (subscription credits only if the period in which they were reserved has not ended). Once moments are selected, the credits are considered used, whatever the number of clips obtained. Edits in the editor are free. Credits have no monetary value: they are neither refundable nor transferable." },
        "payment": { "title": "Payment and invoices", "body": "Payment is made by card through Stripe, a payment provider; {product} never has access to card numbers. The subscription is paid in advance and renewed automatically every month on its anniversary date until it is cancelled. If a payment fails, no new subscription credits are granted until the payment is settled. Invoices are emailed by Stripe and remain available in the subscription management space." },
        "planChanges": { "title": "Plan changes and cancellation", "body": "Moving to a higher plan takes effect immediately: the price difference is charged pro rata for the remaining period and the credit difference is granted at once. Moving to a lower plan takes effect at the end of the current period.\n\nThe user can cancel their subscription at any time from the settings (subscription management space). Cancellation takes effect at the end of the paid period, until which the service remains available; the started period is not refunded, except when the right of withdrawal is exercised under the conditions below." },
        "withdrawal": { "title": "Right of withdrawal", "body": "A consumer user normally has fourteen days to withdraw from a distance contract (articles L221-18 et seq. of the French Consumer Code).\n\nAs the service is provided as soon as payment is made, the user requests, when paying, the immediate performance of the contract and acknowledges losing the right of withdrawal as soon as credits are used, by ticking the box provided for this purpose (articles L221-25 and L221-28 of the French Consumer Code). As long as no credit from the purchase concerned has been used, the user can withdraw within fourteen days by writing to {email}; they are then refunded, with the same payment method, within fourteen days of the request." },
        "content": { "title": "Videos and rights", "body": "The user only submits videos for which they hold the necessary rights (copyright, neighbouring rights, image rights of people filmed, music) or whose rights holder allows them to make excerpts, in particular as part of a clip reward programme. The user indemnifies {name} against any third-party claim on this matter.\n\n{product} claims no right on the videos or the clips: the user only grants, for the duration of processing and storage, the technical right to copy, transform and store them in order to provide the service. Files are kept for a limited time (source videos: 30 days; clips: 90 days after their last render) and then deleted: the user is responsible for downloading their clips." },
        "acceptableUse": { "title": "Acceptable use", "body": "Using the service for unlawful content (in particular hateful, violent or child sexual abuse content, or content infringing privacy), to bypass the protections of video platforms or to disrupt the service (automated uploads, intrusion attempts) is forbidden. In case of breach, {name} may suspend or close the account after informing the user, except in an emergency or when required by law; credits of an account closed for breach are not refunded." },
        "availability": { "title": "Availability", "body": "The service is provided on a best-effort basis. It may be interrupted for maintenance or when a provider fails; {name} strives to limit such interruptions. The service is in its launch phase and its features may change." },
        "liability": { "title": "Liability", "body": "{name} is not liable for the use the user makes of their clips, nor for the decisions of publishing platforms or reward programmes (refusal, removal, lack of earnings). Except for gross or intentional misconduct and personal injury, the liability of {name} towards a business user is limited to the amounts paid by that user during the last twelve months. Nothing in these Terms limits the rights a consumer holds by law, in particular the legal guarantee of conformity of digital content and services (articles L224-25-12 et seq. of the French Consumer Code)." },
        "changes": { "title": "Changes to the Terms", "body": "These Terms may change. Any change is announced by email at least 30 days before it takes effect; a user who refuses it can cancel their subscription before that date." },
        "law": { "title": "Governing law and disputes", "body": "These Terms are governed by French law. In case of dispute, the user first writes to {email} to seek an amicable solution. A consumer may then use the consumer mediator named below free of charge and bring the matter before the competent court under ordinary rules. Between businesses, the courts of the publisher's domicile have exclusive jurisdiction." },
        "mediation": { "title": "Consumer mediation", "body": "Under articles L612-1 et seq. of the French Consumer Code, a consumer may use the following mediator free of charge, after sending a written complaint to {name}: {mediatorName} ({mediatorSite})." },
        "contact": { "title": "Contact", "body": "For any question about these Terms or your order: {email}." }
      }
    },
    "privacy": {
      "title": "Privacy policy",
      "description": "Data processed by Clipy, purposes, retention periods, processors and rights.",
      "sections": {
        "controller": { "title": "Data controller", "body": "{name}, {form}, {address} (SIREN {siren}), reachable at {email}, is the controller of the processing described here." },
        "data": { "title": "Data processed", "body": "Account: email address, username, display name (optional), password (stored hashed, never in clear text), language, notification preferences, date and version of the accepted terms.\n\nUse: video links and files sent, transcripts, selected moments, clips, generated titles and descriptions, edits, feedback sent from the help page, credit history.\n\nPayment: plan, subscription status and Stripe identifiers; card data is processed by Stripe only.\n\nTechnical: IP address and date of sign-up, sign-in and other sensitive attempts, to limit abuse; server technical logs." },
        "purposes": { "title": "Purposes and legal bases", "body": "Providing the service and managing the account (performance of the contract); collecting payments and keeping accounts (performance of the contract and legal obligation); sending account emails: address confirmation, forgotten password, clips ready, low credits (performance of the contract; the \"clips ready\" email can be turned off in the settings); securing the service and preventing abuse (legitimate interest). No data is sold or used for advertising or audience measurement." },
        "retention": { "title": "Retention periods", "body": "Source videos and transcripts: 30 days after they are added. Clip files: 90 days after their last render. Account and related data: until the account is deleted. Attempt records (IP addresses): 24 hours. Database backups: 30 days. Invoices and accounting records: 10 years, as required by law.\n\nWhen the account is deleted, files and personal data are erased; they may remain for up to 30 days in backups, until they rotate." },
        "processors": { "title": "Processors", "body": "These providers process data on behalf of the publisher, each for its own task: Hostinger (hosting of the server and database); Cloudflare (storage of video files); RunPod (computing for video transcription and rendering); Anthropic (analysis of transcript text to choose moments and write titles and descriptions); Stripe (payment and invoices); Brevo (sending emails)." },
        "transfers": { "title": "Transfers outside the European Union", "body": "Some providers (Cloudflare, RunPod, Anthropic, Stripe) are established in the United States or may process data there. These transfers are covered, depending on the provider, by the European Commission's standard contractual clauses or by the EU–US Data Privacy Framework." },
        "security": { "title": "Security", "body": "Encrypted connections (HTTPS), hashed passwords (Argon2), file access through temporary signed links, database not exposed to the Internet, daily backups, attempt limiting." },
        "rights": { "title": "Your rights", "body": "You have the right to access, rectify, erase, restrict, object to and port your data, and to set instructions for what happens to it after your death. You can delete your account at any time from the settings; for any other request, write to {email} (proof of identity may be requested in case of doubt). You can also lodge a complaint with the CNIL (www.cnil.fr), the French data protection authority." },
        "cookies": { "title": "Cookies", "body": "The website only uses cookies that are essential to its operation, with no statistics or advertising; they therefore require no consent: cf_session (sign-in session, 30 days), NEXT_LOCALE (chosen language, 1 year), theme (light or dark theme, 1 year) and sidebar_state (sidebar collapsed or not). Payment takes place on Stripe's pages, which set their own cookies needed for payment security." }
      }
    }
  }
}
```

(Le texte EN de `vat` vient de `config/legal.yaml`, en français ; la parenthèse « VAT not applicable » le traduit.
Si `billing.errors` ou `addVideo.errors` contient déjà une de ces clés, le script de fusion s'arrête : le signaler.)

- [ ] **Étape 5 : composant et types**

`web/src/components/legal/LegalLinks.tsx` :

```tsx
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/utils";

const LINKS = [["/mentions-legales", "mentions"], ["/cgv", "terms"], ["/confidentialite", "privacy"]] as const;

/** Liens vers les pages légales, au pied de toutes les pages (accueil, connexion, backoffice, pages légales). */
export default function LegalLinks({ className }: { className?: string }) {
  const t = useTranslations("legal.links");
  return (
    <nav aria-label={t("aria")} className={cn("text-sm", className)}>
      <ul className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {LINKS.map(([href, key]) => (
          <li key={key}>
            <Link href={href}
              className="inline-flex min-h-10 items-center rounded-sm text-ink-muted underline-offset-4 outline-none hover:text-ink hover:underline focus-visible:ring-2 focus-visible:ring-focus md:min-h-8">
              {t(key)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
```

`web/src/lib/session.ts` :
- `User` devient `{ id: number; email: string; locale: Locale; username: string; display_name: string | null;
  email_verified: boolean; notify_clips_ready: boolean; }` (garder les champs ajoutés par D3 s'il y en a) ;
- ajouter après `Landing` :

```ts
/** Contenu de `GET /legal` (config/legal.yaml). */
export interface LegalHost { id: "hostinger" | "cloudflare" | "runpod"; nom: string; adresse: string | null; site: string; }
export interface Legal {
  version: string;
  editeur: { denomination: string; forme: string; siren: string; siret: string; adresse: string;
             email_contact: string; directeur_publication: string; tva: string; };
  hebergeurs: LegalHost[];
  mediateur: { nom: string | null; site: string | null };
}
```

- et à la fin :

```ts
/** Identité de l'éditeur pour les pages légales ; ServiceUnavailable si l'API ne répond pas (page d'erreur). */
export async function getLegal(): Promise<Legal> {
  const { data } = await fetchApi<Legal>("/legal");
  if (!data) throw new ServiceUnavailable("GET /legal sans contenu");
  return data;
}
```

Les tests existants qui construisent un `User` (par ex. `app/layout.test.tsx`) reçoivent `email_verified: true,
notify_clips_ready: true` si `tsc` le demande.

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm --no-deps web npm test` ; `docker compose run --rm --no-deps web npx tsc --noEmit` —
attendu : tout passe (T10 tourne seule dans la file du site : la suite complète est valable ici).

- [ ] **Étape 7 : commit**

```bash
git add web/messages/fr.json web/messages/en.json web/src/i18n/messages.test.ts web/src/i18n/routing.ts \
  web/src/lib/session.ts web/src/components/legal
git commit -m "feat(site): textes FR/EN de la mise en ligne et liens légaux"
```

---
### Tâche 11 : pages légales FR/EN et liens au pied des pages publiques

**Dépend de :** T10. **File du site, parallèle avec :** T12, T13 (et la file Python).

**Fichiers :**
- Créer : `web/src/app/[locale]/(legal)/layout.tsx`, `web/src/app/[locale]/(legal)/mentions-legales/page.tsx`,
  `web/src/app/[locale]/(legal)/cgv/page.tsx`, `web/src/app/[locale]/(legal)/confidentialite/page.tsx`,
  `web/src/components/legal/LegalDocument.tsx`, `web/src/components/legal/LegalDocument.test.tsx`,
  `web/src/lib/legal.ts`, `web/src/lib/legal.test.ts`
- Modifier : `web/src/components/landing/LandingFooter.tsx`, `web/src/app/[locale]/(auth)/AuthScreen.tsx`

**Interfaces :**
- Consomme : `getLegal()`, `Legal`, `LegalHost` (T10), messages `legal.*`, `LegalLinks`.
- Produit (`@/lib/legal`) : `MENTIONS`, `TERMS`, `PRIVACY` (clés des sections), `legalValues(legal)`,
  `termsKeys(legal)` (sans `mediation` tant qu'aucun médiateur n'est renseigné), `mentionsSections(legal)`,
  `termsSections(legal)`, `privacySections(legal)` (asynchrones, côté serveur).
- Produit (`LegalDocument`) : `LegalSection { id, title, paragraphs, hosts? }`, composant pur
  `LegalDocument({ title, updated, sections })`.

- [ ] **Étape 1 : tests (ils échouent)**

`web/src/lib/legal.test.ts` :

```ts
import { describe, expect, it, vi } from "vitest";

vi.mock("next-intl/server", () => ({ getTranslations: vi.fn() }));
import { legalValues, termsKeys, TERMS } from "./legal";
import type { Legal } from "./session";

const LEGAL: Legal = {
  version: "2026-10-03",
  editeur: { denomination: "Elies Hariate EI", forme: "entrepreneur individuel", siren: "102 574 902",
             siret: "102 574 902 00015", adresse: "45 rue Léon Gambetta, 59188 Saint-Aubert, France",
             email_contact: "elieshariate@outlook.fr", directeur_publication: "Elies Hariate",
             tva: "TVA non applicable, art. 293 B du CGI" },
  hebergeurs: [{ id: "hostinger", nom: "Hostinger International Ltd", adresse: null, site: "https://www.hostinger.fr" }],
  mediateur: { nom: null, site: null },
};

describe("pages légales", () => {
  it("valeurs : identité de l'éditeur", () => {
    expect(legalValues(LEGAL)).toMatchObject({ name: "Elies Hariate EI", siren: "102 574 902",
      email: "elieshariate@outlook.fr", director: "Elies Hariate", product: "Clipy", site: "clipy.fr" });
  });
  it("médiation affichée seulement quand un médiateur est renseigné", () => {
    expect(termsKeys(LEGAL)).not.toContain("mediation");
    expect(termsKeys({ ...LEGAL, mediateur: { nom: "Médiateur X", site: "https://x.fr" } })).toEqual([...TERMS]);
  });
});
```

`web/src/components/legal/LegalDocument.test.tsx` :

```tsx
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import LegalDocument from "./LegalDocument";

afterEach(cleanup);

it("titres, paragraphes et hébergeurs", () => {
  render(<LegalDocument title="Mentions légales" updated="Version du 2026-10-03" sections={[
    { id: "editor", title: "Éditeur du site", paragraphs: ["Premier.", "Second."] },
    { id: "hosting", title: "Hébergement", paragraphs: ["Hébergé par :"],
      hosts: [{ id: "hostinger", nom: "Hostinger International Ltd", adresse: "Larnaca", site: "https://www.hostinger.fr",
                role: "Serveur" }] },
  ]} />);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Mentions légales");
  expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Éditeur du site", "Hébergement"]);
  expect(screen.getByText("Second.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "www.hostinger.fr" }).getAttribute("href")).toBe("https://www.hostinger.fr");
  expect(screen.getByText("Larnaca")).toBeTruthy();
});
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm web npm test -- src/lib/legal src/components/legal` — attendu : modules absents.

- [ ] **Étape 3 : code**

`web/src/components/legal/LegalDocument.tsx` :

```tsx
import type { LegalHost } from "@/lib/session";

export interface LegalSection {
  id: string;
  title: string;
  paragraphs: string[];
  hosts?: (LegalHost & { role: string })[];
}

/** Page légale : titre, version, sections (paragraphes séparés par une ligne vide dans les messages). */
export default function LegalDocument({ title, updated, sections }: {
  title: string; updated: string; sections: LegalSection[];
}) {
  return (
    <article className="flex flex-col gap-8">
      <header className="flex flex-col gap-2">
        <h1 className="font-heading text-2xl font-bold text-balance text-ink md:text-3xl">{title}</h1>
        <p className="text-sm text-ink-muted">{updated}</p>
      </header>
      {sections.map((s) => (
        <section key={s.id} aria-labelledby={`legal-${s.id}`} className="flex flex-col gap-3">
          <h2 id={`legal-${s.id}`} className="font-heading text-lg font-bold text-ink md:text-xl">{s.title}</h2>
          {s.paragraphs.map((p, i) => <p key={i} className="leading-relaxed break-words text-ink-muted">{p}</p>)}
          {s.hosts && (
            <ul className="flex flex-col gap-3">
              {s.hosts.map((h) => (
                <li key={h.id} className="rounded-lg border border-border bg-surface p-4 text-sm break-words">
                  <p className="font-medium text-ink">{h.nom}</p>
                  <p className="text-ink-muted">{h.role}</p>
                  {h.adresse && <p className="text-ink-muted">{h.adresse}</p>}
                  <a href={h.site} rel="noopener noreferrer"
                    className="inline-flex min-h-10 items-center rounded-sm text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus md:min-h-8">
                    {h.site.replace(/^https:\/\//, "")}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </article>
  );
}
```

`web/src/lib/legal.ts` :

```ts
// Côté serveur : sections des pages légales, à partir des messages `legal.*` et de GET /legal (config/legal.yaml).
import { getTranslations } from "next-intl/server";
import type { LegalSection } from "@/components/legal/LegalDocument";
import { BRAND } from "@/config/brand";
import type { Legal } from "./session";

export const MENTIONS = ["editor", "publication", "hosting", "contact", "ip", "data"] as const;
export const TERMS = ["purpose", "service", "account", "plans", "credits", "payment", "planChanges", "withdrawal",
  "content", "acceptableUse", "availability", "liability", "changes", "law", "mediation", "contact"] as const;
export const PRIVACY = ["controller", "data", "purposes", "retention", "processors", "transfers", "security",
  "rights", "cookies"] as const;

export function legalValues(l: Legal) {
  const e = l.editeur;
  return { product: BRAND.name, site: "clipy.fr", name: e.denomination, form: e.forme, siren: e.siren,
           siret: e.siret, address: e.adresse, email: e.email_contact, director: e.directeur_publication,
           vat: e.tva, mediatorName: l.mediateur.nom ?? "", mediatorSite: l.mediateur.site ?? "" };
}

/** La section « Médiation » n'apparaît qu'une fois le médiateur renseigné dans config/legal.yaml. */
export function termsKeys(l: Legal) {
  return TERMS.filter((k) => k !== "mediation" || !!l.mediateur.nom);
}

const paragraphs = (body: string) => body.split("\n\n");

export async function mentionsSections(l: Legal): Promise<LegalSection[]> {
  const [t, th] = await Promise.all([getTranslations("legal.mentions.sections"), getTranslations("legal.hosts")]);
  const v = legalValues(l);
  return MENTIONS.map((k) => ({ id: k, title: t(`${k}.title`), paragraphs: paragraphs(t(`${k}.body`, v)),
    hosts: k === "hosting" ? l.hebergeurs.map((h) => ({ ...h, role: th(h.id) })) : undefined }));
}

export async function termsSections(l: Legal): Promise<LegalSection[]> {
  const t = await getTranslations("legal.terms.sections");
  const v = legalValues(l);
  return termsKeys(l).map((k) => ({ id: k, title: t(`${k}.title`), paragraphs: paragraphs(t(`${k}.body`, v)) }));
}

export async function privacySections(l: Legal): Promise<LegalSection[]> {
  const t = await getTranslations("legal.privacy.sections");
  const v = legalValues(l);
  return PRIVACY.map((k) => ({ id: k, title: t(`${k}.title`), paragraphs: paragraphs(t(`${k}.body`, v)) }));
}
```

`web/src/app/[locale]/(legal)/layout.tsx` :

```tsx
import { getTranslations, setRequestLocale } from "next-intl/server";
import Logo from "@/components/app/Logo";
import LegalLinks from "@/components/legal/LegalLinks";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

/** Pages légales : en-tête (logo vers l'accueil), texte en colonne lisible, liens légaux en pied de page. */
export default async function LegalLayout({ children, params }: {
  children: React.ReactNode; params: Promise<{ locale: string }>;
}) {
  setRequestLocale((await params).locale as Locale);
  const tc = await getTranslations("common");
  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <header className="border-b border-border">
        <div className="mx-auto flex w-full max-w-3xl items-center px-4 py-4 md:px-6">
          <Link href="/" aria-label={tc("home")}
            className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-focus">
            <Logo className="text-xl" />
          </Link>
        </div>
      </header>
      <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-8 md:px-6 md:py-12">{children}</main>
      <footer className="border-t border-border">
        <div className="mx-auto w-full max-w-3xl px-4 py-4 md:px-6"><LegalLinks /></div>
      </footer>
    </div>
  );
}
```

`web/src/app/[locale]/(legal)/mentions-legales/page.tsx` :

```tsx
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import LegalDocument from "@/components/legal/LegalDocument";
import type { Locale } from "@/i18n/routing";
import { mentionsSections } from "@/lib/legal";
import { getLegal } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "legal.mentions" });
  return { title: t("title"), description: t("description") };
}

export default async function LegalNoticePage({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [legal, t, tl] = await Promise.all([getLegal(), getTranslations("legal.mentions"), getTranslations("legal")]);
  return <LegalDocument title={t("title")} updated={tl("updated", { date: legal.version })}
    sections={await mentionsSections(legal)} />;
}
```

`web/src/app/[locale]/(legal)/cgv/page.tsx` : même fichier avec `namespace: "legal.terms"`,
`getTranslations("legal.terms")`, `termsSections`, nom de fonction `TermsPage`.
`web/src/app/[locale]/(legal)/confidentialite/page.tsx` : même fichier avec `namespace: "legal.privacy"`,
`getTranslations("legal.privacy")`, `privacySections`, nom de fonction `PrivacyPage`. (Écrire les trois fichiers en
entier ; seuls ces noms changent.)

`web/src/components/landing/LandingFooter.tsx` : import `LegalLinks from "@/components/legal/LegalLinks"` ; dans la
barre du bas, remplacer `<span>{t("footer.copyright", …)}</span>` par

```tsx
        <div className="flex min-w-0 flex-col gap-1 sm:flex-row sm:items-center sm:gap-6">
          <span>{t("footer.copyright", { year: new Date().getFullYear(), product: BRAND.name })}</span>
          <LegalLinks />
        </div>
```

`web/src/app/[locale]/(auth)/AuthScreen.tsx` : sous le paragraphe `t("legal", …)`, ajouter
`<LegalLinks className="flex justify-center" />` (import `LegalLinks`).

- [ ] **Étape 4 : lancer les tests**

`docker compose run --rm --no-deps web npm test -- src/lib/legal src/components/legal src/components/landing
"src/app/[locale]/(auth)"` et `docker compose run --rm --no-deps web npx tsc --noEmit` (ignorer les erreurs dans les
fichiers de T12/T13 en cours) — attendu : vert. Contrôle visuel rapide, si T7 est faite :
`curl -s http://localhost:3010/fr/cgv | grep -c "Droit de rétractation"` → `1` (après `docker compose restart api`,
pour `GET /legal`).

- [ ] **Étape 5 : commit**

```bash
git add "web/src/app/[locale]/(legal)" web/src/components/legal/LegalDocument.tsx \
  web/src/components/legal/LegalDocument.test.tsx web/src/lib/legal.ts web/src/lib/legal.test.ts \
  web/src/components/landing/LandingFooter.tsx "web/src/app/[locale]/(auth)/AuthScreen.tsx"
git commit -m "feat(site): pages légales FR/EN et liens en pied de page"
```

---

### Tâche 12 : écrans d'authentification — case CGU, mot de passe oublié, nouveau mot de passe, confirmation

**Dépend de :** T10. **File du site, parallèle avec :** T11, T13 (et la file Python).

**Fichiers :**
- Créer : `web/src/components/app/auth/AuthCard.tsx`, `web/src/components/app/auth/ForgotPasswordForm.tsx`,
  `web/src/components/app/auth/ResetPasswordForm.tsx`, `web/src/components/app/auth/ConfirmEmail.tsx`,
  `web/src/components/app/auth/auth-pages.test.tsx`,
  `web/src/app/[locale]/(auth)/mot-de-passe-oublie/page.tsx`, `web/src/app/[locale]/(auth)/nouveau-mot-de-passe/page.tsx`,
  `web/src/app/[locale]/(auth)/confirmer-email/page.tsx`
- Modifier : `web/src/components/app/AuthForm.tsx`, `web/src/components/app/AuthForm.test.tsx`

**Interfaces :**
- Consomme : `POST /auth/signup` (avec `accept_terms`, `locale`), `POST /auth/password/forgot`,
  `POST /auth/password/reset`, `POST /auth/verify` (T5).
- Produit : `AuthCard({ title, subtitle?, children })`, `ForgotPasswordForm()`, `ResetPasswordForm({ token })`,
  `ConfirmEmail({ token })` (attribut `data-state` : `checking` | `done` | `error`).

- [ ] **Étape 1 : tests (ils échouent)**

`web/src/components/app/AuthForm.test.tsx` :
1. Les tests d'inscription qui vérifient le corps envoyé attendent désormais `{ email, password, username,
   accept_terms: true, locale: "fr" }` (ou `"en"`), et cochent la case avant l'envoi :
   `fireEvent.click(screen.getByRole("checkbox"))`. Le test qui vérifiait l'appel `PATCH /me` après l'inscription
   vérifie désormais qu'aucun `PATCH /me` n'est fait (la langue part avec l'inscription).
2. Ajouter :

```tsx
  it("inscription : case CGU obligatoire, liens vers les CGU et la confidentialité", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderForm({ mode: "signup" });
    fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: "a@b.fr" } });
    fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "pseudo" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "motdepasse" } });
    fireEvent.click(screen.getByRole("button", { name: "Créer mon compte" }));
    await waitFor(() => expect(screen.getByText("Accepte les CGU/CGV pour créer ton compte")).toBeTruthy());
    expect(fetchMock).not.toHaveBeenCalledWith("/backend/auth/signup", expect.anything());
    expect(screen.getByRole("link", { name: "CGU/CGV" }).getAttribute("href")).toContain("/cgv");
    expect(screen.getByRole("link", { name: "politique de confidentialité" }).getAttribute("href")).toContain("/confidentialite");
  });

  it("connexion : lien « Mot de passe oublié ? »", () => {
    renderForm();
    expect(screen.getByRole("link", { name: "Mot de passe oublié ?" }).getAttribute("href")).toContain("/mot-de-passe-oublie");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
```

(Le faux `Link` du fichier reçoit maintenant aussi des `href` texte : le remplacer par
`({ href, children, className }: { href: string | { pathname: string; query?: Record<string, string> }; children:
React.ReactNode; className?: string }) => <a href={typeof href === "string" ? href : `${href.pathname}?${new
URLSearchParams(href.query)}`} className={className}>{children}</a>`.)

`web/src/components/app/auth/auth-pages.test.tsx` :

```tsx
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

import ConfirmEmail from "./ConfirmEmail";
import ForgotPasswordForm from "./ForgotPasswordForm";
import ResetPasswordForm from "./ResetPasswordForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const wrap = (ui: React.ReactNode) => render(<NextIntlClientProvider locale="fr" messages={fr}>{ui}</NextIntlClientProvider>);
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("mot de passe oublié", () => {
  it("même message que le compte existe ou non", async () => {
    const fetchMock = vi.fn(async () => json({ sent: true }, 202));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ForgotPasswordForm />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Envoyer le lien" }).hasAttribute("disabled")).toBe(false));
    fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: "Moi@Ex.fr" } });
    fireEvent.click(screen.getByRole("button", { name: "Envoyer le lien" }));
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Si un compte existe"));
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/password/forgot", expect.objectContaining({
      method: "POST", body: JSON.stringify({ email: "moi@ex.fr" }) }));
  });
});

describe("nouveau mot de passe", () => {
  it("envoie le jeton, puis propose la connexion", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ResetPasswordForm token="jeton-123" />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Enregistrer le mot de passe" }).hasAttribute("disabled")).toBe(false));
    fireEvent.change(screen.getByLabelText("Nouveau mot de passe"), { target: { value: "nouveaumdp" } });
    fireEvent.change(screen.getByLabelText("Confirmer le mot de passe"), { target: { value: "nouveaumdp" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer le mot de passe" }));
    await waitFor(() => expect(screen.getByRole("link", { name: "Se connecter" })).toBeTruthy());
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/password/reset", expect.objectContaining({
      body: JSON.stringify({ token: "jeton-123", new_password: "nouveaumdp" }) }));
  });

  it.each([["invalid_token", "Ce lien n'est plus valable"], ["expired_token", "Ce lien a expiré"]])(
    "lien refusé (%s) : message et lien vers une nouvelle demande", async (code, text) => {
      vi.stubGlobal("fetch", vi.fn(async () => json({ detail: { code } }, 400)));
      wrap(<ResetPasswordForm token="x" />);
      await waitFor(() => expect(screen.getByRole("button", { name: "Enregistrer le mot de passe" }).hasAttribute("disabled")).toBe(false));
      fireEvent.change(screen.getByLabelText("Nouveau mot de passe"), { target: { value: "nouveaumdp" } });
      fireEvent.change(screen.getByLabelText("Confirmer le mot de passe"), { target: { value: "nouveaumdp" } });
      fireEvent.click(screen.getByRole("button", { name: "Enregistrer le mot de passe" }));
      await waitFor(() => expect(screen.getByRole("alert").textContent).toContain(text));
      expect(screen.getByRole("link", { name: "Demander un nouveau lien" }).getAttribute("href")).toBe("/mot-de-passe-oublie");
    });
});

describe("confirmation d'adresse", () => {
  it("confirme une seule fois au chargement", async () => {
    const fetchMock = vi.fn(async () => json({ verified: true }));
    vi.stubGlobal("fetch", fetchMock);
    const { container } = wrap(<ConfirmEmail token="jeton-123" />);
    await waitFor(() => expect(container.querySelector("[data-state='done']")).not.toBeNull());
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("link", { name: "Aller au tableau de bord" }).getAttribute("href")).toBe("/app");
  });

  it("lien expiré", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: { code: "expired_token" } }, 400)));
    const { container } = wrap(<ConfirmEmail token="x" />);
    await waitFor(() => expect(container.querySelector("[data-state='error']")).not.toBeNull());
    expect(screen.getByRole("alert").textContent).toContain("Ce lien a expiré");
  });
});
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm web npm test -- src/components/app` — attendu : modules absents, case absente.

- [ ] **Étape 3 : formulaire d'inscription** — dans `web/src/components/app/AuthForm.tsx` :

1. Imports : `Controller` depuis `react-hook-form`, `Checkbox` depuis `@/components/ui/checkbox`.
2. `ErrorKey` reçoit `| "termsRequired"`.
3. Schémas :

```tsx
const loginSchema = z.object({ ...base, username: z.string(), terms: z.boolean() });
const signupSchema = z.object({ ...base, username: usernameSchema, terms: z.boolean().refine((v) => v, "termsRequired") });
```

4. `useForm` : récupérer aussi `control` ; `defaultValues: { email: "", password: "", username: "", terms: false }`.
5. Corps envoyé : `JSON.stringify(signup ? { email, password, username, accept_terms: true, locale } : { email,
   password })`.
6. Dans la branche 422 de l'inscription, avant le test du pseudo :

```tsx
        if (fields.includes("accept_terms")) {
          setFieldError("terms", { message: "termsRequired" });
          return fail(te("termsRequired"));
        }
```

7. Supprimer l'appel `PATCH /me` qui suivait l'inscription (la langue part avec l'inscription) ; garder la branche de
   la connexion (`else if (!hasLocaleCookie())`) en la transformant en `if (!signup && !hasLocaleCookie())`.
8. `const termsError = fieldError(errors.terms?.message);` et, juste avant le `<Field>` du bouton d'envoi :

```tsx
        {signup && (
          <Field orientation="horizontal" data-invalid={termsError ? true : undefined}>
            <Controller name="terms" control={control} render={({ field }) => (
              <Checkbox id="auth-terms" checked={field.value} onBlur={field.onBlur}
                onCheckedChange={(v) => field.onChange(v === true)}
                aria-invalid={termsError ? true : undefined}
                aria-describedby={termsError ? "auth-terms-error" : undefined} />
            )} />
            <div className="flex flex-col gap-1">
              <FieldLabel htmlFor="auth-terms" className="font-normal leading-snug">
                {t.rich("terms", {
                  terms: (c) => <Link href="/cgv" target="_blank" className={INLINE_LINK}>{c}</Link>,
                  privacy: (c) => <Link href="/confidentialite" target="_blank" className={INLINE_LINK}>{c}</Link>,
                })}
              </FieldLabel>
              {termsError && <FieldError id="auth-terms-error" role={undefined}>{termsError}</FieldError>}
            </div>
          </Field>
        )}
```

   avec, en tête du fichier : `const INLINE_LINK = "rounded-sm font-medium text-accent-ink underline underline-offset-4
   outline-none focus-visible:ring-2 focus-visible:ring-focus";`.
9. Connexion : sous le champ mot de passe (dans son `<Field>`, après l'aide ou l'erreur), ajouter

```tsx
          {!signup && (
            <Link href="/mot-de-passe-oublie"
              className="inline-flex min-h-10 w-fit items-center self-end rounded-sm text-sm text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus md:min-h-0">
              {t("forgotLink")}
            </Link>
          )}
```

- [ ] **Étape 4 : écrans** — `web/src/components/app/auth/AuthCard.tsx` :

```tsx
import { useTranslations } from "next-intl";
import Logo from "@/components/app/Logo";
import LegalLinks from "@/components/legal/LegalLinks";
import { Card } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";

/** Carte centrée des écrans hors connexion (mot de passe oublié, nouveau mot de passe, confirmation d'adresse). */
export default function AuthCard({ title, subtitle, children }: {
  title: string; subtitle?: string; children: React.ReactNode;
}) {
  const tc = useTranslations("common");
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center bg-canvas px-4 py-6 md:p-10">
      <div className="flex w-full max-w-md flex-col gap-6">
        <Card className="flex flex-col gap-6 p-6 md:p-8">
          <div className="flex flex-col items-center gap-2 text-center">
            <Link href="/" aria-label={tc("home")} className="mb-2 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-focus">
              <Logo className="text-2xl" />
            </Link>
            <h1 className="font-heading text-2xl font-bold text-ink">{title}</h1>
            {subtitle && <p className="text-sm text-balance text-ink-muted">{subtitle}</p>}
          </div>
          {children}
        </Card>
        <LegalLinks className="flex justify-center" />
      </div>
    </main>
  );
}
```

`web/src/components/app/auth/ForgotPasswordForm.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

const schema = z.object({ email: z.string().trim().toLowerCase().pipe(z.email("emailInvalid").max(254, "emailTooLong")) });

/** Demande d'un lien de réinitialisation ; même réponse que le compte existe ou non. */
export default function ForgotPasswordForm() {
  const t = useTranslations("auth");
  const te = useTranslations("errors");
  const hydrated = useHydrated();
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { email: "" },
  });

  async function submit({ email }: z.output<typeof schema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/password/forgot`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }),
      });
    } catch {
      return setError(te("unreachable"));
    }
    if (r.status === 429) return setError(te("tooManyAttempts"));
    if (!r.ok) return setError(te("generic"));
    setSent(true);
  }

  const emailError = errors.email?.message ? te(errors.email.message as "emailInvalid" | "emailTooLong") : null;
  return (
    <div className="flex flex-col gap-4">
      {sent ? (
        <p role="status" className="rounded-md bg-success px-3 py-2 text-sm text-success-ink">{t("forgot.sent")}</p>
      ) : (
        <form method="post" onSubmit={handleSubmit(submit)} noValidate className="flex flex-col gap-4">
          <Field data-invalid={emailError ? true : undefined}>
            <FieldLabel htmlFor="forgot-email">{t("email")}</FieldLabel>
            <Input id="forgot-email" type="email" autoComplete="email" inputMode="email" maxLength={254}
              aria-invalid={emailError ? true : undefined} aria-describedby={emailError ? "forgot-email-error" : undefined}
              {...register("email")} />
            {emailError && <FieldError id="forgot-email-error" role={undefined}>{emailError}</FieldError>}
          </Field>
          <Button type="submit" size="lg" disabled={!hydrated || isSubmitting} className="w-full">{t("forgot.submit")}</Button>
          {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
        </form>
      )}
      <Link href="/connexion"
        className="inline-flex min-h-10 items-center justify-center rounded-sm text-sm font-medium text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus">
        {t("forgot.back")}
      </Link>
    </div>
  );
}
```

`web/src/components/app/auth/ResetPasswordForm.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

type ErrorKey = "passwordTooShort" | "passwordTooLong" | "passwordMismatch";
const schema = z.object({
  password: z.string().min(8, "passwordTooShort").max(128, "passwordTooLong"),
  confirm: z.string(),
}).refine((v) => v.password === v.confirm, { path: ["confirm"], message: "passwordMismatch" });
const LINK = "inline-flex min-h-10 items-center justify-center rounded-sm text-sm font-medium text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus";

/** Nouveau mot de passe à partir du lien reçu (usage unique, 1 h) ; toutes les sessions sont fermées. */
export default function ResetPasswordForm({ token }: { token: string }) {
  const t = useTranslations("auth.reset");
  const te = useTranslations("errors");
  const hydrated = useHydrated();
  const [done, setDone] = useState(false);
  const [error, setError] = useState<{ text: string; renew: boolean } | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema), defaultValues: { password: "", confirm: "" },
  });

  async function submit({ password }: z.output<typeof schema>) {
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/auth/password/reset`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, new_password: password }),
      });
    } catch {
      return setError({ text: te("unreachable"), renew: false });
    }
    if (r.status === 204) return setDone(true);
    if (r.status === 429) return setError({ text: te("tooManyAttempts"), renew: false });
    let code: unknown = null;
    try { code = (await r.json())?.detail?.code; } catch { /* corps illisible */ }
    if (code === "expired_token") return setError({ text: te("expiredToken"), renew: true });
    if (code === "invalid_token") return setError({ text: te("invalidToken"), renew: true });
    setError({ text: te("generic"), renew: false });
  }

  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <p role="status" className="rounded-md bg-success px-3 py-2 text-sm text-success-ink">{t("done")}</p>
        <Link href="/connexion" className={LINK}>{t("toLogin")}</Link>
      </div>
    );
  }
  const fieldError = (k?: string) => (k ? te(k as ErrorKey) : null);
  const pwError = fieldError(errors.password?.message);
  const confirmError = fieldError(errors.confirm?.message);
  return (
    <form method="post" onSubmit={handleSubmit(submit)} noValidate className="flex flex-col gap-4">
      <Field data-invalid={pwError ? true : undefined}>
        <FieldLabel htmlFor="reset-password">{t("password")}</FieldLabel>
        <Input id="reset-password" type="password" autoComplete="new-password" aria-invalid={pwError ? true : undefined}
          aria-describedby={pwError ? "reset-password-error" : "reset-password-hint"} {...register("password")} />
        {pwError ? <FieldError id="reset-password-error" role={undefined}>{pwError}</FieldError>
          : <FieldDescription id="reset-password-hint">{t("passwordHint")}</FieldDescription>}
      </Field>
      <Field data-invalid={confirmError ? true : undefined}>
        <FieldLabel htmlFor="reset-confirm">{t("confirm")}</FieldLabel>
        <Input id="reset-confirm" type="password" autoComplete="new-password" aria-invalid={confirmError ? true : undefined}
          aria-describedby={confirmError ? "reset-confirm-error" : undefined} {...register("confirm")} />
        {confirmError && <FieldError id="reset-confirm-error" role={undefined}>{confirmError}</FieldError>}
      </Field>
      <Button type="submit" size="lg" disabled={!hydrated || isSubmitting} className="w-full">{t("submit")}</Button>
      {error && (
        <div className="flex flex-col gap-2">
          <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error.text}</p>
          {error.renew && <Link href="/mot-de-passe-oublie" className={LINK}>{t("requestNew")}</Link>}
        </div>
      )}
    </form>
  );
}
```

`web/src/components/app/auth/ConfirmEmail.tsx` :

```tsx
"use client";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";

const LINK = "inline-flex min-h-10 items-center justify-center rounded-full bg-accent px-5 text-sm font-medium text-white outline-none hover:bg-accent-hover focus-visible:ring-2 focus-visible:ring-focus focus-visible:ring-offset-2";

/** Confirme l'adresse au chargement (POST, une seule fois : les aperçus de liens des messageries font des GET). */
export default function ConfirmEmail({ token }: { token: string }) {
  const t = useTranslations("auth.confirm");
  const te = useTranslations("errors");
  const [state, setState] = useState<"checking" | "done" | "error">("checking");
  const [message, setMessage] = useState("");
  const sent = useRef(false);

  useEffect(() => {
    if (sent.current) return;
    sent.current = true;
    (async () => {
      try {
        const r = await fetch(`${BACKEND}/auth/verify`, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
        });
        if (r.ok) return setState("done");
        let code: unknown = null;
        try { code = (await r.json())?.detail?.code; } catch { /* corps illisible */ }
        setMessage(te(code === "expired_token" ? "expiredToken" : code === "invalid_token" ? "invalidToken"
          : r.status === 429 ? "tooManyAttempts" : "generic"));
      } catch {
        setMessage(te("unreachable"));
      }
      setState("error");
    })();
  }, [token, te]);

  return (
    <div data-state={state} className="flex flex-col gap-4">
      {state === "checking" && <p role="status" className="text-center text-sm text-ink-muted">{t("checking")}</p>}
      {state === "done" && <p role="status" className="rounded-md bg-success px-3 py-2 text-sm text-success-ink">{t("done")}</p>}
      {state === "error" && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{message}</p>}
      {state !== "checking" && <Link href="/app" className={LINK}>{t("toApp")}</Link>}
    </div>
  );
}
```

Pages (même modèle pour les trois) — `web/src/app/[locale]/(auth)/nouveau-mot-de-passe/page.tsx` :

```tsx
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthCard from "@/components/app/auth/AuthCard";
import ResetPasswordForm from "@/components/app/auth/ResetPasswordForm";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ jeton?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "auth.reset" });
  return { title: t("title"), robots: { index: false, follow: false } };
}

export default async function ResetPasswordPage({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [t, { jeton }] = await Promise.all([getTranslations("auth.reset"), searchParams]);
  const token = typeof jeton === "string" ? jeton : "";
  return (
    <AuthCard title={t("title")} subtitle={token ? t("subtitle") : undefined}>
      {token ? <ResetPasswordForm token={token} /> : (
        <div className="flex flex-col gap-3">
          <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{t("missing")}</p>
          <Link href="/mot-de-passe-oublie" className="text-center text-sm font-medium text-accent-ink underline underline-offset-4">{t("requestNew")}</Link>
        </div>
      )}
    </AuthCard>
  );
}
```

`web/src/app/[locale]/(auth)/confirmer-email/page.tsx` : même structure, espace de noms `auth.confirm`, titre
`t("title")` sans sous-titre, contenu `token ? <ConfirmEmail token={token} /> : <p role="alert" …>{t("missing")}</p>`
(sans lien), fonction `ConfirmEmailPage`.

`web/src/app/[locale]/(auth)/mot-de-passe-oublie/page.tsx` : sans `searchParams` ; espace de noms `auth.forgot` ;
`<AuthCard title={t("title")} subtitle={t("subtitle")}><ForgotPasswordForm /></AuthCard>` ; fonction
`ForgotPasswordPage` ; métadonnées `{ title: t("title") }`.

(Écrire les trois pages en entier.)

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm --no-deps web npm test -- src/components/app/AuthForm src/components/app/auth` et
`docker compose run --rm --no-deps web npx tsc --noEmit` (ignorer les erreurs dans les fichiers de T11/T13 en cours)
— attendu : vert.

- [ ] **Étape 6 : commit**

```bash
git add web/src/components/app/AuthForm.tsx web/src/components/app/AuthForm.test.tsx web/src/components/app/auth \
  "web/src/app/[locale]/(auth)/mot-de-passe-oublie" "web/src/app/[locale]/(auth)/nouveau-mot-de-passe" \
  "web/src/app/[locale]/(auth)/confirmer-email"
git commit -m "feat(site): CGU à l'inscription, mot de passe oublié et confirmation d'adresse"
```

---

### Tâche 13 : paramètres (notifications, suppression du compte), bandeau « adresse à confirmer », noindex hors prod

**Dépend de :** T10. **File du site, parallèle avec :** T11, T12 (et la file Python).

**Fichiers :**
- Créer : `web/src/components/app/VerifyBanner.tsx`, `web/src/components/app/VerifyBanner.test.tsx`,
  `web/src/components/app/settings/NotificationsForm.tsx`, `web/src/components/app/settings/DeleteAccountForm.tsx`,
  `web/src/components/app/settings/account-forms.test.tsx`, `web/src/lib/seo.ts`, `web/src/lib/seo.test.ts`,
  `web/src/app/robots.ts`
- Modifier : `web/src/lib/settings.ts`, `web/src/app/[locale]/app/settings/page.tsx`,
  `web/src/components/app/AppShell.tsx`, `web/src/app/[locale]/app/layout.tsx`,
  `web/src/app/[locale]/app/layout.test.tsx`, `web/src/app/[locale]/layout.tsx`,
  `web/src/components/landing/SubscribeButton.tsx`

**Interfaces :**
- Produit : onglets `notifications` et `account` dans `SETTINGS_TABS` (en plus de ceux de D3) ;
  `NotificationsForm({ initial })`, `DeleteAccountForm()`, `VerifyBanner({ email })` ;
  `AppShell` reçoit `unverifiedEmail?: string | null` (bandeau) et affiche `LegalLinks` en pied de page (sauf
  éditeur plein écran) ; `robotsFor(env) -> Metadata["robots"]` ; `/robots.txt` dynamique.
- Refus « adresse à confirmer » dans les écrans de D3 : `BillingPanel` et `AddVideoDialog` affichent déjà
  `billing.errors.<code>` / `addVideo.errors.<code>` (clés `email_unverified`, `rate_limited` ajoutées par T10) ;
  seul `SubscribeButton` (accueil, compte connecté) ne connaît que deux codes : il affiche aussi
  `email_unverified`.

- [ ] **Étape 1 : tests (ils échouent)**

`web/src/lib/seo.test.ts` :

```ts
import { afterEach, expect, it, vi } from "vitest";
import { robotsFor } from "./seo";
import robots from "../app/robots";

afterEach(() => vi.unstubAllEnvs());

it("noindex hors prod, indexable en prod", () => {
  expect(robotsFor("prod")).toBeUndefined();
  expect(robotsFor("local")).toEqual({ index: false, follow: false });
  expect(robotsFor(undefined)).toEqual({ index: false, follow: false });
});

it("robots.txt selon CF_ENV", () => {
  vi.stubEnv("CF_ENV", "local");
  expect(robots()).toEqual({ rules: { userAgent: "*", disallow: "/" } });
  vi.stubEnv("CF_ENV", "prod");
  expect(robots()).toEqual({ rules: { userAgent: "*", allow: "/", disallow: ["/fr/app", "/en/app", "/backend/"] } });
});
```

`web/src/components/app/VerifyBanner.test.tsx` :

```tsx
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
import VerifyBanner from "./VerifyBanner";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

it("annonce l'adresse et renvoie le lien", async () => {
  const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  render(<NextIntlClientProvider locale="fr" messages={fr}><VerifyBanner email="moi@ex.fr" /></NextIntlClientProvider>);
  expect(screen.getByRole("status").textContent).toContain("moi@ex.fr");
  fireEvent.click(screen.getByRole("button", { name: "Renvoyer le lien" }));
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Lien envoyé. Pense à regarder dans les courriers indésirables."));
  expect(fetchMock).toHaveBeenCalledWith("/backend/auth/verify/resend", expect.objectContaining({ method: "POST" }));
});

it("trop de demandes", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 429 })));
  render(<NextIntlClientProvider locale="fr" messages={fr}><VerifyBanner email="moi@ex.fr" /></NextIntlClientProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Renvoyer le lien" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Trop de tentatives, réessaie dans quelques minutes"));
});
```

`web/src/components/app/settings/account-forms.test.tsx` :

```tsx
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const nav = vi.hoisted(() => ({ go: vi.fn() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), navigation: nav }));

import DeleteAccountForm from "./DeleteAccountForm";
import NotificationsForm from "./NotificationsForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });
const wrap = (ui: React.ReactNode) => render(<NextIntlClientProvider locale="fr" messages={fr}>{ui}</NextIntlClientProvider>);

it("notifications : enregistre le choix, revient en arrière en cas d'erreur", async () => {
  const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  wrap(<NotificationsForm initial />);
  const sw = screen.getByRole("switch", { name: "Clips prêts" });
  await waitFor(() => expect(sw.hasAttribute("disabled")).toBe(false));
  fireEvent.click(sw);
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Préférence enregistrée"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/me", expect.objectContaining({
    method: "PATCH", body: JSON.stringify({ notify_clips_ready: false }) }));
  fetchMock.mockResolvedValueOnce(new Response("{}", { status: 500 }));
  fireEvent.click(sw);
  await waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(sw.getAttribute("aria-checked")).toBe("false");
});

it("suppression : mot de passe exigé, erreurs, puis retour à l'accueil", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: "Mot de passe incorrect" }), { status: 400 }));
  vi.stubGlobal("fetch", fetchMock);
  wrap(<DeleteAccountForm />);
  const button = screen.getByRole("button", { name: "Supprimer définitivement mon compte" });
  expect(button.hasAttribute("disabled")).toBe(true);
  fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "mauvais!!" } });
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(false));
  fireEvent.click(button);
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Mot de passe incorrect"));
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: "videos_processing" } }), { status: 409 }));
  fireEvent.click(button);
  await waitFor(() => expect(screen.getByRole("alert").textContent)
    .toBe("Attends la fin du traitement de tes vidéos avant de supprimer ton compte."));
  fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
  fireEvent.click(button);
  await waitFor(() => expect(nav.go).toHaveBeenCalledWith("/fr"));
  expect(fetchMock).toHaveBeenLastCalledWith("/backend/me", expect.objectContaining({
    method: "DELETE", body: JSON.stringify({ password: "mauvais!!" }) }));
});
```

`web/src/app/[locale]/app/layout.test.tsx` : le compte simulé reçoit `email_verified: true, notify_clips_ready:
true` ; ajouter un test : avec `email_verified: false`, `el.props.unverifiedEmail` vaut l'e-mail ; avec `true`, il
vaut `null`.

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm web npm test` — attendu : modules absents.

- [ ] **Étape 3 : code**

`web/src/lib/seo.ts` :

```ts
import type { Metadata } from "next";

/** Hors prod (CF_ENV ≠ prod, lu à l'exécution par le serveur du site) : pages non indexées. */
export function robotsFor(env: string | undefined): Metadata["robots"] {
  return env === "prod" ? undefined : { index: false, follow: false };
}
```

`web/src/app/robots.ts` :

```ts
import type { MetadataRoute } from "next";

export const dynamic = "force-dynamic";   // CF_ENV lu au démarrage du conteneur, pas à la construction de l'image

export default function robots(): MetadataRoute.Robots {
  return process.env.CF_ENV === "prod"
    ? { rules: { userAgent: "*", allow: "/", disallow: ["/fr/app", "/en/app", "/backend/"] } }
    : { rules: { userAgent: "*", disallow: "/" } };
}
```

`web/src/app/[locale]/layout.tsx`, `generateMetadata` : renvoyer `{ title: { template: …, default: … }, robots:
robotsFor(process.env.CF_ENV) }` (import `robotsFor`) et ajouter `export const dynamic = "force-dynamic";` seulement
si `next build` fige la valeur (vérifier à la tâche 14 : `docker run -e CF_ENV=prod … curl / | grep robots` ne doit
rien trouver).

`web/src/components/landing/SubscribeButton.tsx`, dans `subscribe`, la ligne `setError(…)` devient :

```tsx
      const code = e instanceof BillingError ? e.code : "generic";
      setError(code === "billing_unavailable" || code === "email_unverified" ? tb(code) : tb("generic"));
```

(`BillingPanel` et `AddVideoDialog` n'ont rien à changer : ils affichent le message du code reçu.) Le bandeau du
backoffice explique la marche à suivre.

`web/src/lib/settings.ts` : ajouter `"notifications"` avant `"appearance"` et `"account"` en dernier dans
`SETTINGS_TABS`, sans toucher aux autres onglets (D3 a ajouté `billing`).

`web/src/components/app/settings/NotificationsForm.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { apiFetch, BACKEND } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

/** E-mails facultatifs : « clips prêts » (enregistré dès le changement). */
export default function NotificationsForm({ initial }: { initial: boolean }) {
  const t = useTranslations("settings.notifications");
  const te = useTranslations("errors");
  const hydrated = useHydrated();
  const [on, setOn] = useState(initial);
  const [busy, setBusy] = useState(false);

  async function change(value: boolean) {
    setBusy(true);
    setOn(value);
    try {
      const r = await apiFetch(`${BACKEND}/me`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notify_clips_ready: value }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      toast.success(t("saved"));
    } catch {
      setOn(!value);
      toast.error(te("generic"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex max-w-md items-start justify-between gap-4">
      <div className="flex min-w-0 flex-col gap-1">
        <Label htmlFor="notify-clips">{t("clipsReady")}</Label>
        <p id="notify-clips-hint" className="text-sm text-ink-muted">{t("clipsReadyHint")}</p>
      </div>
      <Switch id="notify-clips" checked={on} disabled={!hydrated || busy} onCheckedChange={change}
        aria-describedby="notify-clips-hint" />
    </div>
  );
}
```

`web/src/components/app/settings/DeleteAccountForm.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { BACKEND, navigation } from "@/lib/api";
import { useHydrated } from "@/lib/useHydrated";

/** Suppression définitive du compte, confirmée par le mot de passe (DELETE /me), puis retour à l'accueil. */
export default function DeleteAccountForm() {
  const t = useTranslations("settings.account");
  const te = useTranslations("errors");
  const locale = useLocale();
  const hydrated = useHydrated();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function fail(message: string) {
    setError(message);
    toast.error(message);
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!password) return;
    setBusy(true);
    setError(null);
    let r: Response;
    try {
      r = await fetch(`${BACKEND}/me`, {
        method: "DELETE", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ password }),
      });
    } catch {
      setBusy(false);
      return fail(te("unreachable"));
    }
    if (r.status === 204) {
      toast.success(t("done"));
      navigation.go(`/${locale}`);
      return;
    }
    setBusy(false);
    fail(te(r.status === 400 ? "passwordWrong" : r.status === 409 ? "videosProcessing"
      : r.status === 429 ? "tooManyAttempts" : r.status === 503 ? "unreachable" : "generic"));
  }

  return (
    <form method="post" onSubmit={submit} className="flex max-w-md flex-col gap-4 rounded-lg border border-danger-ink/40 p-4">
      <h3 className="font-medium text-ink">{t("deleteTitle")}</h3>
      <p className="text-sm text-ink-muted">{t("deleteText")}</p>
      <div className="flex flex-col gap-2">
        <Label htmlFor="delete-password">{t("password")}</Label>
        <Input id="delete-password" type="password" autoComplete="current-password" value={password}
          onChange={(e) => setPassword(e.target.value)} />
      </div>
      <Button type="submit" variant="destructive" disabled={!hydrated || busy || !password} className="w-full sm:w-fit">
        {t("submit")}
      </Button>
      {error && <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{error}</p>}
    </form>
  );
}
```

`web/src/app/[locale]/app/settings/page.tsx`, dans `panels` : ajouter
`notifications: <NotificationsForm initial={user.notify_clips_ready} />` et `account: <DeleteAccountForm />`
(imports correspondants).

`web/src/components/app/VerifyBanner.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { apiFetch, BACKEND } from "@/lib/api";

/** Bandeau du backoffice tant que l'adresse n'est pas confirmée : paiement et ajout de vidéo refusés (403). */
export default function VerifyBanner({ email }: { email: string }) {
  const t = useTranslations("auth.verifyBanner");
  const te = useTranslations("errors");
  const [busy, setBusy] = useState(false);

  async function resend() {
    setBusy(true);
    try {
      const r = await apiFetch(`${BACKEND}/auth/verify/resend`, { method: "POST" });
      if (r.status === 204) toast.success(t("sent"));
      else if (r.status === 409) location.reload();          // déjà confirmée (dans un autre onglet)
      else toast.error(te(r.status === 429 ? "tooManyAttempts" : "generic"));
    } catch {
      toast.error(te("unreachable"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div role="status"
      className="flex flex-col gap-3 border-b border-border bg-warning px-4 py-3 text-sm text-warning-ink sm:flex-row sm:items-center sm:justify-between md:px-6">
      <p className="min-w-0 break-words">{t("text", { email })}</p>
      <Button size="sm" variant="secondary" onClick={resend} disabled={busy} className="w-full shrink-0 sm:w-auto">
        {t("resend")}
      </Button>
    </div>
  );
}
```

`web/src/components/app/AppShell.tsx` : nouvelle prop `unverifiedEmail?: string | null` ; dans `SidebarInset`,
juste après `<AppTopbar … />`, `{unverifiedEmail && <VerifyBanner email={unverifiedEmail} />}` ; après `</main>`,
`{!bleed && <footer className="mx-auto w-full max-w-screen-xl px-4 pb-6 md:px-6"><LegalLinks /></footer>}` (l'éditeur
plein écran n'a pas de pied de page : il occupe toute la hauteur).

`web/src/app/[locale]/app/layout.tsx` : passer `unverifiedEmail={user.email_verified ? null : user.email}` à
`AppShell`.

- [ ] **Étape 4 : lancer les tests**

`docker compose run --rm --no-deps web npm test -- src/lib/seo src/components/app/VerifyBanner
src/components/app/settings src/components/app/AppShell src/components/landing "src/app/[locale]/app"` et
`docker compose run --rm --no-deps web npx tsc --noEmit` (ignorer les erreurs dans les fichiers de T11/T12 en cours)
— attendu : vert. Vérifier : `curl -s http://localhost:3010/robots.txt` → `Disallow: /` ; `curl -s http://localhost:3010/fr | grep -o
'<meta name="robots"[^>]*>'` → `noindex, nofollow`.

- [ ] **Étape 5 : commit**

```bash
git add web/src/components/app/VerifyBanner.tsx web/src/components/app/VerifyBanner.test.tsx \
  web/src/components/app/settings/NotificationsForm.tsx web/src/components/app/settings/DeleteAccountForm.tsx \
  web/src/components/app/settings/account-forms.test.tsx web/src/lib/seo.ts web/src/lib/seo.test.ts \
  web/src/app/robots.ts web/src/lib/settings.ts "web/src/app/[locale]/app/settings/page.tsx" \
  web/src/components/app/AppShell.tsx "web/src/app/[locale]/app/layout.tsx" "web/src/app/[locale]/app/layout.test.tsx" \
  "web/src/app/[locale]/layout.tsx" web/src/components/landing/SubscribeButton.tsx
git commit -m "feat(site): notifications, suppression du compte, bandeau de confirmation et noindex"
```

---
### Tâche 14 : images de production, `compose.prod.yaml`, Caddy, modèle `.env.prod.example`

**Dépend de :** T1, T9b (ordre de la file). **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `docker/api.prod.Dockerfile`, `docker/web.prod.Dockerfile`, `compose.prod.yaml`, `deploy/Caddyfile`,
  `.env.prod.example`, `scripts/check-deploy.sh`, `tests/test_deploy_files.py`
- Modifier : `web/next.config.ts`, `.dockerignore`, `.gitignore`

**Interfaces :**
- Produit : images `clipy-api` (api, worker-io, backup, migrate : Python, ffmpeg, yt-dlp + deno, client PostgreSQL
  16, `config/`, `prompts/`, `alembic.ini` ; utilisateur non root) et `clipy-web` (Next.js `standalone`, `API_URL`
  figé à `http://api:8000` à la construction pour le relais `/backend`).
- Produit (`compose.prod.yaml`, projet `clipy`) : services `caddy`, `db`, `api`, `web`, `worker-io`, `backup`,
  `migrate` (profil `tools`) ; images `${CLIPY_REGISTRY:-ghcr.io/eliesi}/clipy-{api,web}:${CLIPY_TAG}` ; secrets lus
  dans `.env.prod` ; seuls ports publiés : 80, 443 (et 443/udp) par Caddy.
- Produit (`deploy/Caddyfile`) : `{$CLIPY_DOMAIN}` → `web:3000`, `/backend/billing/webhook` → `api:8000/billing/
  webhook` (corps intact pour la signature Stripe), `/backend/admin*` et `/backend/tasks*` → 404 (routes de la ligne
  de commande, jamais depuis Internet), `www.{$CLIPY_DOMAIN}` → redirection permanente, en-têtes HSTS,
  `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`, journal d'accès tourné. Caddy (≥ 2.5) ignore le
  `X-Forwarded-For` envoyé par le client et pose l'adresse réelle ; le relais `/backend` de Next la transmet à l'API
  (base de `ratelimit.client_ip`).
- Produit : `scripts/check-deploy.sh [--images]` (valide `compose.prod.yaml` et le Caddyfile, construit les images
  avec `--images`).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_deploy_files.py` :

```python
"""Fichiers de déploiement : services, ports, images, secrets attendus (la validation par Docker et Caddy est faite
par scripts/check-deploy.sh, en CI et avant chaque fusion)."""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "compose.prod.yaml").exists(), reason="fichiers absents de l'image")


def compose() -> dict:
    return yaml.safe_load((ROOT / "compose.prod.yaml").read_text(encoding="utf-8"))


def test_services_ports_and_images():
    services = compose()["services"]
    assert set(services) == {"caddy", "db", "api", "web", "worker-io", "backup", "migrate"}
    for name, svc in services.items():
        if name == "caddy":
            assert svc["ports"] == ["80:80", "443:443", "443:443/udp"]
        else:
            assert "ports" not in svc, f"{name} ne doit publier aucun port"
    for name in ("api", "worker-io", "backup", "migrate"):
        assert re.search(r"clipy-api:\$\{CLIPY_TAG", services[name]["image"]), name
        assert services[name]["environment"]["CF_ENV"] == "prod"
        assert services[name]["env_file"] == [".env.prod"]
    assert re.search(r"clipy-web:\$\{CLIPY_TAG", services["web"]["image"])
    assert services["web"]["environment"]["CF_ENV"] == "prod"
    assert services["migrate"]["profiles"] == ["tools"] and services["migrate"]["command"] == "alembic upgrade head"
    text = (ROOT / "compose.prod.yaml").read_text(encoding="utf-8")
    assert "minio" not in text and "worker-gpu" not in text and "rustfs" not in text


def test_env_prod_example_lists_every_required_setting_without_values():
    lines = (ROOT / ".env.prod.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if l and not l.startswith("#"))
    for name in ("CF_ADMIN_TOKEN", "CF_STRIPE_SECRET_KEY", "CF_STRIPE_WEBHOOK_SECRET", "CF_BREVO_API_KEY",
                 "CF_ADMIN_EMAIL", "CF_SITE_URL", "CF_ALLOWED_ORIGINS", "CF_S3_ENDPOINT", "CF_S3_PUBLIC_ENDPOINT",
                 "CF_S3_ACCESS_KEY_ID", "CF_S3_SECRET_ACCESS_KEY", "CF_S3_BUCKET", "CF_BACKUP_ACCESS_KEY_ID",
                 "CF_BACKUP_SECRET_ACCESS_KEY", "CF_BACKUP_BUCKET", "CF_BRAIN_BACKEND", "ANTHROPIC_API_KEY",
                 "CF_DATABASE_URL", "POSTGRES_PASSWORD", "CLIPY_DOMAIN", "ACME_EMAIL"):
        assert name in values, name
    secrets = ("CF_ADMIN_TOKEN", "CF_STRIPE_SECRET_KEY", "CF_STRIPE_WEBHOOK_SECRET", "CF_BREVO_API_KEY",
               "CF_S3_SECRET_ACCESS_KEY", "CF_BACKUP_SECRET_ACCESS_KEY", "ANTHROPIC_API_KEY", "POSTGRES_PASSWORD")
    assert all(values[s] == "" for s in secrets)
    assert values["CF_S3_BUCKET"] == "clipy-prod" and values["CF_BACKUP_BUCKET"] == "clipy-backups"
    assert values["CF_SITE_URL"] == values["CF_ALLOWED_ORIGINS"] == "https://clipy.fr"


def test_caddyfile_headers_redirect_and_webhook():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    for header in ("Strict-Transport-Security", "X-Content-Type-Options", "Referrer-Policy", "Permissions-Policy"):
        assert header in text
    assert "www.{$CLIPY_DOMAIN}" in text and "redir https://{$CLIPY_DOMAIN}{uri} permanent" in text
    assert "reverse_proxy web:3000" in text and "handle /backend/billing/webhook" in text
    assert "handle /backend/admin*" in text and "handle /backend/tasks*" in text   # routes de la ligne de commande
    assert "trusted_proxies" not in text        # jamais d'X-Forwarded-For client accepté
    assert "Cross-Origin" not in text           # COOP/COEP de l'éditeur : posés par Next, inchangés


def test_secrets_never_tracked():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env.prod" in ignored and ".env.gpu-prod" in ignored
    docker_ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env.*" in docker_ignored and "web/node_modules" in docker_ignored
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_deploy_files.py` — attendu : test sauté (fichier absent) puis,
une fois `compose.prod.yaml` créé vide, échecs.

- [ ] **Étape 3 : images**

`docker/api.prod.Dockerfile` :

```dockerfile
# Image de production de l'API, du worker io et des sauvegardes (construite par GitHub Actions, publiée sur GHCR).
FROM python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg fonts-montserrat fonts-dejavu-core fonts-urw-base35 fontconfig curl unzip ca-certificates gnupg \
      libgl1 libglib2.0-0 \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
# yt-dlp a besoin d'un runtime JS pour YouTube
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
WORKDIR /app
COPY pyproject.toml alembic.ini ./
COPY clipfactory ./clipfactory
RUN pip install -e .
COPY config ./config
COPY prompts ./prompts
RUN useradd --create-home --uid 10001 clipy && mkdir -p /tmp/clipfactory && chown clipy /tmp/clipfactory
USER clipy
ENV CF_ENV_FILE=""
CMD ["uvicorn", "clipfactory.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
```

`docker/web.prod.Dockerfile` :

```dockerfile
# Image de production du site (Next.js standalone). Le relais /backend → API est figé à la construction.
FROM node:22-slim AS deps
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM node:22-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 API_URL=http://api:8000
COPY --from=deps /app/node_modules ./node_modules
COPY web/ ./
RUN npm run build && mkdir -p public

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0 API_URL=http://api:8000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
```

`web/next.config.ts` : ajouter `output: "standalone",` en tête de `nextConfig` (sans effet sur `next dev`).

`.dockerignore` : ajouter

```
web/node_modules
web/.next
web/e2e
web/tsconfig.tsbuildinfo
tests/
```

`.gitignore`, dans la section `# Secrets`, sous la ligne `.env` (seule présente aujourd'hui) : ajouter

```
.env.staging
# Secrets de production (sur le VPS seulement) et du worker GPU branché sur la prod (PC, provisoire jusqu'à D2)
.env.prod
.env.gpu-prod
```

- [ ] **Étape 4 : Compose de production** — `compose.prod.yaml` :

```yaml
# Production sur le VPS (/srv/clipy), mise à jour par scripts/deploy.sh. Images construites par GitHub Actions.
# CLIPY_TAG (SHA du commit) est écrit par deploy.sh dans /srv/clipy/.env ; les secrets sont dans /srv/clipy/.env.prod
# (modèle : .env.prod.example). Pas de serveur S3 (R2), pas de worker GPU (D2), aucun port hors 80/443.
name: clipy

x-logging: &logging
  driver: json-file
  options: {max-size: "20m", max-file: "5"}

x-api: &api
  image: ${CLIPY_REGISTRY:-ghcr.io/eliesi}/clipy-api:${CLIPY_TAG:?CLIPY_TAG manquant (écrit par deploy.sh dans .env)}
  env_file: [.env.prod]
  environment:
    CF_ENV: prod
    CF_ENV_FILE: ""
  depends_on:
    db: {condition: service_healthy}
  restart: unless-stopped
  logging: *logging

services:
  caddy:
    image: caddy:2.10.2
    ports: ["80:80", "443:443", "443:443/udp"]
    env_file: [.env.prod]          # CLIPY_DOMAIN, ACME_EMAIL
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy-data:/data
      - caddy-config:/config
    restart: unless-stopped
    logging: *logging

  db:
    image: postgres:16
    env_file: [.env.prod]          # POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB
    volumes: ["pgdata:/var/lib/postgresql/data"]
    shm_size: 256mb
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U clip -d clip"]
      interval: 5s
      retries: 20
    restart: unless-stopped
    logging: *logging

  migrate:
    <<: *api
    profiles: ["tools"]
    command: alembic upgrade head
    restart: "no"

  api:
    <<: *api
    command: sh -c "python -m clipfactory.config sync && exec uvicorn clipfactory.api.app:app --host 0.0.0.0 --port 8000 --workers 2"
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://localhost:8000/health"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 30s

  worker-io:
    <<: *api
    command: python -m clipfactory.workers.run io
    volumes: ["worker-cache:/tmp/clipfactory"]

  backup:
    <<: *api
    command: python -m clipfactory.backup loop

  web:
    image: ${CLIPY_REGISTRY:-ghcr.io/eliesi}/clipy-web:${CLIPY_TAG:?CLIPY_TAG manquant (écrit par deploy.sh dans .env)}
    environment:
      CF_ENV: prod
      API_URL: http://api:8000
    depends_on: [api]
    restart: unless-stopped
    logging: *logging

volumes:
  pgdata: {}
  caddy-data: {}
  caddy-config: {}
  worker-cache: {}
```

Si l'étiquette `caddy:2.10.2` n'est plus téléchargeable, prendre la plus récente `2.x.y` (jamais `latest`), ici et
dans `scripts/check-deploy.sh` et `.github/workflows/ci.yml`.

- [ ] **Étape 5 : Caddy** — `deploy/Caddyfile` :

```
# Proxy HTTPS de la production (certificats Let's Encrypt automatiques, renouvelés par Caddy).
# Variables (env_file .env.prod) : CLIPY_DOMAIN (clipy.fr), ACME_EMAIL (avis d'expiration Let's Encrypt).
{
	email {$ACME_EMAIL}
}

(securite) {
	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options "nosniff"
		Referrer-Policy "strict-origin-when-cross-origin"
		Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
		-Server
	}
}

www.{$CLIPY_DOMAIN} {
	import securite
	redir https://{$CLIPY_DOMAIN}{uri} permanent
}

{$CLIPY_DOMAIN} {
	import securite
	encode zstd gzip
	log {
		output file /data/logs/access.log {
			roll_size 50MiB
			roll_keep 10
			roll_keep_for 720h
		}
	}
	# webhook Stripe : directement vers l'API (corps intact pour la signature, sans le tampon du relais de Next)
	handle /backend/billing/webhook {
		rewrite * /billing/webhook
		reverse_proxy api:8000
	}
	# routes de la ligne de commande (jeton d'administration) : seulement depuis le VPS (docker compose exec api clip …)
	handle /backend/admin* {
		respond 404
	}
	handle /backend/tasks* {
		respond 404
	}
	# tout le reste, /backend/* compris, passe par le site (relais /backend de Next, comme en local)
	handle {
		reverse_proxy web:3000
	}
}
```

- [ ] **Étape 6 : modèle des secrets** — `.env.prod.example` :

```
# Modèle de /srv/clipy/.env.prod (sur le VPS seulement, droits 600, jamais commité). Remplir chaque valeur vide :
# voir docs/deploiement.md (« Secrets de production »). Générer les jetons : openssl rand -hex 32
CF_ENV=prod

# Domaine et certificats (lus par Caddy)
CLIPY_DOMAIN=clipy.fr
ACME_EMAIL=

# Base de données (lue par le service db et par l'application) ; même mot de passe dans les deux lignes
POSTGRES_USER=clip
POSTGRES_DB=clip
POSTGRES_PASSWORD=
CF_DATABASE_URL=postgresql+psycopg://clip:MOT_DE_PASSE@db:5432/clip

# Site et comptes
CF_SITE_URL=https://clipy.fr
CF_ALLOWED_ORIGINS=https://clipy.fr
CF_ADMIN_TOKEN=
CF_ADMIN_EMAIL=

# Stockage R2 (bucket clipy-prod, clé limitée à ce bucket) ; adresse de compte (…eu.r2… si juridiction UE)
CF_S3_ENDPOINT=https://ID_DU_COMPTE.eu.r2.cloudflarestorage.com
CF_S3_PUBLIC_ENDPOINT=https://ID_DU_COMPTE.eu.r2.cloudflarestorage.com
CF_S3_REGION=auto
CF_S3_BUCKET=clipy-prod
CF_S3_ACCESS_KEY_ID=
CF_S3_SECRET_ACCESS_KEY=

# Sauvegardes (bucket clipy-backups, clé dédiée limitée à ce bucket)
CF_BACKUP_BUCKET=clipy-backups
CF_BACKUP_ACCESS_KEY_ID=
CF_BACKUP_SECRET_ACCESS_KEY=

# Stripe (clés de test d'abord, puis réelles : aucun changement de code)
CF_STRIPE_SECRET_KEY=
CF_STRIPE_WEBHOOK_SECRET=

# E-mails (Brevo, domaine clipy.fr authentifié)
CF_BREVO_API_KEY=

# Cerveau : API Anthropic (l'abonnement Claude est réservé à l'usage personnel)
CF_BRAIN_BACKEND=anthropic_api
CF_BRAIN_MODEL=claude-opus-5-5
ANTHROPIC_API_KEY=
```

- [ ] **Étape 7 : vérification locale** — `scripts/check-deploy.sh` (exécutable) :

```bash
#!/usr/bin/env bash
# Vérifie les fichiers de déploiement sans rien déployer : compose.prod.yaml (docker compose config) et
# deploy/Caddyfile (caddy validate). --images : construit aussi les deux images de production.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp compose.prod.yaml "$tmp/compose.prod.yaml"
cp .env.prod.example "$tmp/.env.prod"
cp deploy/Caddyfile "$tmp/Caddyfile"
CLIPY_TAG=verification docker compose --project-directory "$tmp" -f "$tmp/compose.prod.yaml" config --quiet
echo "compose.prod.yaml : valide"
docker run --rm -e CLIPY_DOMAIN=clipy.fr -e ACME_EMAIL=verification@clipy.fr \
  -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.10.2 \
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
echo "Caddyfile : valide"
if [ "${1:-}" = "--images" ]; then
  docker build -f docker/api.prod.Dockerfile -t clipy-api:verification .
  docker build -f docker/web.prod.Dockerfile -t clipy-web:verification .
  echo "images : construites"
fi
```

- [ ] **Étape 8 : lancer les vérifications**

```bash
docker compose run --rm test pytest -q tests/test_deploy_files.py
./scripts/check-deploy.sh --images
# le site de production démarre et le noindex suit CF_ENV :
docker run -d --rm --name clipy-web-essai -e CF_ENV=local -p 127.0.0.1:3999:3000 clipy-web:verification
sleep 5; curl -s http://127.0.0.1:3999/robots.txt; docker stop clipy-web-essai
```

Attendu : tests verts, « valide » deux fois, images construites, `robots.txt` → `Disallow: /`. (La page d'accueil
répond 200 même sans API : valeurs par défaut de la vitrine.) Si `next build` échoue sur une page qui lit l'API à la
construction, ajouter `export const dynamic = "force-dynamic";` à cette page et le signaler.

- [ ] **Étape 9 : commit**

```bash
git add docker/api.prod.Dockerfile docker/web.prod.Dockerfile compose.prod.yaml deploy/Caddyfile .env.prod.example \
  scripts/check-deploy.sh tests/test_deploy_files.py web/next.config.ts .dockerignore .gitignore
git commit -m "build(prod): images, compose de production et Caddy"
```

---

### Tâche 15 : intégration continue (GitHub Actions) et sélection des tests

**Dépend de :** T14 (`check-deploy.sh`), T16 (tests des scripts). **File Python : une tâche à la fois ; parallèle seulement avec la file du site.** (dernière tâche de la file)

**Fichiers :**
- Créer : `.github/workflows/ci.yml`, `.github/workflows/images.yml`
- Modifier : `scripts/test.sh`, `tests/test_script_tests.py`

**Interfaces :**
- Produit : CI sur chaque PR (et poussée sur `develop`) : tests Python sans GPU, tests et types du site,
  vérification des fichiers de déploiement, construction des deux images (sans publication). Sur `main` (et à la
  demande) : construction et publication de `ghcr.io/eliesi/clipy-api` et `clipy-web` étiquetées par le SHA complet
  et `latest`, avec le label `org.opencontainers.image.revision`.
- Produit (`scripts/test.sh`) : un fichier de déploiement modifié (`compose.prod.yaml`, `deploy/`, `.github/`,
  `docker/*.prod.Dockerfile`, `.env.prod.example`, `scripts/check-deploy.sh`) ajoute l'étape
  `./scripts/check-deploy.sh` ; `API_RE` couvre les nouveaux modules des comptes.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_script_tests.py`, ajouter :

```python
@pytest.mark.parametrize("f", ["compose.prod.yaml", "deploy/Caddyfile", ".github/workflows/ci.yml",
                               "docker/web.prod.Dockerfile", ".env.prod.example", "scripts/check-deploy.sh"])
def test_deploy_change_checks_deploy_files(f):
    out = plan(f)
    assert "./scripts/check-deploy.sh" in out


def test_account_modules_run_api_tests():
    for f in ("clipfactory/ratelimit.py", "clipfactory/mailer.py", "clipfactory/account_deletion.py",
              "clipfactory/legal.py"):
        assert "pytest -q tests/api" in plan(f)


def test_tout_checks_deploy_files():
    assert "./scripts/check-deploy.sh" in plan("README.md", "--tout")
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_script_tests.py` — attendu : 3 échecs.

- [ ] **Étape 3 : sélection** — dans `scripts/test.sh` :

1. Remplacer la ligne `API_RE=…` par :

```bash
API_RE='^(clipfactory/api/|clipfactory/(accounts|usernames|credits|billing|urls|ratelimit|mailer|site_links|legal|notifications|alerts|account_deletion)\.py$|clipfactory/db/|clipfactory/migrations/)'
DEPLOY_RE='^(compose\.prod\.yaml$|deploy/|\.github/|docker/[a-z]+\.prod\.Dockerfile$|\.env\.prod\.example$|scripts/check-deploy\.sh$)'
DEPLOY=0; WHY_DEPLOY=""
```

2. Dans la seconde boucle `while`, avant le `case`, ajouter :

```bash
  if [[ "$f" =~ $DEPLOY_RE ]]; then DEPLOY=1; WHY_DEPLOY="fichier de déploiement modifié ($f)"; fi
```

3. Dans le bloc `if [ "$TOUT" = 1 ]`, ajouter `DEPLOY=1; WHY_DEPLOY="--tout"`.
4. Après l'étape « Site : types », ajouter :

```bash
if [ "$DEPLOY" = 1 ]; then
  STEPS+=("Déploiement : compose.prod.yaml et Caddyfile|$WHY_DEPLOY|./scripts/check-deploy.sh")
fi
```

(Si `scripts/test.sh` de D3 a déjà modifié `API_RE`, garder ses ajouts dans la nouvelle expression.)

- [ ] **Étape 4 : CI** — `.github/workflows/ci.yml` :

```yaml
name: CI
on:
  pull_request:
  push:
    branches: [develop]
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  python:
    name: Tests Python (sans GPU)
    runs-on: ubuntu-24.04
    timeout-minutes: 60
    steps:
      - uses: actions/checkout@v4
      - run: docker compose build test
      - run: docker compose run --rm test pytest -q
      - if: failure()
        run: docker compose logs --no-color db minio minio-init | tail -n 200

  web:
    name: Site (tests et types)
    runs-on: ubuntu-24.04
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v4
      - run: docker compose build web
      - run: docker compose run --rm --no-deps web npm test
      - run: docker compose run --rm --no-deps web npx tsc --noEmit

  deploy:
    name: Fichiers de déploiement et images
    runs-on: ubuntu-24.04
    timeout-minutes: 40
    steps:
      - uses: actions/checkout@v4
      - run: ./scripts/check-deploy.sh --images
```

`.github/workflows/images.yml` :

```yaml
name: Images
on:
  push:
    branches: [main]
  workflow_dispatch:
permissions:
  contents: read
  packages: write

jobs:
  build:
    name: clipy-${{ matrix.image }}
    runs-on: ubuntu-24.04
    timeout-minutes: 40
    strategy:
      matrix:
        image: [api, web]
    steps:
      - uses: actions/checkout@v4
      - uses: docker/setup-buildx-action@v3
      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: owner
        run: echo "name=${GITHUB_REPOSITORY_OWNER,,}" >> "$GITHUB_OUTPUT"
      - uses: docker/build-push-action@v6
        with:
          context: .
          file: docker/${{ matrix.image }}.prod.Dockerfile
          push: true
          tags: |
            ghcr.io/${{ steps.owner.outputs.name }}/clipy-${{ matrix.image }}:${{ github.sha }}
            ghcr.io/${{ steps.owner.outputs.name }}/clipy-${{ matrix.image }}:latest
          labels: |
            org.opencontainers.image.revision=${{ github.sha }}
            org.opencontainers.image.source=${{ github.server_url }}/${{ github.repository }}
          cache-from: type=gha,scope=${{ matrix.image }}
          cache-to: type=gha,mode=max,scope=${{ matrix.image }}
```

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_script_tests.py` et `./scripts/test.sh --dry-run` — attendu :
tests verts ; le plan liste l'étape « Déploiement » pour cette branche. Vérifier la syntaxe des workflows :
`docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:1.7.7 -color` (aucune erreur ; si l'étiquette manque,
prendre la plus récente `1.x.y`). Les workflows tourneront réellement après le premier `git push` accordé par
l'utilisateur (tâche 22).

- [ ] **Étape 6 : commit**

```bash
git add .github/workflows/ci.yml .github/workflows/images.yml scripts/test.sh tests/test_script_tests.py
git commit -m "ci: tests sur les PR et images publiées sur GHCR"
```

---

### Tâche 16 : scripts du VPS — `deploy.sh`, `deploy-remote.sh`, `vps-setup.sh`, pont provisoire du worker GPU

**Dépend de :** T9b (`scripts/restore.sh`), T14. **File Python : une tâche à la fois ; parallèle seulement avec la file du site.**

**Fichiers :**
- Créer : `scripts/deploy.sh`, `scripts/deploy-remote.sh`, `scripts/vps-setup.sh`, `deploy/compose.tunnel.yaml`,
  `tests/test_deploy_scripts.py`

**Interfaces :**
- Produit : `./scripts/deploy.sh <sha|sha court|latest>` (depuis le PC ; `CLIPY_SSH` défaut `clipy@clipy.fr`,
  `CLIPY_DIR` défaut `/srv/clipy`, `CLIPY_DOMAIN` défaut `clipy.fr`, `DEPLOY_DRY_RUN=1` pour un essai) : copie
  `compose.prod.yaml`, `deploy/Caddyfile`, `scripts/restore.sh`, puis exécute `deploy-remote.sh` sur le VPS.
- Produit (`deploy-remote.sh`, sur le VPS) : récupère les images, résout `latest` en SHA (label de l'image),
  sauvegarde `predeploy`, `alembic upgrade head` (service `migrate`), redémarre `api`, `web`, `worker-io`,
  `backup`, recharge Caddy, vérifie `/health` (interne puis `https://<domaine>/backend/health`) ; succès : écrit
  `DEPLOYED` (SHA déployé, puis précédent) et `.env` (`CLIPY_TAG`, `COMPOSE_FILE`) ; échec : code 1 et commande de
  retour `./scripts/deploy.sh <précédent>`. Réglages de test : `CLIPY_HEALTH_TRIES`, `CLIPY_HEALTH_DELAY`.
- Produit (`vps-setup.sh`, en root, idempotent) : utilisateur `clipy` (clé SSH, sudo sans mot de passe, groupe
  docker), SSH par clé seulement (root et mot de passe refusés), ufw (22, 80, 443), fail2ban (5 échecs en 10 min →
  bannissement 1 h), mises à jour de sécurité automatiques, Docker (dépôt officiel), rotation des journaux Docker,
  `/srv/clipy`.
- Produit (`deploy/compose.tunnel.yaml`) : surcouche facultative qui publie PostgreSQL sur `127.0.0.1:5432` du VPS
  seulement, pour le worker GPU du PC par tunnel SSH, en attendant D2.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_deploy_scripts.py` :

```python
"""Scripts du VPS : syntaxe, refus des mauvais arguments, et logique de deploy-remote.sh avec de faux docker/curl."""
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
pytestmark = pytest.mark.skipif(not (SCRIPTS / "deploy.sh").exists(), reason="scripts/ absent de l'image")
SHA = "a" * 40
PREV = "b" * 40


@pytest.mark.parametrize("name", ["deploy.sh", "deploy-remote.sh", "vps-setup.sh", "restore.sh"])
def test_syntax(name):
    assert subprocess.run(["bash", "-n", str(SCRIPTS / name)]).returncode == 0


@pytest.mark.parametrize("arg", ["", "v1.2", "zzzzzzz", "--force"])
def test_deploy_refuses_bad_tags(arg):
    r = subprocess.run(["bash", str(SCRIPTS / "deploy.sh"), *([arg] if arg else [])], capture_output=True, text=True,
                       env={**os.environ, "DEPLOY_DRY_RUN": "1"})
    assert r.returncode == 2


def test_deploy_dry_run_latest():
    r = subprocess.run(["bash", str(SCRIPTS / "deploy.sh"), "latest"], capture_output=True, text=True,
                       env={**os.environ, "DEPLOY_DRY_RUN": "1", "CLIPY_SSH": "clipy@vps"})
    assert r.returncode == 0, r.stderr
    assert "scp -q compose.prod.yaml clipy@vps:/srv/clipy/compose.prod.yaml" in r.stdout
    assert "deploy/Caddyfile clipy@vps:/srv/clipy/Caddyfile" in r.stdout and "TAG=latest" in r.stdout


def fake_bin(tmp_path: Path, health_ok: bool) -> Path:
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(f"""#!/usr/bin/env bash
echo "docker $*" >> "{tmp_path}/calls"
case "$*" in
  *"image inspect"*) echo "{SHA}" ;;
  *"exec -T api curl"*) exit {0 if health_ok else 1} ;;
esac
exit 0
""")
    (bin_ / "curl").write_text(f"""#!/usr/bin/env bash
echo "curl $*" >> "{tmp_path}/calls"
exit {0 if health_ok else 1}
""")
    (bin_ / "sleep").write_text("#!/usr/bin/env bash\nexit 0\n")
    for f in bin_.iterdir():
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return bin_


def remote(tmp_path: Path, tag: str, health_ok: bool) -> subprocess.CompletedProcess:
    srv = tmp_path / "srv"
    srv.mkdir(exist_ok=True)
    (srv / "DEPLOYED").write_text(f"{PREV}\n")
    env = {**os.environ, "PATH": f"{fake_bin(tmp_path, health_ok)}:{os.environ['PATH']}", "TAG": tag,
           "DIR": str(srv), "DOMAIN": "clipy.fr", "CLIPY_HEALTH_TRIES": "2", "CLIPY_HEALTH_DELAY": "0"}
    return subprocess.run(["bash", str(SCRIPTS / "deploy-remote.sh")], capture_output=True, text=True, env=env)


def test_deploy_success_records_tag_and_previous(tmp_path):
    r = remote(tmp_path, "latest", health_ok=True)
    assert r.returncode == 0, r.stderr
    srv = tmp_path / "srv"
    assert (srv / "DEPLOYED").read_text().split() == [SHA, PREV]          # latest résolu en SHA
    assert f"CLIPY_TAG={SHA}" in (srv / ".env").read_text()
    calls = (tmp_path / "calls").read_text()
    order = [calls.index(s) for s in ("pull", "backup python -m clipfactory.backup run --label predeploy",
                                      "run --rm -T migrate", "up -d --remove-orphans api web worker-io backup caddy",
                                      "caddy reload", "https://clipy.fr/backend/health")]
    assert order == sorted(order)                                       # sauvegarde, migrations, puis redémarrage


def test_deploy_failure_keeps_previous_and_prints_rollback(tmp_path):
    r = remote(tmp_path, SHA, health_ok=False)
    assert r.returncode == 1
    assert (tmp_path / "srv" / "DEPLOYED").read_text().split() == [PREV]
    assert f"./scripts/deploy.sh {PREV}" in r.stderr


def test_vps_setup_settings():
    text = (SCRIPTS / "vps-setup.sh").read_text(encoding="utf-8")
    for expected in ("PasswordAuthentication no", "PermitRootLogin no", "maxretry = 5", "findtime = 10m",
                     "ufw allow 22/tcp", "ufw allow 80/tcp", "ufw allow 443/tcp", "unattended-upgrades",
                     '"max-size": "20m"', "sshd -t", "/srv/clipy"):
        assert expected in text, expected


def test_tunnel_override_binds_loopback_only():
    text = (ROOT / "deploy" / "compose.tunnel.yaml").read_text(encoding="utf-8")
    assert '"127.0.0.1:5432:5432"' in text
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_deploy_scripts.py` — attendu : tests sautés (scripts absents),
puis échecs une fois `deploy.sh` créé vide.

- [ ] **Étape 3 : `scripts/deploy.sh`** (exécutable) :

```bash
#!/usr/bin/env bash
# Met la production à jour depuis le PC, par SSH (images construites par GitHub Actions à chaque fusion sur main) :
#   ./scripts/deploy.sh <sha>       commit précis (SHA court accepté, résolu par git) — sert aussi au retour arrière
#   ./scripts/deploy.sh latest      dernière image de main
# Réglages : CLIPY_SSH (défaut clipy@clipy.fr), CLIPY_DIR (/srv/clipy), CLIPY_DOMAIN (clipy.fr).
# DEPLOY_DRY_RUN=1 : affiche ce qui serait fait, sans rien envoyer.
set -euo pipefail
cd "$(dirname "$0")/.."
usage() { sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; }
[ $# -eq 1 ] || { usage >&2; exit 2; }
case "$1" in
  -h|--help) usage; exit 0 ;;
  latest) TAG=latest ;;
  *) if [[ "$1" =~ ^[0-9a-f]{7,40}$ ]] && TAG=$(git rev-parse --verify --quiet "$1^{commit}"); then :
     else echo "étiquette invalide ou commit inconnu : $1" >&2; usage >&2; exit 2; fi ;;
esac
SSH="${CLIPY_SSH:-clipy@clipy.fr}"
DIR="${CLIPY_DIR:-/srv/clipy}"
DOMAIN="${CLIPY_DOMAIN:-clipy.fr}"
run() { if [ "${DEPLOY_DRY_RUN:-0}" = 1 ]; then echo "[essai] $*"; else "$@"; fi; }

echo "Déploiement de $TAG sur $SSH:$DIR"
run scp -q compose.prod.yaml "$SSH:$DIR/compose.prod.yaml"
run scp -q deploy/Caddyfile "$SSH:$DIR/Caddyfile"
run scp -q scripts/restore.sh "$SSH:$DIR/restore.sh"
if [ "${DEPLOY_DRY_RUN:-0}" = 1 ]; then
  echo "[essai] ssh $SSH TAG=$TAG DIR=$DIR DOMAIN=$DOMAIN bash -s < scripts/deploy-remote.sh"
  exit 0
fi
ssh "$SSH" "chmod +x '$DIR/restore.sh' && TAG='$TAG' DIR='$DIR' DOMAIN='$DOMAIN' bash -s" < scripts/deploy-remote.sh
```

- [ ] **Étape 4 : `scripts/deploy-remote.sh`** (exécutable) :

```bash
#!/usr/bin/env bash
# Partie de deploy.sh exécutée sur le VPS : images, sauvegarde, migrations, redémarrage, vérification.
# Variables : TAG (SHA complet ou latest), DIR (/srv/clipy), DOMAIN (clipy.fr). Ne pas lancer à la main.
set -euo pipefail
: "${TAG:?}" "${DIR:?}" "${DOMAIN:?}"
TRIES="${CLIPY_HEALTH_TRIES:-30}"
DELAY="${CLIPY_HEALTH_DELAY:-2}"
REGISTRY="${CLIPY_REGISTRY:-ghcr.io/eliesi}"
cd "$DIR"
PREV=$(head -n 1 DEPLOYED 2>/dev/null || true)
FILES=(-f compose.prod.yaml)
COMPOSE_FILE_VALUE="compose.prod.yaml"
if [ -f compose.tunnel.yaml ]; then FILES+=(-f compose.tunnel.yaml); COMPOSE_FILE_VALUE+=":compose.tunnel.yaml"; fi
dc() { CLIPY_TAG="$TAG" docker compose "${FILES[@]}" "$@"; }

echo "→ images $TAG"
dc pull --quiet api web
if [ "$TAG" = latest ]; then
  TAG=$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' \
        "$REGISTRY/clipy-api:latest")
  [[ "$TAG" =~ ^[0-9a-f]{40}$ ]] || { echo "révision de l'image latest illisible : $TAG" >&2; exit 1; }
  echo "  latest = $TAG"
  dc pull --quiet api web
fi
echo "→ base et proxy"
dc up -d db caddy
echo "→ sauvegarde avant migration"
dc run --rm -T backup python -m clipfactory.backup run --label predeploy
echo "→ migrations"
dc run --rm -T migrate
echo "→ redémarrage"
dc up -d --remove-orphans api web worker-io backup caddy
dc exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
echo "→ vérification de /health"
ok=0
for _ in $(seq "$TRIES"); do
  if dc exec -T api curl -fsS http://localhost:8000/health >/dev/null \
     && curl -fsS "https://$DOMAIN/backend/health" >/dev/null; then ok=1; break; fi
  sleep "$DELAY"
done
if [ "$ok" != 1 ]; then
  echo "ÉCHEC : /health ne répond pas après la mise à jour vers $TAG." >&2
  echo "Journaux : docker compose logs --since 10m api web" >&2
  if [ -n "$PREV" ]; then echo "Retour à la version précédente : ./scripts/deploy.sh $PREV" >&2; fi
  exit 1
fi
printf '%s\n%s\n' "$TAG" "$PREV" > DEPLOYED
printf 'CLIPY_TAG=%s\nCOMPOSE_FILE=%s\n' "$TAG" "$COMPOSE_FILE_VALUE" > .env
echo "Production à jour : $TAG (précédente : ${PREV:-aucune})."
```

Note : un retour arrière ne défait pas les migrations ; chaque migration doit rester compatible avec la version
précédente du code (ajouts de colonnes ou tables, pas de suppression dans la même version) — rappelé dans
`docs/deploiement.md`.

- [ ] **Étape 5 : `scripts/vps-setup.sh`** (exécutable) :

```bash
#!/usr/bin/env bash
# Préparation du VPS (Ubuntu/Debian), idempotente, à lancer en root depuis le PC :
#   ssh root@IP "CLIPY_USER=clipy SSH_PUBKEY='$(cat ~/.ssh/clipy_vps.pub)' bash -s" < scripts/vps-setup.sh
# Utilisateur dédié (clé SSH, sudo, docker), SSH par clé seulement, pare-feu 22/80/443, fail2ban (5 échecs en
# 10 min), mises à jour de sécurité automatiques, Docker et rotation de ses journaux, dossier /srv/clipy.
set -euo pipefail
USER_NAME="${CLIPY_USER:-clipy}"
PUBKEY="${SSH_PUBKEY:-}"
[ "$(id -u)" -eq 0 ] || { echo "à lancer en root" >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive

echo "→ paquets"
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl gnupg ufw fail2ban unattended-upgrades

echo "→ utilisateur $USER_NAME"
id "$USER_NAME" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$USER_NAME"
install -d -m 700 -o "$USER_NAME" -g "$USER_NAME" "/home/$USER_NAME/.ssh"
KEYS="/home/$USER_NAME/.ssh/authorized_keys"
touch "$KEYS"
if [ -n "$PUBKEY" ] && ! grep -qxF "$PUBKEY" "$KEYS"; then echo "$PUBKEY" >> "$KEYS"; fi
chown "$USER_NAME:$USER_NAME" "$KEYS"
chmod 600 "$KEYS"
[ -s "$KEYS" ] || { echo "aucune clé SSH pour $USER_NAME (SSH_PUBKEY) : arrêt avant de couper l'accès par mot de passe" >&2; exit 1; }
echo "$USER_NAME ALL=(ALL) NOPASSWD:ALL" > "/etc/sudoers.d/90-$USER_NAME"
chmod 440 "/etc/sudoers.d/90-$USER_NAME"

echo "→ SSH : clé seulement, root refusé"
cat > /etc/ssh/sshd_config.d/10-clipy.conf <<EOF
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
AllowUsers $USER_NAME
EOF
sshd -t
systemctl reload ssh 2>/dev/null || systemctl reload sshd

echo "→ pare-feu"
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

echo "→ fail2ban (SSH : 5 échecs en 10 min → 1 h de bannissement)"
cat > /etc/fail2ban/jail.d/sshd.local <<'EOF'
[sshd]
enabled = true
backend = systemd
maxretry = 5
findtime = 10m
bantime = 1h
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban

echo "→ mises à jour de sécurité automatiques"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
systemctl enable --now unattended-upgrades

echo "→ Docker"
if ! command -v docker >/dev/null; then
  . /etc/os-release
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
mkdir -p /etc/docker
cat > /etc/docker/daemon.json <<'EOF'
{"log-driver": "json-file", "log-opts": {"max-size": "20m", "max-file": "5"}}
EOF
systemctl restart docker
usermod -aG docker "$USER_NAME"

echo "→ dossier de l'application"
install -d -m 750 -o "$USER_NAME" -g "$USER_NAME" /srv/clipy

echo "Prêt. Tester dans un AUTRE terminal avant de fermer celui-ci : ssh $USER_NAME@<IP> 'docker version'"
```

- [ ] **Étape 6 : pont provisoire** — `deploy/compose.tunnel.yaml` :

```yaml
# PROVISOIRE, jusqu'à D2 (calcul GPU distant) : publie PostgreSQL sur la boucle locale du VPS seulement, pour que le
# worker GPU du PC s'y connecte par un tunnel SSH (docs/deploiement.md, « Worker GPU provisoire »). Rien n'est
# exposé sur Internet. Activer : copier ce fichier dans /srv/clipy puis relancer deploy.sh ; retirer : le supprimer.
services:
  db:
    ports: ["127.0.0.1:5432:5432"]
```

- [ ] **Étape 7 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_deploy_scripts.py` — attendu : tout passe (`restore.sh` existe
déjà : T9b précède cette tâche dans la file Python ; ne pas le recréer ici).

- [ ] **Étape 8 : commit**

```bash
git add scripts/deploy.sh scripts/deploy-remote.sh scripts/vps-setup.sh deploy/compose.tunnel.yaml \
  tests/test_deploy_scripts.py
git commit -m "feat(deploiement): deploy.sh, préparation du VPS et retour arrière"
```

---
### Tâche 17 : tests de bout en bout, matrice responsive et Lighthouse

**Dépend de :** les deux files terminées (T1–T16, point de synchronisation du site). **Parallèle avec :** rien.

**Fichiers :**
- Créer : `web/e2e/test_launch.py`
- Modifier : `web/e2e/helpers.py`, `web/e2e/test_accounts.py`, `web/e2e/pages.py`, `web/e2e/lighthouse/run.mjs`

**Interfaces :**
- Produit (`helpers.py`) : `create_account(verified=True)` (inscription avec `accept_terms`, puis
  `POST /admin/users/{email}/verify`), `mails_to(email) -> list[dict]` (`GET /admin/mails`), `link_from_mail(email,
  template) -> str` (chemin + requête du dernier lien, à ouvrir sur `BASE`).

- [ ] **Étape 1 : aides** — dans `web/e2e/helpers.py` :

```python
def create_account(verified: bool = True) -> tuple[str, str]:
    """Crée un compte jetable par l'API (`POST /auth/signup`, CGU acceptées) ; adresse confirmée par la route
    d'administration sauf `verified=False`. Donne (e-mail, pseudo)."""
    email, username = new_identity()
    _post("/auth/signup", {"email": email, "password": PASSWORD, "username": username, "accept_terms": True}).close()
    if verified:
        api("POST", f"/admin/users/{urllib.parse.quote(email)}/verify")
    return email, username


def mails_to(email: str) -> list[dict]:
    """E-mails mis en file pour cette adresse (le plus récent d'abord) ; hors prod seulement."""
    return api("GET", f"/admin/mails?to={urllib.parse.quote(email)}")


def link_from_mail(email: str, template: str) -> str:
    """Chemin et requête du lien du dernier e-mail `template` (le site local ne connaît pas CF_SITE_URL)."""
    for mail in mails_to(email):
        if mail["template"] == template:
            u = urllib.parse.urlsplit(mail["context"]["link"])
            return f"{u.path}?{u.query}"
    raise AssertionError(f"aucun e-mail {template} pour {email}")
```

(remplace la fonction `create_account` existante). Dans `web/e2e/test_accounts.py`, `_fill_signup` coche la case
après le mot de passe : `page.get_by_role("checkbox").check()` ; `test_signup_gives_empty_dashboard_then_username_taken`
vérifie en plus, après l'arrivée sur `/fr/app`, `expect(page.get_by_text("Confirme ton adresse e-mail pour payer")).to_be_visible()`.

- [ ] **Étape 2 : parcours** — `web/e2e/test_launch.py` :

```python
"""Parcours de la mise en ligne : inscription avec CGU → bandeau → lien de confirmation → bandeau disparu ; mot de
passe oublié (EN) → nouveau mot de passe → ancienne session fermée ; pages légales et liens de pied de page (FR/EN) ;
suppression du compte depuis les paramètres ; noindex hors prod."""
import re
import urllib.error
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import (BASE, PASSWORD, create_account, delete_account, disposable_account, fill_login, link_from_mail,
                     log_in, new_identity, session_cookie)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def test_signup_confirm_email_removes_banner(browser):
    email, username = new_identity()
    try:
        page = browser.new_page()
        page.goto(f"{BASE}/fr/inscription", wait_until="load")
        expect(page.get_by_role("button", name="Créer mon compte")).to_be_enabled()
        page.get_by_label("E-mail").fill(email)
        page.get_by_label("Pseudo").fill(username)
        page.get_by_label("Mot de passe", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Créer mon compte").click()
        expect(page.get_by_text("Accepte les CGU/CGV pour créer ton compte").first).to_be_visible()
        page.get_by_role("checkbox").check()
        page.get_by_role("button", name="Créer mon compte").click()
        page.wait_for_url(f"{BASE}/fr/app", timeout=20000)
        banner = page.get_by_text("Confirme ton adresse e-mail pour payer")
        expect(banner).to_be_visible()
        page.goto(f"{BASE}{link_from_mail(email, 'verify_email')}", wait_until="load")
        expect(page.locator("[data-state='done']")).to_be_visible(timeout=10000)
        page.get_by_role("link", name="Aller au tableau de bord").click()
        page.wait_for_url(f"{BASE}/fr/app")
        expect(banner).to_have_count(0)
        page.close()
    finally:
        delete_account(email)


def test_forgot_password_then_new_password_closes_sessions(browser):
    with disposable_account() as (email, _):
        old = browser.new_context()
        old.add_cookies([session_cookie(email)])
        page = browser.new_page()
        page.goto(f"{BASE}/en/login", wait_until="load")
        page.get_by_role("link", name="Forgot your password?").click()
        page.wait_for_url(re.compile(r"/en/forgot-password"))
        expect(page.get_by_role("button", name="Send the link")).to_be_enabled()
        page.get_by_label("Email").fill(email)
        page.get_by_role("button", name="Send the link").click()
        expect(page.get_by_role("status")).to_contain_text("If an account exists")
        page.goto(f"{BASE}{link_from_mail(email, 'reset_password')}", wait_until="load")
        expect(page.get_by_role("button", name="Save the password")).to_be_enabled()
        page.get_by_label("New password").fill("nouveau-mdp-e2e")
        page.get_by_label("Confirm the password").fill("nouveau-mdp-e2e")
        page.get_by_role("button", name="Save the password").click()
        expect(page.get_by_role("status")).to_contain_text("Password changed")
        stale = old.new_page()
        stale.goto(f"{BASE}/en/app", wait_until="load")
        expect(stale).to_have_url(re.compile(r"/en/login"))          # ancienne session fermée
        page.get_by_role("link", name="Sign in").click()
        page.wait_for_url(re.compile(r"/en/login"))
        fill_login(page, email, "en", password="nouveau-mdp-e2e")
        page.wait_for_url(re.compile(r"/en/app"), timeout=20000)
        old.close()
        page.close()


@pytest.mark.parametrize("locale, paths, names, marker", [
    ("fr", ["/fr/mentions-legales", "/fr/cgv", "/fr/confidentialite"], ["Mentions légales", "CGU / CGV", "Confidentialité"],
     "Droit de rétractation"),
    ("en", ["/en/legal-notice", "/en/terms", "/en/privacy"], ["Legal notice", "Terms", "Privacy"],
     "Right of withdrawal"),
])
def test_legal_pages_and_footer_links(browser, locale, paths, names, marker):
    page = browser.new_page()
    for start in (f"/{locale}", f"/{locale}/{'connexion' if locale == 'fr' else 'login'}"):
        page.goto(f"{BASE}{start}", wait_until="load")
        footer_links = page.get_by_role("navigation", name=re.compile("Informations légales|Legal information"))
        for name, path in zip(names, paths):
            expect(footer_links.get_by_role("link", name=name, exact=True)).to_have_attribute("href", path)
    page.goto(f"{BASE}{paths[0]}", wait_until="load")
    expect(page.get_by_text("102 574 902").first).to_be_visible()
    page.goto(f"{BASE}{paths[1]}", wait_until="load")
    expect(page.get_by_role("heading", name=marker)).to_be_visible()
    page.goto(f"{BASE}{paths[2]}", wait_until="load")
    expect(page.get_by_text("cf_session").first).to_be_visible()
    with disposable_account() as (email, _):
        ctx = browser.new_context()
        ctx.add_cookies([session_cookie(email)])
        app = ctx.new_page()
        app.goto(f"{BASE}/{locale}/app", wait_until="load")
        expect(app.get_by_role("navigation", name=re.compile("Informations légales|Legal information"))
               .get_by_role("link", name=names[1], exact=True)).to_be_visible()
        ctx.close()
    page.close()


def test_delete_account_from_settings(browser):
    email, _ = create_account()
    try:
        ctx = browser.new_context()
        ctx.add_cookies([session_cookie(email)])
        page = ctx.new_page()
        page.goto(f"{BASE}/fr/app/settings?onglet=account", wait_until="load")
        page.get_by_label("Mot de passe", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Supprimer définitivement mon compte").click()
        page.wait_for_url(f"{BASE}/fr", timeout=20000)
        ctx.close()
        with pytest.raises(urllib.error.HTTPError) as e:
            session_cookie(email)                                     # connexion impossible : compte supprimé
        assert e.value.code == 401
    finally:
        delete_account(email)


def test_noindex_outside_prod(browser):
    page = browser.new_page()
    page.goto(f"{BASE}/fr", wait_until="load")
    expect(page.locator('meta[name="robots"]')).to_have_attribute("content", re.compile("noindex"))
    with urllib.request.urlopen(f"{BASE}/robots.txt") as r:
        assert "Disallow: /" in r.read().decode()
    page.close()
```

- [ ] **Étape 3 : matrice et Lighthouse**

`web/e2e/pages.py`, ajouter à `PAGES` :

```python
    ("mentions-legales", "/fr/mentions-legales", "/en/legal-notice", "public", None),
    ("cgv", "/fr/cgv", "/en/terms", "public", None),
    ("confidentialite", "/fr/confidentialite", "/en/privacy", "public", None),
    ("mot-de-passe-oublie", "/fr/mot-de-passe-oublie", "/en/forgot-password", "public", None),
    ("nouveau-mot-de-passe", "/fr/nouveau-mot-de-passe?jeton=lien-e2e-invalide",
     "/en/reset-password?jeton=lien-e2e-invalide", "public", None),
    ("confirmer-email", "/fr/confirmer-email?jeton=lien-e2e-invalide", "/en/confirm-email?jeton=lien-e2e-invalide",
     "public", "[data-state='error']"),
    ("parametres-notifications", "/fr/app/settings?onglet=notifications", "/en/app/settings?onglet=notifications",
     "session", None),
    ("parametres-compte", "/fr/app/settings?onglet=account", "/en/app/settings?onglet=account", "session", None),
```

`web/e2e/lighthouse/run.mjs` :
- l'inscription du compte jetable envoie `{ email, password: PASSWORD, username: \`lh${tag}\`, accept_terms: true }`
  puis `await api("POST", \`/admin/users/${encodeURIComponent(email)}/verify\`);` ;
- ajouter à `PAGES` : `{ locale: "fr", path: "/fr/cgv", auth: false }` et
  `{ locale: "en", path: "/en/privacy", auth: false }`.

- [ ] **Étape 4 : lancer**

```bash
docker compose restart api worker-io web
docker compose --profile tools run --rm e2e
docker compose --profile tools run --rm lighthouse
```

Attendu : tout passe (matrice : aucun débordement de 360 à 1440 px, axe sans violation, FR/EN, clair/sombre ;
Lighthouse ≥ 0,95). Corriger les écarts dans les composants des tâches 11–13 (contrastes : tokens seulement).

- [ ] **Étape 5 : commit**

```bash
git add web/e2e/test_launch.py web/e2e/helpers.py web/e2e/test_accounts.py web/e2e/pages.py web/e2e/lighthouse/run.mjs
git commit -m "test(e2e): confirmation, mot de passe oublié, pages légales et suppression"
```

---

### Tâche 18 : documentation et vérification complète

**Dépend de :** T1–T17. **Parallèle avec :** rien.

**Fichiers :**
- Créer : `docs/deploiement.md`, `tests/test_site_links.py`
- Modifier : `README.md`, `.env.prod.example` (relecture seulement si un réglage a changé)

- [ ] **Étape 0 : contrôle croisé des adresses** — `tests/test_site_links.py` (les liens des e-mails de T4 suivent
les adresses localisées du site de T10 ; écrit ici car les deux files sont alors terminées) :

```python
"""Les liens des e-mails (clipfactory/site_links.py) suivent les adresses localisées du site (routing.ts)."""
import re
from pathlib import Path

import pytest

from clipfactory.site_links import PATHS

ROUTING = Path(__file__).resolve().parents[1] / "web" / "src" / "i18n" / "routing.ts"
pytestmark = pytest.mark.skipif(not ROUTING.exists(), reason="web/ absent de l'image")


def test_paths_match_web_routing():
    text = ROUTING.read_text(encoding="utf-8")
    routes = {m[0]: {"fr": m[1], "en": m[2]}
              for m in re.findall(r'"(/[^"]+)":\s*\{\s*fr:\s*"([^"]+)",\s*en:\s*"([^"]+)"\s*\}', text)}
    assert len(routes) >= 8                       # la regex lit bien routing.ts (sinon le test n'affirmerait rien)
    for kind in ("verify", "reset", "terms", "privacy"):
        assert PATHS[kind] in routes.values(), kind
```

`docker compose run --rm test pytest -q tests/test_site_links.py` — attendu : vert.

- [ ] **Étape 1 : `docs/deploiement.md`** — rédiger (en français) les sections suivantes, avec les commandes exactes
de ce plan :

1. **Vue d'ensemble** : schéma texte `navigateur → Caddy (443) → web:3000 (relais /backend) → api:8000` ;
   webhook Stripe direct vers l'api ; worker-io, backup, db ; R2 (`clipy-prod`, `clipy-backups`) ; images GHCR ;
   worker GPU sur le PC (provisoire, D2).
2. **Fichiers** : `compose.prod.yaml`, `deploy/Caddyfile`, `.env.prod.example`, `scripts/deploy.sh`,
   `scripts/deploy-remote.sh`, `scripts/vps-setup.sh`, `scripts/restore.sh`, `scripts/check-deploy.sh`,
   `deploy/compose.tunnel.yaml`, `.github/workflows/*.yml` ; ce qui vit sur le VPS : `/srv/clipy/{compose.prod.yaml,
   Caddyfile, restore.sh, .env.prod, .env, DEPLOYED}`.
3. **Première installation** : tâches 20 et 21 de ce plan (services externes, `vps-setup.sh`, connexion GHCR,
   `.env.prod`), puis `./scripts/deploy.sh latest`.
4. **Secrets de production** : tableau réglage → où l'obtenir → exemple de forme (jamais de vraie valeur) :
   `CF_ADMIN_TOKEN` (`openssl rand -hex 32`), `POSTGRES_PASSWORD` + `CF_DATABASE_URL`, clés R2 (deux jetons limités
   chacun à son bucket), Stripe (clé secrète, secret du webhook `https://clipy.fr/backend/billing/webhook`, cinq
   événements), Brevo (clé API), Anthropic, `CF_ADMIN_EMAIL`, `ACME_EMAIL`. Règle : `.env.prod` n'existe que sur le
   VPS, droits 600 ; il n'est jamais copié sur le PC ni affiché.
5. **Mettre à jour** : fusion `develop` → `main` (après `./scripts/test.sh --tout`), attendre le workflow
   « Images », `./scripts/deploy.sh latest` ; ce que fait le script ; `DEPLOYED`.
6. **Revenir en arrière** : `cat /srv/clipy/DEPLOYED` (2ᵉ ligne : version précédente) puis
   `./scripts/deploy.sh <sha>` ; les migrations ne sont pas défaites : règle « migrations compatibles avec la
   version précédente » ; en dernier recours, `./restore.sh <date> --production` (sauvegarde `predeploy`).
7. **Sauvegardes** : chaque nuit à 3 h (Paris), `clipy-backups/db/`, 30 jours ; lister
   (`./restore.sh --liste`), vérifier (`./restore.sh AAAA-MM-JJ`), restaurer la prod (`--production`) ; sauvegarde
   manuelle : `docker compose run --rm backup python -m clipfactory.backup run`.
8. **Surveillance et alertes** : UptimeRobot (moniteurs `https://clipy.fr/backend/health` mot-clé `"status":"ok"`
   et `https://clipy.fr/fr`, toutes les 5 min, alerte e-mail) ; alertes `CF_ADMIN_EMAIL` (tâches en échec > 5/h,
   webhook Stripe en erreur, sauvegarde échouée ; une par heure et par sujet) ; journaux :
   `docker compose logs --since 1h api worker-io`.
9. **E-mails** : Brevo, expéditeur `no-reply@clipy.fr` ; enregistrements DNS (code Brevo, DKIM, SPF
   `v=spf1 include:spf.brevo.com ~all` fusionné avec un SPF existant, DMARC `v=DMARC1; p=none; rua=mailto:…`) ; hors
   prod, les e-mails sont écrits dans les journaux (`docker compose logs worker-io | grep "e-mail non envoyé"`).
10. **Sécurité du serveur** : ce que règle `vps-setup.sh` ; vérifications (`sudo ufw status`,
    `sudo fail2ban-client status sshd`, `ssh -o PubkeyAuthentication=no clipy@clipy.fr` refusé).
11. **Worker GPU provisoire (jusqu'à D2)** : la procédure de la tâche 22, étape 6 (tunnel SSH,
    `deploy/compose.tunnel.yaml`, `.env.gpu-prod` sur le PC).
12. **Pages légales** : `config/legal.yaml` (seul endroit de l'identité de l'éditeur ; changer `version` à chaque
    modification des CGU/CGV) ; **relecture par un avocat recommandée avant l'ouverture large** ; médiateur de la
    consommation obligatoire.
13. **Stripe en mode réel** : la procédure de la tâche 23.

- [ ] **Étape 2 : `README.md`** — ajouter une section courte « Mise en ligne (clipy.fr) » : production sur le VPS
Hostinger (Compose + Caddy + images GHCR), `./scripts/deploy.sh <sha|latest>`, retour arrière par SHA, sauvegardes,
lien vers `docs/deploiement.md` ; dans « Tests », mentionner `scripts/check-deploy.sh` (lancé par `test.sh` quand un
fichier de déploiement change) et la CI GitHub Actions ; dans « Site », mentionner les e-mails (journaux en local,
`GET /admin/mails` pour les tests) et `CF_ENV`.

- [ ] **Étape 3 : vérification complète**

```bash
docker compose build api worker-io test
docker compose up -d
./scripts/test.sh --tout
./scripts/check-deploy.sh --images
```

Attendu : « Tout est passé. » et les deux images construites. En cas d'échec, corriger dans la tâche concernée
(nouveau commit), puis relancer.

- [ ] **Étape 4 : commit**

```bash
git add docs/deploiement.md README.md tests/test_site_links.py
git commit -m "docs: mise en ligne, déploiement et sauvegardes"
```

---

# Partie B — actions avec l'utilisateur (VPS, services externes)

Règles pour l'agent : il guide, propose les commandes exactes, vérifie les résultats affichés ; **l'utilisateur
saisit lui-même chaque secret** (dans les interfaces des services et dans `/srv/clipy/.env.prod` sur le VPS) ; l'agent
ne lit, n'affiche ni ne copie jamais `.env.prod` ni `.env.gpu-prod` ; aucun `git push` ni fusion sans son accord
explicite, demandé à chaque fois.

### Tâche 19 : valider l'identité légale de l'éditeur (avec l'utilisateur)

**Dépend de :** T7. **Questions : à tout moment ; modification et `pytest` : entre deux tâches de la file Python
(file en pause) ou après T15.** **À finir avant :** T22.

Valeurs relevées sur la fiche société.com (SIREN 102 574 902) et mises dans `config/legal.yaml` : dénomination
« MONSIEUR ELIES HARIATE » (affichée « Elies Hariate EI »), SIRET 102 574 902 00015, adresse 45 rue Léon Gambetta,
59188 Saint-Aubert ; code NAF 4791A (vente à distance).

- [ ] **Étape 1 : poser les questions à l'utilisateur, une par une**
  1. Dénomination affichée « Elies Hariate EI » et forme « entrepreneur individuel (micro-entreprise) » : exactes ?
  2. Adresse : l'adresse de la fiche est publiée sur le site (obligatoire pour un entrepreneur individuel, sauf
     domiciliation). La garder, ou donner l'adresse d'une domiciliation ?
  3. E-mail de contact public : créer `elieshariate@outlook.fr` (redirection vers sa boîte, par exemple via le
     transfert d'e-mails du registraire ou de Cloudflare), ou donner une autre adresse ?
  4. Directeur de la publication : « Elies Hariate » ?
  5. Médiateur de la consommation (obligatoire pour vendre à des particuliers) : en a-t-il choisi un parmi ceux
     référencés par la Commission d'évaluation et de contrôle de la médiation (liste sur economie.gouv.fr) ? Nom et
     site. S'il n'en a pas encore, la section « Médiation » reste masquée et l'ouverture large attend ce choix.
  6. Hébergeurs : vérifier ensemble les adresses de Hostinger International Ltd et de Cloudflare, Inc. (pages
     légales de ces sociétés) et compléter celle de RunPod si elle est publiée.
  7. Code NAF 4791A : lui signaler que l'activité déclarée (vente à distance) peut ne pas couvrir un service en
     ligne par abonnement ; à vérifier de son côté (guichet unique / URSSAF) — aucun changement dans le code.
- [ ] **Étape 2 : reporter ses réponses** dans `config/legal.yaml` seulement (changer `version` s'il modifie un
  texte des CGU/CGV) ; `docker compose run --rm test pytest -q tests/test_legal.py` (vert) ; vérifier
  `http://localhost:3010/fr/mentions-legales` et `/en/legal-notice`.
- [ ] **Étape 3 : commit** `git add config/legal.yaml && git commit -m "docs(legal): identité de l'éditeur validée"`.
- [ ] **Étape 4 :** lui rappeler qu'une relecture des CGU/CGV et de la politique de confidentialité par un avocat est
  recommandée avant l'ouverture large.

### Tâche 20 : préparer les services externes (avec l'utilisateur)

**Dépend de :** rien de la partie A (peut commencer tôt). **À finir avant :** T22.

Ce que l'utilisateur fournit ou fait lui-même : accès au panneau Hostinger (IP du VPS, système), accès au
registraire de `clipy.fr`, comptes Brevo, Cloudflare, Stripe, Anthropic, UptimeRobot, GitHub ; il saisit les clés
dans `.env.prod` à la tâche 21.

- [ ] **A. DNS (registraire de clipy.fr)** : `A @ → <IP du VPS>`, `A www → <IP du VPS>` (ou `CNAME www → clipy.fr`),
  **pas d'enregistrement `AAAA`** (supprimer celui que le registraire aurait créé) : sans IPv6 configurée dans
  Docker, les visiteurs IPv6 passeraient par le relais de Docker et partageraient tous la même adresse privée, donc
  les mêmes limites de débit ; TTL 300. Vérifier depuis le PC : `dig +short clipy.fr` et
  `dig +short www.clipy.fr` → l'IP du VPS. Ne pas activer de proxy CDN devant le domaine (Caddy obtient lui-même le
  certificat).
- [ ] **B. Brevo** : *Senders, Domains & Dedicated IPs* → *Domains* → ajouter `clipy.fr` → créer chez le registraire
  les enregistrements affichés (TXT `brevo-code:…`, DKIM, DMARC) en les copiant tels quels ; SPF : un seul
  enregistrement TXT `v=spf1 include:spf.brevo.com ~all` (fusionner avec un SPF existant) ; DMARC si Brevo ne le
  fournit pas : TXT `_dmarc` = `v=DMARC1; p=none; rua=mailto:<adresse de l'utilisateur>` ; cliquer « Authenticate »
  jusqu'à quatre coches vertes ; *Senders* → ajouter `Clipy <no-reply@clipy.fr>` ; *SMTP & API* → *API keys* →
  créer une clé « clipy-prod » (gardée pour `CF_BREVO_API_KEY`).
- [ ] **C. Cloudflare R2** : créer les buckets `clipy-prod` et `clipy-backups` (juridiction UE conseillée : adresse
  `https://<compte>.eu.r2.cloudflarestorage.com`) ; *Manage R2 API Tokens* → deux jetons « Object Read & Write »,
  chacun limité à un seul bucket (`clipy-prod` → `CF_S3_*`, `clipy-backups` → `CF_BACKUP_*`) ; noter l'identifiant
  du compte (adresse S3).
- [ ] **D. Stripe (mode test d'abord)** : *Settings → Business → Public details* : site `https://clipy.fr`, CGV
  `https://clipy.fr/fr/cgv`, confidentialité `https://clipy.fr/fr/confidentialite`, e-mail de support (exigé par la
  case de consentement du Checkout) ; *Developers → Webhooks* → point d'accès `https://clipy.fr/backend/billing/webhook`
  avec les événements `checkout.session.completed`, `invoice.paid`, `invoice.payment_failed`,
  `customer.subscription.updated`, `customer.subscription.deleted` → noter le secret `whsec_…` ; clé secrète de
  test `sk_test_…` (les six prix existent déjà dans « Clipy TEST »).
- [ ] **E. Anthropic** : console → clé API « clipy-prod » (`ANTHROPIC_API_KEY`) ; régler une limite de dépense.
- [ ] **F. GitHub** : *Settings → Developer settings → Personal access tokens (classic)* → jeton `read:packages`
  seulement, nommé « vps-clipy-ghcr » (pour `docker login ghcr.io` sur le VPS).
- [ ] **G. UptimeRobot** : créer le compte (les moniteurs sont créés à la tâche 22, une fois le site en ligne).

### Tâche 21 : préparer le VPS (avec l'utilisateur)

**Dépend de :** T16, T20-A. **À finir avant :** T22.

- [ ] **Étape 1 : clé SSH** (PC) : si `~/.ssh/clipy_vps` n'existe pas : `ssh-keygen -t ed25519 -f ~/.ssh/clipy_vps
  -C clipy-vps` ; l'envoyer à root : `ssh-copy-id -i ~/.ssh/clipy_vps.pub root@<IP>` (mot de passe root du panneau
  Hostinger, saisi par l'utilisateur).
- [ ] **Étape 2 : préparation** : `ssh root@<IP> "CLIPY_USER=clipy SSH_PUBKEY='$(cat ~/.ssh/clipy_vps.pub)' bash -s"
  < scripts/vps-setup.sh` ; **sans fermer cette session**, dans un second terminal :
  `ssh -i ~/.ssh/clipy_vps clipy@<IP> 'docker version && sudo ufw status && sudo fail2ban-client get sshd maxretry
  && sudo fail2ban-client get sshd findtime'` → Docker répond, ports 22/80/443 ouverts, `5`, `600`.
- [ ] **Étape 3 : accès** : ajouter dans `~/.ssh/config` du PC
  `Host clipy` / `HostName <IP>` / `User clipy` / `IdentityFile ~/.ssh/clipy_vps` ; vérifier que root et le mot de
  passe sont refusés : `ssh root@<IP>` → refusé ; `ssh -o PubkeyAuthentication=no clipy@<IP>` →
  `Permission denied (publickey)`.
- [ ] **Étape 4 : registre** : `ssh -t clipy 'docker login ghcr.io -u EliesI'` (l'utilisateur colle le jeton
  `read:packages`).
- [ ] **Étape 5 : secrets** : `scp .env.prod.example clipy:/srv/clipy/.env.prod && ssh -t clipy 'chmod 600
  /srv/clipy/.env.prod && nano /srv/clipy/.env.prod'` ; l'utilisateur remplit chaque valeur (jetons générés sur le VPS
  avec `openssl rand -hex 32`, mot de passe de la base répété dans `CF_DATABASE_URL`, clés des tâches 20-B à 20-E,
  `CF_ADMIN_EMAIL`, `ACME_EMAIL`). L'agent ne lit pas le fichier ; contrôle sans afficher les valeurs :
  `ssh clipy "grep -cE '^[A-Z_]+=$' /srv/clipy/.env.prod"` → `0` (aucune valeur vide).

### Tâche 22 : mise en ligne et vérification des critères de réussite (avec l'utilisateur)

**Dépend de :** T18, T19, T20, T21.

- [ ] **Étape 1 : publier le code** — demander l'accord explicite de l'utilisateur pour pousser la branche et ouvrir
  la PR `feat/mise-en-ligne` → `develop` ; CI verte ; puis, sur son accord (chaque fois), fusion dans `develop`, puis
  `develop` → `main` ; attendre le workflow « Images » vert (`gh run watch`). Les paquets GHCR restent privés.
- [ ] **Étape 2 : déployer** : `CLIPY_SSH=clipy ./scripts/deploy.sh latest` → « Production à jour : <sha> ». En
  cas d'échec au premier lancement (certificat pas encore émis), regarder `ssh clipy 'cd /srv/clipy && docker
  compose logs --since 10m caddy api'`, corriger, relancer.
- [ ] **Étape 3 : réglages du stockage et de Stripe** :
  `ssh clipy 'cd /srv/clipy && docker compose run --rm api clip storage cors'` (sans droit : coller le JSON affiché
  dans R2 → `clipy-prod` → *CORS policy*) ; `… clip storage lifecycle --days 120` (ou règle équivalente dans
  Cloudflare) ; `… docker compose run --rm backup python -m clipfactory.backup lifecycle --days 30` (ou règle dans
  Cloudflare, préfixe `db/`) ; `… docker compose run --rm api clip billing portal-setup`.
- [ ] **Étape 4 : critère 1 (HTTPS)** : `curl -sI https://clipy.fr/fr | head -n 1` → `200` ;
  `curl -sI http://clipy.fr` → `308` vers `https://` ; `curl -sI https://www.clipy.fr/fr/cgv` → `301`/`308` vers
  `https://clipy.fr/fr/cgv` ; `curl -sI https://clipy.fr/fr | grep -iE "strict-transport|x-content-type|referrer-policy|permissions-policy"`
  → quatre lignes ; `curl -s https://clipy.fr/backend/health` → `"status":"ok"` ; certificat :
  `echo | openssl s_client -connect clipy.fr:443 -servername clipy.fr 2>/dev/null | openssl x509 -noout -issuer -dates`
  (Let's Encrypt, valide) ; `curl -s https://clipy.fr/robots.txt` → `Allow: /` ; pas de `noindex` dans
  `curl -s https://clipy.fr/fr`. Éditeur : ouvrir un clip dans l'éditeur, vérifier
  `curl -sI https://clipy.fr/fr/app/clips/<id>/edit` → `cross-origin-embedder-policy: require-corp`.
- [ ] **Étape 5 : critère 2 (parcours complet, Stripe en test)** : l'utilisateur s'inscrit avec une adresse de test
  (pas `elieshariate@outlook.fr`, qui reste réservé à son compte réel) → e-mail reçu → dans la source de l'e-mail,
  `spf=pass` et `dkim=pass` ; clic → bandeau disparu ; « S'abonner » → case de renonciation visible au Checkout →
  carte `4242 4242 4242 4242` → crédits affichés après le webhook (Stripe → Webhooks → événements en 200) ; ajout
  d'une vidéo courte (2–3 min) → ingestion et sélection sur le VPS (`docker compose logs -f worker-io`) ; les étapes
  GPU attendent le worker GPU (étape 6) → clips → téléchargement.
- [ ] **Étape 6 : worker GPU provisoire (jusqu'à D2)** : sur le VPS, `cp` de `deploy/compose.tunnel.yaml` dans
  `/srv/clipy` (`scp deploy/compose.tunnel.yaml clipy:/srv/clipy/`) puis `CLIPY_SSH=clipy ./scripts/deploy.sh <sha
  déployé>` ; sur le PC, l'utilisateur crée `.env.gpu-prod` (jamais commité, jamais lu par l'agent) avec
  `CF_DATABASE_URL=postgresql+psycopg://clip:<mot de passe>@127.0.0.1:15432/clip`, les quatre réglages `CF_S3_*` de
  `clipy-prod`, `CF_S3_BUCKET=clipy-prod`, `CF_S3_REGION=auto`, `CF_SITE_URL=https://clipy.fr` (liens des e-mails
  « clips prêts », mis en file par le worker GPU à la fin du rendu) et `CF_ENV_FILE=` (vide : le `.env` local, monté
  dans `/app`, n'est pas lu) ; tunnel : `ssh -N -L 127.0.0.1:15432:127.0.0.1:5432
  clipy &` ; worker : `docker run --rm --gpus all --network host --env-file .env.gpu-prod -e
  NVIDIA_DRIVER_CAPABILITIES=compute,video,utility -v "$PWD:/app" -v clipping_model-cache:/root/.cache
  clipping-worker-gpu python -m clipfactory.workers.run gpu` (image construite par `docker compose build
  worker-gpu` ; nom exact : `docker images | grep worker-gpu`). Arrêter le worker local habituel pendant ce temps
  (`docker compose stop worker-gpu`) pour ne pas mélanger les bases. Fin : supprimer `/srv/clipy/compose.tunnel.yaml`
  et redéployer quand D2 prend le relais.
- [ ] **Étape 7 : critère 3 (e-mails)** : mot de passe oublié depuis `/fr/connexion` → e-mail → nouveau mot de passe
  → l'autre navigateur est déconnecté ; passer le compte en anglais (Paramètres → Profil) puis attendre « Your clips
  are ready » à la fin du traitement ; crédits bas : `ssh clipy 'cd /srv/clipy && docker compose exec api clip
  credits <adresse de test> --ajuster -110 --note "essai crédits bas"'` (`exec` et non `run` : la commande appelle
  l'API sur `localhost:8000`, qui n'écoute que dans le conteneur `api` en marche) puis ajouter une vidéo d'une minute → e-mail
  « crédits bas » (une seule fois) ; contrôle : `docker compose exec db psql -U clip -c "select template, locale,
  sent_at is not null as envoye from email_outbox order by id desc limit 10"`.
- [ ] **Étape 8 : critère 4 (légal)** : pied de page de l'accueil, de la connexion, du tableau de bord et des pages
  légales (FR et EN) ; case CGU obligatoire à l'inscription (`select terms_accepted_at, terms_version from app_user
  order by id desc limit 1`) ; case de renonciation au Checkout ; suppression du compte de test depuis Paramètres →
  Compte → l'abonnement de test est annulé dans Stripe, le compte n'existe plus.
- [ ] **Étape 9 : critère 5 (sauvegardes)** : `ssh clipy 'cd /srv/clipy && docker compose run --rm backup python -m
  clipfactory.backup nightly && ./restore.sh --liste'` → la sauvegarde du jour (et `predeploy`) ; vérification :
  `./restore.sh <AAAA-MM-JJ>` → « Vérification réussie » avec le nombre de comptes, vidéos, clips ; le lendemain,
  vérifier la sauvegarde de 3 h dans R2 (`clipy-backups/db/`). Alerte : `docker compose run --rm -e
  CF_BACKUP_SECRET_ACCESS_KEY=cle-fausse backup python -m clipfactory.backup nightly` → e-mail « [Clipy] Alerte :
  backup » reçu par `CF_ADMIN_EMAIL`.
- [ ] **Étape 10 : critère 6 (déploiement, retour arrière, surveillance)** : retour arrière :
  `ssh clipy cat /srv/clipy/DEPLOYED` puis `CLIPY_SSH=clipy ./scripts/deploy.sh <sha de la 2ᵉ ligne>` (ou, s'il n'y
  en a pas encore, le SHA courant) → site toujours en ligne → redéployer `latest`. UptimeRobot : moniteur HTTP(S)
  « keyword » `https://clipy.fr/backend/health` (mot-clé `"status":"ok"`, toutes les 5 min) et moniteur HTTP(S)
  `https://clipy.fr/fr`, alerte par e-mail ; arrêt volontaire : `ssh clipy 'cd /srv/clipy && docker compose stop
  web'` → e-mail d'alerte reçu (≤ 10 min) → `docker compose start web` → e-mail de retour.
- [ ] **Étape 11 : sécurité** : limite par IP réelle : `for i in $(seq 6); do curl -s -o /dev/null -w '%{http_code}\n'
  -X POST https://clipy.fr/backend/auth/password/forgot -H 'Origin: https://clipy.fr' -H 'Content-Type: application/json'
  -H "X-Forwarded-For: 198.51.100.$i" -d '{"email":"personne@exemple.test"}'; done` → cinq `202` puis `429` malgré
  l'en-tête changeant ; `docker compose exec db psql -U clip -c "select bucket, key from rate_hit order by id desc
  limit 3"` → l'IP publique du PC (pas une adresse 172.x) ; base fermée : `nc -zv -w 3 clipy.fr 5432` → refusé ;
  fail2ban : `ssh clipy 'sudo fail2ban-client status sshd'`.
- [ ] **Étape 12 : bilan** : cocher chaque critère de la spec (1 à 6) avec l'utilisateur ; noter dans la PR les
  éventuels écarts (par exemple pipeline GPU dépendant du PC jusqu'à D2).

### Tâche 23 : passer Stripe en mode réel (avec l'utilisateur, quand le compte est activé)

**Dépend de :** T22 ; activation du compte Stripe (pièces d'identité, IBAN) par l'utilisateur.

- [ ] Mode réel : recréer les trois produits et six prix (ou « Copier en mode réel ») avec les mêmes clés de
  recherche (`plan_decouverte`, `plan_clippeur`, `plan_pro`, `pack_100`, `pack_500`, `pack_1500`) et la métadonnée
  `credits` (120, 600, 2000, 100, 500, 1500) ; pied de facture « TVA non applicable, art. 293 B du CGI » ;
  *Public details* comme à la tâche 20-D ; nouveau webhook (mêmes adresse et événements) → nouveau `whsec_…`.
- [ ] L'utilisateur remplace `CF_STRIPE_SECRET_KEY` (`sk_live_…`) et `CF_STRIPE_WEBHOOK_SECRET` dans
  `/srv/clipy/.env.prod` (`ssh -t clipy nano /srv/clipy/.env.prod`), puis :
  `ssh clipy 'cd /srv/clipy && docker compose up -d --force-recreate api worker-io backup && docker compose run --rm
  api clip billing portal-setup'`.
- [ ] Essai réel : abonnement Découverte avec sa propre carte → crédits reçus → facture Stripe reçue par e-mail →
  remboursement depuis le tableau de bord Stripe et résiliation dans le portail → statut « canceled » dans
  `GET /billing`.
