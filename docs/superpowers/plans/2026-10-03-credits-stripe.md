# D3 — Crédits, abonnements Stripe et ajout de vidéo — plan d'implémentation

> **Pour les agents :** sous-compétence requise : superpowers:subagent-driven-development (recommandé) ou
> superpowers:executing-plans. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** Clipy devient payant et autonome : un compte s'abonne par Stripe Checkout, reçoit ses crédits au
webhook, achète des packs, gère son abonnement dans le portail Stripe, ajoute une vidéo depuis le site (lien ou
fichier, plage facultative) en voyant son coût, et chaque tâche du pipeline laisse une trace de son coût réel.

**Architecture :** un registre de crédits en ajout seul (`credit_entry`) et un compteur verrouillé par compte
(`credit_balance`), tenus dans la même transaction par `clipfactory/credits.py` ; tout appel à Stripe passe par un seul
objet (`billing.api`, remplacé par un faux dans les tests) ; les webhooks sont signés, dédoublonnés (`stripe_event`
+ `stripe_ref` unique) et relisent l'abonnement chez Stripe (ordre des événements indifférent) ; l'ajout de vidéo
réserve les crédits en créant la vidéo, l'ingestion ne télécharge ou ne découpe que la plage, et un échec avant la
sélection ou un doublon du même compte rembourse ; le worker écrit une ligne `usage_cost` à la fin de chaque tâche.

**Technologies :** Python 3.12, FastAPI, SQLAlchemy/Alembic, PostgreSQL 16, paquet officiel `stripe` (16.x), yt-dlp,
ffmpeg, boto3 (stockage objet de D1, serveur S3 local RustFS = service Compose `minio`), Next.js 16, next-intl,
Vitest, Playwright Python, Stripe CLI (Docker), Docker Compose.

**Spec :** `docs/superpowers/specs/2026-10-03-credits-stripe-design.md`

## Contraintes globales

- Branche `feat/credits-stripe`, tirée de `develop` **après la fusion de D1** (stockage objet). Le plan suppose les
  interfaces de D1 en place : `clipfactory.blobstore` (`put_file`, `put_bytes`, `get_bytes`, `get_file`, `stat`,
  `exists`, `delete`, `delete_prefix`, `list_keys`, `signed_url(..., internal=True)`, `StorageNotFound`,
  `StorageUnavailable`), `clipfactory.storage` (`source_key`, `put_json`, …), `clipfactory.workspace.workspace(task)`
  (`ws.dir`, `ws.path()`, `ws.fetch()`, `ws.publish()`), colonnes `Video.source_expired_at` / `Clip.files_expired_at`,
  fixture pytest `store`, aides de test `put_json` / `put_test_video`, ingestion et nettoyage dans leur version D1.
  Tête Alembic au départ : `b8e4d2f6a9c1`.
- Tout dans Docker : tests Python `docker compose run --rm test pytest …` ; site `docker compose run --rm web npm test`
  et `docker compose run --rm web npx tsc --noEmit` ; e2e `docker compose --profile tools run --rm e2e`. Après une
  modification Python, les conteneurs en marche ne la voient qu'après `docker compose restart api worker-io
  worker-gpu` ; après une modification de `.env` (faite par l'utilisateur), `docker compose up -d api worker-io
  worker-gpu` (`restart` ne relit pas `env_file`). Après l'ajout de `stripe` (tâche 1) : `docker compose build api worker-io worker-gpu test test-gpu`
  (une fois).
- Commits en français, conventional commits, messages courts, **aucune mention de Claude**, jamais de `git push`.
  Chaque tâche ne commite **que ses propres fichiers** (`git add <fichiers>` explicites, jamais `git add -A`).
- **Exécution séquentielle des tâches 1 à 10, 14 et 15** : les tests Python partagent la base `clip_test`
  (`drop_all`/`TRUNCATE`), la base jetable `clip_migr_test`, le bucket `clipy-test` et le montage `./:/app` ; deux
  pytest simultanés s'effaceraient l'un l'autre. Seules les tâches 11, 12 et 13 (site, Vitest, sans base) peuvent
  tourner en parallèle.
- **Ne jamais lire les journaux du service `stripe-cli`** (`docker compose logs stripe-cli` affiche le secret
  `whsec_…`).
- **Ne jamais lire, afficher ni modifier `.env` ni `.env.staging`.** Les secrets Stripe sont **uniquement** dans `.env`
  (`CF_STRIPE_SECRET_KEY`, `CF_STRIPE_WEBHOOK_SECRET`), remplis par l'utilisateur. Les tests n'appellent jamais
  Stripe (aucun réseau, aucun compte réel) : `billing.api` est remplacé par `tests/stripe_fakes.FakeStripe` et les
  webhooks sont signés par le test avec le secret `whsec_test`.
- Ne pas modifier le compte réel `elieshariate@outlook.fr` (pseudo slydux) ni ses données ; les e2e utilisent des
  comptes jetables (`e2e-…@exemple.test`).
- Valeurs exactes (spec) : Découverte 9 € / 120 crédits, Clippeur 29 € / 600, Pro 79 € / 2 000 ; packs 100 crédits
  4,99 €, 500 crédits 18,99 €, 1 500 crédits 54,99 € ; clés de recherche Stripe `plan_decouverte`, `plan_clippeur`,
  `plan_pro`, `pack_100`, `pack_500`, `pack_1500`, crédits lus dans la métadonnée `credits` de chaque prix (cache
  mémoire 10 minutes) ; 1 crédit = 1 minute commencée de la plage ; plage d'au moins 10 s ; fichiers mp4, mov, mkv,
  webm, 4 Go maximum ; envois non utilisés supprimés après 24 h ; plus de 3 vidéos en traitement → 429
  « Attends la fin d'un traitement » (pas pour un compte sans limite) ; délai d'attente de la page « Merci » affiché
  au bout de 30 s ; `CF_GPU_EUR_PER_HOUR` défaut 0,64 ; `CF_SITE_URL` défaut `http://localhost:3010` ; pied de
  facture « TVA non applicable, art. 293 B du CGI ».
- Le compte Stripe de test « Clipy TEST » contient déjà les six prix (clés de recherche + métadonnée `credits`).
  Le portail client est réglé par code : `docker compose exec api clip billing portal-setup`.
- Textes du site : toujours via next-intl, chaque clé dans `web/messages/fr.json` ET `web/messages/en.json` ;
  couleurs uniquement par tokens (`text-ink`, `bg-surface`, `text-accent-ink`…, jamais d'hexadécimal) ; responsive de
  360 à 1440 px sans débordement horizontal ; liens internes par `@/i18n/navigation` (jamais `next/link`) ;
  `web/src/rules.test.ts` doit rester vert.

## Review Focus

1. **Événements Stripe dans le désordre** : le passage à une formule supérieure est vu soit d'abord par la facture de
   prorata (`invoice.paid`, `billing_reason = subscription_update`), soit d'abord par
   `customer.subscription.updated` ; dans les deux ordres, un seul octroi de la différence — tests
   `test_upgrade_invoice_first_grants_once` et `test_upgrade_subscription_first_grants_once` (tâche 5).
2. **Remboursement après une remise à zéro** : vidéo réservée sur le mois puis les packs, renouvellement, puis échec
   de l'ingestion : seule la part des packs revient, et un second appel (relance, doublon) ne rembourse rien —
   `test_refund_after_reset_returns_pack_part_only_once` (tâche 2).
3. **Plages aux bornes** : fin un peu au-delà de la durée annoncée (durée yt-dlp arrondie), plage de 9,9 s, 60,0 s
   (1 crédit) contre 60,001 s (2 crédits) — `test_minutes_for_bounds` (tâche 2) et `test_range_bounds` (tâche 8).
4. **Envoi de fichier interrompu ou détourné** : partie de mauvaise taille, `complete` avant la dernière partie,
   `upload_id` d'un autre compte, même envoi utilisé pour une deuxième vidéo — `test_upload_rejects_bad_parts_and_other_accounts`
   et `test_same_upload_twice_returns_existing_video` (tâche 8).
5. **Profils synchronisés avant D3** : une ligne `profile.rules` en base qui contient encore `max_clips` ne casse pas
   la sélection et ne plafonne plus rien — `test_old_rules_with_max_clips_are_ignored` (tâche 3).

## Ordre et parallélisme

Exécution **séquentielle**, dans cet ordre (la tâche 6 vient après la 8 : toutes deux modifient
`clipfactory/api/app.py`, et la 6 relance tous les tests de `tests/api`) :

| Étape | Tâche |
|---|---|
| 1 | Tâche 1 (base) |
| 2 | Tâche 2 (registre de crédits) |
| 3 | Tâche 3 (sélection sans plafond) |
| 4 | Tâche 4 (suivi des coûts) |
| 5 | Tâche 5 (Stripe) |
| 6 | Tâche 7 (ingestion) |
| 7 | Tâche 8 (API d'ajout) |
| 8 | Tâche 6 (routes /billing, Stripe CLI) |
| 9 | Tâche 9 (administration et CLI) |
| 10 | Tâche 10 (site : messages, bibliothèques, solde côté serveur, clés des formules) |
| 11 | Tâche 11 (facturation) ‖ Tâche 12 (barre latérale) ‖ Tâche 13 (ajout de vidéo) — **seule étape parallèle** (Vitest et `tsc` seulement, fichiers disjoints, aucun test Python) |
| 12 | Tâche 14 (e2e, matrice, Lighthouse) |
| 13 | Tâche 15 (documentation, vérification complète, essai manuel avec l'utilisateur) |

## Écarts assumés par rapport à la spec

- **Envoi de fichier en parties** (`POST /me/uploads`, `PUT /me/uploads/{id}/parts/{n}`, `POST …/complete`) au lieu
  d'un seul `PUT /me/uploads` : le relais `/backend` de Next.js garde chaque corps en mémoire et le tronque au-delà
  de 210 Mo ; 4 Go en une requête sont impossibles sans l'envoi direct vers R2 (hors périmètre).
- **Page « Merci »** : elle interroge `GET /billing/checkout-status?session_id=…` (le webhook de cette session
  a-t-il crédité le compte ?) plutôt que `GET /billing`, qui ne permet pas de savoir si *ce* paiement est arrivé.
- **`subscription`** : colonne en plus `cancel_at_period_end` (afficher « Se termine le … ») ; `plan` et `status`
  nuls tant que le client Stripe existe sans abonnement (client créé au premier Checkout).
- **Coût GPU** compté pour les seules étapes du worker GPU (`GPU_KINDS`) ; les étapes io (téléchargement, cerveau)
  ont une ligne `usage_cost` avec `gpu_eur = 0`.
- **Administration par l'API** : `clip usage/credits/unlimited` passent par des routes `/admin/…` (comme le reste
  de la CLI) ; `DELETE /admin/videos/{id}` ajoutée (nettoyage des e2e, utile à l'administrateur).
- **Tarifs publics** : la page d'accueil garde ses montants dans `config/landing.yaml` (affichage, avec la clé
  `decouverte|clippeur|pro` de chaque formule) ; ce qui est facturé et les crédits accordés viennent des prix Stripe.
- **Doublon d'un lien** (décision du contrôleur) : même lien **et** même plage (ou les deux sans plage) → vidéo
  existante renvoyée sans débit ; même lien avec une autre plage → nouvelle vidéo (plusieurs passages d'une rediff).
- **Résiliation** : à `customer.subscription.deleted`, le reliquat des crédits du mois expire (ligne `expire_monthly`,
  plus aucun renouvellement ne le remettrait à zéro) ; les packs restent.
- **Suppression d'un compte** (`DELETE /admin/users/{email}`) : l'abonnement en cours est d'abord résilié chez Stripe.
- **Liens** : extracteur générique de yt-dlp interdit (`allowed_extractors = ["default", "-generic"]`) : un site non
  pris en charge donne 422 et le serveur ne lit jamais une adresse arbitraire.

---

### Tâche 1 : base — tables des crédits, abonnements, coûts ; réglages ; clés des envois

**Dépend de :** rien (D1 fusionnée). **Exécution :** séquentielle (étape 1).

**Fichiers :**
- Créer : `clipfactory/migrations/versions/c4d8e2a6f1b9_credits_stripe.py`
- Modifier : `clipfactory/db/models.py`, `clipfactory/settings.py`, `clipfactory/storage.py`, `pyproject.toml`,
  `tests/db/test_migrations.py`, `tests/db/test_models.py`, `tests/test_settings.py`, `tests/test_storage.py`

**Interfaces :**
- Produit (`clipfactory.db.models`) : `CreditPool` (`MONTHLY="monthly"`, `PACK="pack"`, `NONE="none"`),
  `CreditKind` (`GRANT_MONTHLY`, `EXPIRE_MONTHLY`, `GRANT_PACK`, `RESERVE`, `REFUND`, `ADJUST`, `USAGE_UNLIMITED`,
  valeurs en minuscules identiques aux noms de la spec), `CreditEntry`, `CreditBalance`, `Subscription`,
  `StripeEvent`, `UsageCost` ; `AppUser.unlimited: bool` ; `Video.range_start_s`, `Video.range_end_s`
  (`float | None`, toutes deux renseignées ou toutes deux nulles), `Video.credits_reserved: int` ; contrainte
  `uq_video_owner_sha256` (`UNIQUE (owner_id, sha256)`) à la place de l'unicité globale de `sha256`.
- Produit (`clipfactory.settings.Settings`) : `stripe_secret_key: str = ""`, `stripe_webhook_secret: str = ""`,
  `stripe_test_clock: str = ""`,
  `site_url: str = "http://localhost:3010"`, `gpu_eur_per_hour: float = 0.64`.
- Produit (`clipfactory.storage`) : `UPLOAD_EXTS = ("mp4", "mov", "mkv", "webm")`, `UPLOAD_ID_RE`,
  `upload_key(user_id: int, upload_id: str) -> str` (`uploads/<compte>/<id>.<ext>`),
  `upload_meta_key(key: str) -> str` (`<clé>.json`), `is_upload_key(value: str | None) -> bool`.

- [ ] **Étape 1 : dépendance et réglages**

Dans `pyproject.toml`, ajouter `"stripe>=16",` à la fin de `dependencies` (après `boto3`). Puis
`docker compose build api worker-io worker-gpu test test-gpu`.

Dans `clipfactory/settings.py`, après le bloc du stockage objet (après `product_slug`), ajouter :

```python

    # paiement Stripe (mode test en local) : clés dans .env, remplies par l'utilisateur ; vides dans les tests
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_test_clock: str = ""               # essais manuels seulement : horloge de test Stripe des nouveaux clients
    site_url: str = "http://localhost:3010"   # adresse publique du site : retours de Checkout et du portail Stripe
    gpu_eur_per_hour: float = 0.64            # coût GPU estimé (≈ L4 RunPod), remplacé par le coût réel en D2
```

- [ ] **Étape 2 : tests (ils échouent)**

`tests/test_settings.py`, dans le test des valeurs par défaut existant, ajouter :

```python
    assert s.stripe_secret_key == "" and s.stripe_webhook_secret == "" and s.stripe_test_clock == ""
    assert s.site_url == "http://localhost:3010" and s.gpu_eur_per_hour == 0.64
```

`tests/test_storage.py`, ajouter :

```python
def test_upload_keys():
    assert storage.upload_key(7, "a" * 32 + ".mkv") == f"uploads/7/{'a' * 32}.mkv"
    assert storage.upload_meta_key("uploads/7/x.mp4") == "uploads/7/x.mp4.json"
    assert storage.is_upload_key("uploads/7/x.mp4") and not storage.is_upload_key("/app/data/inbox/x.mp4")
    assert not storage.is_upload_key(None)
    assert storage.UPLOAD_ID_RE.match("0123456789abcdef0123456789abcdef.webm")
    assert not storage.UPLOAD_ID_RE.match("../../videos/1/source.mp4")
    assert not storage.UPLOAD_ID_RE.match("0123456789abcdef0123456789abcdef.exe")
```

`tests/db/test_models.py`, ajouter (imports en tête du fichier s'ils manquent) :

```python
import pytest
from sqlalchemy.exc import IntegrityError

from clipfactory.db.models import AppUser, CreditBalance, CreditEntry, Subscription, Video


def _user(session, name):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name)
    session.add(u)
    session.flush()
    return u


def test_sha256_unique_per_owner(session, profile):
    a, b = _user(session, "aaa"), _user(session, "bbb")
    session.add_all([Video(profile_id=profile.id, owner_id=a.id, sha256="f" * 64),
                     Video(profile_id=profile.id, owner_id=b.id, sha256="f" * 64)])
    session.flush()                                   # même fichier, deux comptes : accepté
    session.add(Video(profile_id=profile.id, owner_id=a.id, sha256="f" * 64))
    with pytest.raises(IntegrityError):
        session.flush()


def test_new_columns_defaults(session, profile):
    u = _user(session, "ccc")
    v = Video(profile_id=profile.id, owner_id=u.id)
    session.add(v)
    session.flush()
    session.refresh(u)
    session.refresh(v)
    assert u.unlimited is False
    assert (v.range_start_s, v.range_end_s, v.credits_reserved) == (None, None, 0)


def test_stripe_ref_is_unique_when_present(session):
    u = _user(session, "ddd")
    session.add_all([CreditEntry(user_id=u.id, delta=1, pool="pack", kind="adjust"),
                     CreditEntry(user_id=u.id, delta=1, pool="pack", kind="adjust")])
    session.flush()                                   # sans référence : autant qu'on veut
    session.add_all([CreditEntry(user_id=u.id, delta=1, pool="pack", kind="grant_pack", stripe_ref="cs_1"),
                     CreditEntry(user_id=u.id, delta=1, pool="pack", kind="grant_pack", stripe_ref="cs_1")])
    with pytest.raises(IntegrityError):
        session.flush()


def test_account_deletion_cascades_to_credits(session):
    u = _user(session, "eee")
    session.add_all([CreditBalance(user_id=u.id, monthly=1, pack=2),
                     CreditEntry(user_id=u.id, delta=3, pool="pack", kind="adjust"),
                     Subscription(user_id=u.id, stripe_customer_id="cus_x")])
    session.flush()
    session.delete(u)
    session.flush()
    assert session.query(CreditEntry).count() == 0 and session.query(Subscription).count() == 0
```

`tests/db/test_migrations.py` :
1. Dans `test_paths_become_keys_and_back`, remplacer `down = alembic(scratch_url, "downgrade", "-1")` par
   `down = alembic(scratch_url, "downgrade", "a7d3b1c9e5f2")` (la tête n'est plus la migration de D1).
2. Ajouter :

```python
def test_sha256_unique_per_owner_and_back(scratch_url):
    assert alembic(scratch_url, "upgrade", "b8e4d2f6a9c1").returncode == 0
    _sql(scratch_url, "INSERT INTO template (id, name, config) VALUES (1, 'classic', '{}')")
    _sql(scratch_url, "INSERT INTO profile (id, name, template_id, platforms, rules) VALUES (1, 'default', 1, '{}', '{}')")
    _sql(scratch_url, "INSERT INTO app_user (id, email, password_hash, locale, username, created_at) VALUES "
                      "(1, 'a@ex.fr', 'x', 'fr', 'aaa', now()), (2, 'b@ex.fr', 'x', 'fr', 'bbb', now())")
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, owner_id, sha256, created_at) VALUES "
                      "(1, 1, 'done', 1, 'h1', now())")
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert _sql(scratch_url, "SELECT credits_reserved, range_start_s FROM video")[0] == (0, None)
    assert _sql(scratch_url, "SELECT unlimited FROM app_user WHERE id = 1")[0][0] is False
    # même empreinte pour un autre compte : accepté désormais
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, owner_id, sha256, created_at) VALUES "
                      "(2, 1, 'done', 2, 'h1', now())")
    down = alembic(scratch_url, "downgrade", "b8e4d2f6a9c1")
    assert down.returncode == 0, down.stderr
    # retour à l'unicité globale : la seconde vidéo perd son empreinte (la plus ancienne la garde)
    assert _sql(scratch_url, "SELECT id, sha256 FROM video ORDER BY id") == [(1, "h1"), (2, None)]
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_settings.py tests/test_storage.py tests/db` — attendu : échecs
(`AttributeError` sur les réglages et les clés, `ImportError` sur `CreditEntry`, migration inconnue).

- [ ] **Étape 4 : clés des envois** — dans `clipfactory/storage.py`, ajouter `import re` en tête et, après
`asset_key` :

```python
# Fichiers envoyés depuis le site (avant l'ingestion) : uploads/<compte>/<32 hex>.<ext>, plus <clé>.json (nom,
# taille, envoi en plusieurs parties, durée). Supprimés par l'ingestion, ou par le nettoyage après 24 h sans usage.
UPLOAD_EXTS = ("mp4", "mov", "mkv", "webm")
UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}\.(mp4|mov|mkv|webm)$")


def upload_key(user_id: int, upload_id: str) -> str:
    return f"uploads/{user_id}/{upload_id}"


def upload_meta_key(key: str) -> str:
    return f"{key}.json"


def is_upload_key(value: str | None) -> bool:
    return bool(value) and value.startswith("uploads/")
```

- [ ] **Étape 5 : modèles** — dans `clipfactory/db/models.py` :

1. Docstring du module : `"""Tables de l'usine. Les fichiers sont dans le stockage objet ; la base garde leurs clés,
   les crédits et ce qu'on interroge."""`
2. Après `class ClipState`, ajouter :

```python
class CreditPool(StrEnum):
    MONTHLY = "monthly"   # crédits de la formule, remis à zéro à chaque renouvellement
    PACK = "pack"         # crédits achetés en pack, jamais remis à zéro
    NONE = "none"         # trace d'un compte sans limite : aucun effet sur le solde


class CreditKind(StrEnum):
    GRANT_MONTHLY = "grant_monthly"
    EXPIRE_MONTHLY = "expire_monthly"
    GRANT_PACK = "grant_pack"
    RESERVE = "reserve"
    REFUND = "refund"
    ADJUST = "adjust"
    USAGE_UNLIMITED = "usage_unlimited"
```

3. `AppUser` : après `display_name`, ajouter
   `unlimited: Mapped[bool] = mapped_column(default=False, server_default="false")   # bêta : aucun débit, tout est tracé`
4. `Video` :
   - `sha256: Mapped[str | None] = mapped_column(String(64))   # unique par compte (uq_video_owner_sha256)`
   - ajouter juste sous `__tablename__` :

```python
    # NULLS NOT DISTINCT est exclu : sha256 est NULL pour toutes les vidéos pas encore ingérées d'un compte (elles
    # entreraient en conflit). Les vidéos sans propriétaire (administration) ne sont donc pas protégées par la base ;
    # l'ingestion fait le contrôle de doublon dans le code pour tous.
    __table_args__ = (UniqueConstraint("owner_id", "sha256", name="uq_video_owner_sha256"),)
```

   - après `source_expired_at`, ajouter :

```python
    # plage demandée à l'ajout (secondes de la vidéo d'origine) ; None/None : vidéo entière
    range_start_s: Mapped[float | None]
    range_end_s: Mapped[float | None]
    credits_reserved: Mapped[int] = mapped_column(default=0, server_default="0")   # minutes facturées à l'ajout
```

5. À la fin du fichier, ajouter :

```python
class CreditEntry(Base):
    """Registre des crédits, en ajout seul : jamais modifié ni supprimé (sauf suppression du compte)."""
    __tablename__ = "credit_entry"
    __table_args__ = (Index("ix_credit_entry_user", "user_id", "id"), Index("ix_credit_entry_video", "video_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    delta: Mapped[int]
    pool: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(20))
    video_id: Mapped[int | None]   # sans clé étrangère : l'historique survit à la suppression d'une vidéo
    stripe_ref: Mapped[str | None] = mapped_column(String(255), unique=True)   # facture, session Checkout…
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()


class CreditBalance(Base):
    """Soldes d'un compte, tenus dans la même transaction que le registre (égaux à sa somme par pool)."""
    __tablename__ = "credit_balance"
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True)
    monthly: Mapped[int] = mapped_column(default=0, server_default="0")
    pack: Mapped[int] = mapped_column(default=0, server_default="0")


class Subscription(Base):
    """Client et abonnement Stripe d'un compte. `plan`/`status` nuls : client créé, pas encore abonné."""
    __tablename__ = "subscription"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), unique=True)
    stripe_customer_id: Mapped[str] = mapped_column(String(255), unique=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    plan: Mapped[str | None] = mapped_column(String(20))            # decouverte | clippeur | pro
    status: Mapped[str | None] = mapped_column(String(20))          # active | past_due | canceled
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_plan: Mapped[str | None] = mapped_column(String(20))    # formule inférieure prévue en fin de période
    cancel_at_period_end: Mapped[bool] = mapped_column(default=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class StripeEvent(Base):
    """Événement Stripe déjà traité (un webhook reçu deux fois n'a d'effet qu'une fois)."""
    __tablename__ = "stripe_event"
    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    type: Mapped[str] = mapped_column(String(100))
    received_at: Mapped[datetime] = _now_col()


class UsageCost(Base):
    """Coût d'une tâche terminée (durée, GPU estimé, cerveau). Sans clés étrangères : historique conservé."""
    __tablename__ = "usage_cost"
    __table_args__ = (Index("ix_usage_cost_user", "user_id"), Index("ix_usage_cost_video", "video_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None]
    user_id: Mapped[int | None]
    video_id: Mapped[int | None]
    clip_id: Mapped[int | None]
    kind: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int]
    worker: Mapped[str] = mapped_column(String(20), default="local")
    gpu_eur: Mapped[float] = mapped_column(default=0.0)
    brain_model: Mapped[str | None] = mapped_column(String(60))
    brain_input_tokens: Mapped[int] = mapped_column(default=0)
    brain_output_tokens: Mapped[int] = mapped_column(default=0)
    brain_eur: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[datetime] = _now_col()
```

- [ ] **Étape 6 : migration** — `clipfactory/migrations/versions/c4d8e2a6f1b9_credits_stripe.py` :

```python
"""crédits, abonnements Stripe, suivi des coûts, plage des vidéos, empreinte unique par compte

Revision ID: c4d8e2a6f1b9
Revises: b8e4d2f6a9c1
"""
import sqlalchemy as sa
from alembic import op

revision = 'c4d8e2a6f1b9'
down_revision = 'b8e4d2f6a9c1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('app_user', sa.Column('unlimited', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('video', sa.Column('range_start_s', sa.Float(), nullable=True))
    op.add_column('video', sa.Column('range_end_s', sa.Float(), nullable=True))
    op.add_column('video', sa.Column('credits_reserved', sa.Integer(), server_default='0', nullable=False))
    op.drop_constraint('video_sha256_key', 'video', type_='unique')
    op.create_unique_constraint('uq_video_owner_sha256', 'video', ['owner_id', 'sha256'])

    op.create_table(
        'credit_entry',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('delta', sa.Integer(), nullable=False),
        sa.Column('pool', sa.String(length=10), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('video_id', sa.Integer(), nullable=True),
        sa.Column('stripe_ref', sa.String(length=255), nullable=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('stripe_ref'),
    )
    op.create_index('ix_credit_entry_user', 'credit_entry', ['user_id', 'id'])
    op.create_index('ix_credit_entry_video', 'credit_entry', ['video_id'])
    op.create_table(
        'credit_balance',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('monthly', sa.Integer(), server_default='0', nullable=False),
        sa.Column('pack', sa.Integer(), server_default='0', nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )
    op.create_table(
        'subscription',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('stripe_customer_id', sa.String(length=255), nullable=False),
        sa.Column('stripe_subscription_id', sa.String(length=255), nullable=True),
        sa.Column('plan', sa.String(length=20), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('current_period_end', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pending_plan', sa.String(length=20), nullable=True),
        sa.Column('cancel_at_period_end', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
        sa.UniqueConstraint('stripe_customer_id'),
        sa.UniqueConstraint('stripe_subscription_id'),
    )
    op.create_table(
        'stripe_event',
        sa.Column('id', sa.String(length=255), nullable=False),
        sa.Column('type', sa.String(length=100), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'usage_cost',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('task_id', sa.Integer(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('video_id', sa.Integer(), nullable=True),
        sa.Column('clip_id', sa.Integer(), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('worker', sa.String(length=20), nullable=False),
        sa.Column('gpu_eur', sa.Float(), nullable=False),
        sa.Column('brain_model', sa.String(length=60), nullable=True),
        sa.Column('brain_input_tokens', sa.Integer(), nullable=False),
        sa.Column('brain_output_tokens', sa.Integer(), nullable=False),
        sa.Column('brain_eur', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_usage_cost_user', 'usage_cost', ['user_id'])
    op.create_index('ix_usage_cost_video', 'usage_cost', ['video_id'])


def downgrade() -> None:
    op.drop_index('ix_usage_cost_video', table_name='usage_cost')
    op.drop_index('ix_usage_cost_user', table_name='usage_cost')
    op.drop_table('usage_cost')
    op.drop_table('stripe_event')
    op.drop_table('subscription')
    op.drop_table('credit_balance')
    op.drop_index('ix_credit_entry_video', table_name='credit_entry')
    op.drop_index('ix_credit_entry_user', table_name='credit_entry')
    op.drop_table('credit_entry')
    op.drop_constraint('uq_video_owner_sha256', 'video', type_='unique')
    # retour à l'unicité globale : seule la plus ancienne vidéo d'une même empreinte la garde
    op.execute("UPDATE video v SET sha256 = NULL WHERE EXISTS "
               "(SELECT 1 FROM video o WHERE o.sha256 = v.sha256 AND o.id < v.id)")
    op.create_unique_constraint('video_sha256_key', 'video', ['sha256'])
    op.drop_column('video', 'credits_reserved')
    op.drop_column('video', 'range_end_s')
    op.drop_column('video', 'range_start_s')
    op.drop_column('app_user', 'unlimited')
```

Si `alembic check` signale un écart de nom de contrainte ou d'index, aligner le **modèle** sur la migration (pas
l'inverse). Si la contrainte d'origine ne s'appelle pas `video_sha256_key` (vérifier avec
`docker compose exec db psql -U clip -c '\d video'`), reprendre le nom réel dans les deux sens.

- [ ] **Étape 7 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_settings.py tests/test_storage.py tests/db` — attendu : tout passe.

- [ ] **Étape 8 : commit**

```bash
git add pyproject.toml clipfactory/settings.py clipfactory/storage.py clipfactory/db/models.py \
  clipfactory/migrations/versions/c4d8e2a6f1b9_credits_stripe.py tests/test_settings.py tests/test_storage.py \
  tests/db/test_models.py tests/db/test_migrations.py
git commit -m "feat(base): crédits, abonnements, coûts et plage des vidéos"
```

---

### Tâche 2 : registre des crédits (`clipfactory/credits.py`)

**Dépend de :** tâche 1. **Exécution :** séquentielle (étape 2).

**Fichiers :**
- Créer : `clipfactory/credits.py`, `tests/test_credits.py`

**Interfaces :**
- Consomme : modèles de la tâche 1.
- Produit (`clipfactory.credits`) :
  - `class InsufficientCredits(Exception)` avec `.needed: int`, `.available: int` ;
    `class NegativeBalance(Exception)`.
  - `minutes_for(duration_s: float) -> int` ;
  - `lock_balance(s, user_id: int) -> CreditBalance` (crée la ligne au besoin, `SELECT … FOR UPDATE` : sert aussi de
    verrou par compte) ; `balance(s, user_id: int) -> tuple[int, int]` (mois, packs ; sans verrou) ;
  - `reserve(s, user: AppUser, video: Video, minutes: int) -> None` (`video.id` doit exister : `s.flush()` avant) ;
  - `refund(s, video: Video, reason: str) -> int` (crédits rendus ; une seule fois par vidéo) ;
  - `renew(s, user_id: int, plan_credits: int, stripe_ref: str) -> bool` ;
  - `upgrade(s, user_id: int, old_credits: int, new_credits: int, stripe_ref: str) -> bool` ;
  - `grant_pack(s, user_id: int, credits: int, stripe_ref: str) -> bool` ;
  - `expire(s, user_id: int, stripe_ref: str) -> bool` (fin d'abonnement : le reliquat du mois expire) ;
  - `adjust(s, user_id: int, delta: int, pool: str, note: str) -> None` ;
  - `check(s) -> list[dict]` (écarts `{"user_id", "stored": (mois, packs), "ledger": (mois, packs)}`) ;
  - `history(s, user_id: int, page: int, per_page: int = 20) -> tuple[list[CreditEntry], bool]`.
  - Aucune fonction ne valide la transaction : l'appelant fait `s.commit()`.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_credits.py` :

```python
import threading

import pytest

from clipfactory import credits
from clipfactory.credits import InsufficientCredits, NegativeBalance
from clipfactory.db.models import AppUser, CreditEntry, Video


def make_user(s, name="moi", unlimited=False):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name, unlimited=unlimited)
    s.add(u)
    s.flush()
    return u


def make_video(s, profile, user):
    v = Video(profile_id=profile.id, owner_id=user.id)
    s.add(v)
    s.flush()
    return v


def kinds(s, user):
    return [(e.kind, e.pool, e.delta) for e in s.query(CreditEntry).filter_by(user_id=user.id).order_by(CreditEntry.id)]


def test_minutes_for_bounds():
    assert credits.minutes_for(0) == 1
    assert credits.minutes_for(10) == 1
    assert credits.minutes_for(60.0) == 1
    assert credits.minutes_for(60.001) == 2
    assert credits.minutes_for(59.9999) == 1
    assert credits.minutes_for(3600) == 60
    assert credits.minutes_for(7200.0000001) == 120       # bruit de calcul flottant : pas de minute en trop


def test_reserve_takes_monthly_then_pack(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)
    assert credits.balance(session, u.id) == (0, 85)
    assert kinds(session, u)[-2:] == [("reserve", "monthly", -10), ("reserve", "pack", -15)]


def test_reserve_refuses_when_balance_too_low(session, profile):
    u = make_user(session)
    credits.grant_pack(session, u.id, 5, "cs_1")
    with pytest.raises(InsufficientCredits) as e:
        credits.reserve(session, u, make_video(session, profile, u), 6)
    assert (e.value.needed, e.value.available) == (6, 5)
    assert credits.balance(session, u.id) == (0, 5)


def test_unlimited_account_is_traced_without_debit(session, profile):
    u = make_user(session, unlimited=True)
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 42)
    assert credits.balance(session, u.id) == (0, 0)
    assert kinds(session, u) == [("usage_unlimited", "none", -42)]
    assert credits.refund(session, v, "échec") == 0          # rien à rendre : rien n'a été pris


def test_refund_returns_each_pool_once(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)
    assert credits.refund(session, v, "doublon") == 25
    assert credits.balance(session, u.id) == (10, 100)
    assert credits.refund(session, v, "doublon") == 0         # une seule fois par vidéo
    assert credits.balance(session, u.id) == (10, 100)


def test_refund_after_reset_returns_pack_part_only_once(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)                        # 10 du mois, 15 des packs
    credits.renew(session, u.id, 600, "in_2")                 # remise à zéro entre la réservation et l'échec
    assert credits.refund(session, v, "échec : ingest") == 15  # la part du mois aurait expiré
    assert credits.balance(session, u.id) == (600, 100)
    assert credits.refund(session, v, "échec : ingest") == 0
    assert credits.balance(session, u.id) == (600, 100)


def test_refund_after_reset_with_monthly_only_leaves_marker(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 5)
    credits.renew(session, u.id, 10, "in_2")
    assert credits.refund(session, v, "échec") == 0
    assert credits.refund(session, v, "échec") == 0
    assert [k for k in kinds(session, u) if k[0] == "refund"] == [("refund", "monthly", 0)]   # trace unique


def test_refund_of_video_without_owner_is_noop(session, profile):
    v = Video(profile_id=profile.id)
    session.add(v)
    session.flush()
    assert credits.refund(session, v, "échec") == 0


def test_renew_resets_monthly_and_is_idempotent(session):
    u = make_user(session)
    assert credits.renew(session, u.id, 600, "in_1") is True
    credits.grant_pack(session, u.id, 100, "cs_1")
    assert credits.renew(session, u.id, 600, "in_1") is False      # même facture : ignorée
    assert credits.balance(session, u.id) == (600, 100)
    assert credits.renew(session, u.id, 120, "in_2") is True       # formule inférieure au renouvellement
    assert credits.balance(session, u.id) == (120, 100)
    assert kinds(session, u)[-2:] == [("expire_monthly", "monthly", -600), ("grant_monthly", "monthly", 120)]


def test_upgrade_grants_difference_once(session):
    u = make_user(session)
    credits.renew(session, u.id, 120, "in_1")
    assert credits.upgrade(session, u.id, 120, 2000, "upgrade:evt_1") is True
    assert credits.upgrade(session, u.id, 120, 2000, "upgrade:evt_1") is False
    assert credits.upgrade(session, u.id, 2000, 600, "upgrade:evt_2") is False   # baisse : rien
    assert credits.balance(session, u.id) == (2000, 0)


def test_expire_on_cancellation_keeps_packs(session):
    u = make_user(session)
    credits.renew(session, u.id, 600, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    assert credits.expire(session, u.id, "deleted:sub_1") is True
    assert credits.expire(session, u.id, "deleted:sub_1") is False
    assert credits.balance(session, u.id) == (0, 100)
    assert kinds(session, u)[-1] == ("expire_monthly", "monthly", -600)


def test_grant_pack_is_idempotent(session):
    u = make_user(session)
    assert credits.grant_pack(session, u.id, 500, "cs_1") is True
    assert credits.grant_pack(session, u.id, 500, "cs_1") is False
    assert credits.balance(session, u.id) == (0, 500)


def test_adjust_and_negative_refused(session):
    u = make_user(session)
    credits.adjust(session, u.id, 50, "pack", "geste commercial")
    credits.adjust(session, u.id, -20, "pack", "correction")
    assert credits.balance(session, u.id) == (0, 30)
    with pytest.raises(NegativeBalance):
        credits.adjust(session, u.id, -31, "pack", "trop")
    with pytest.raises(ValueError):
        credits.adjust(session, u.id, 5, "none", "pool interdit")
    assert kinds(session, u)[-1] == ("adjust", "pack", -20)


def test_check_finds_tampered_balance(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 600, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    credits.reserve(session, u, make_video(session, profile, u), 30)
    assert credits.check(session) == []
    credits.lock_balance(session, u.id).pack += 7               # écart volontaire
    session.flush()
    assert credits.check(session) == [{"user_id": u.id, "stored": (570, 107), "ledger": (570, 100)}]


def test_history_is_paginated_newest_first(session):
    u = make_user(session)
    for i in range(25):
        credits.adjust(session, u.id, 1, "pack", f"n{i}")
    rows, more = credits.history(session, u.id, 1)
    assert len(rows) == 20 and more is True and rows[0].note == "n24"
    rows, more = credits.history(session, u.id, 2)
    assert len(rows) == 5 and more is False and rows[-1].note == "n0"


def test_concurrent_reservations_never_exceed_balance(sf, profile):
    with sf() as s:
        u = make_user(s)
        credits.grant_pack(s, u.id, 10, "cs_1")
        va, vb = make_video(s, profile, u), make_video(s, profile, u)
        s.commit()
        uid, a_id, b_id = u.id, va.id, vb.id
    outcome = []

    def other():
        with sf() as b:
            try:
                credits.reserve(b, b.get(AppUser, uid), b.get(Video, b_id), 6)
                b.commit()
                outcome.append("réservé")
            except InsufficientCredits as e:
                b.rollback()
                outcome.append(e.available)

    a = sf()
    t = threading.Thread(target=other)
    try:
        credits.reserve(a, a.get(AppUser, uid), a.get(Video, a_id), 6)   # verrou pris, pas encore validé
        t.start()
        t.join(0.5)
        assert t.is_alive()                 # la seconde session attend le verrou du solde
        a.commit()
    finally:
        a.rollback()                        # échec du test : le verrou ne bloque pas le TRUNCATE du test suivant
        a.close()
        if t.is_alive() or t.ident is not None:
            t.join(5)
    assert outcome == [4]
    with sf() as s:
        assert credits.balance(s, uid) == (0, 4)
        assert credits.check(s) == []
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_credits.py` — attendu : `ModuleNotFoundError: clipfactory.credits`.

- [ ] **Étape 3 : code** — `clipfactory/credits.py` :

```python
"""Crédits : registre en ajout seul (credit_entry) et soldes par compte (credit_balance), tenus dans la même
transaction ; le solde est verrouillé (SELECT … FOR UPDATE) pendant chaque opération.

1 crédit = 1 minute commencée de la plage traitée. Pools : `monthly` (formule, remis à zéro au renouvellement),
`pack` (jamais remis à zéro), `none` (trace d'un compte sans limite, sans effet sur le solde). On consomme d'abord
le mois, puis les packs. Une opération portant une `stripe_ref` déjà vue est ignorée. Aucune fonction ne valide :
l'appelant valide (avec la vidéo créée, l'événement Stripe enregistré…).
"""
import math

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, CreditBalance, CreditEntry, CreditKind, CreditPool, Video


class InsufficientCredits(Exception):
    def __init__(self, needed: int, available: int):
        super().__init__(f"crédits insuffisants : {needed} nécessaires, {available} disponibles")
        self.needed, self.available = needed, available


class NegativeBalance(Exception):
    """Un ajustement rendrait un solde négatif."""


def minutes_for(duration_s: float) -> int:
    """Minutes commencées (au moins 1) ; arrondi au millième pour ignorer le bruit des calculs flottants."""
    return max(1, math.ceil(round(duration_s, 3) / 60))


def lock_balance(s: Session, user_id: int) -> CreditBalance:
    """Solde du compte, verrouillé jusqu'à la fin de la transaction (créé à zéro s'il manque)."""
    s.execute(insert(CreditBalance).values(user_id=user_id, monthly=0, pack=0)
              .on_conflict_do_nothing(index_elements=["user_id"]))
    return s.execute(select(CreditBalance).where(CreditBalance.user_id == user_id).with_for_update()
                     .execution_options(populate_existing=True)).scalar_one()


def balance(s: Session, user_id: int) -> tuple[int, int]:
    row = s.get(CreditBalance, user_id)
    return (row.monthly, row.pack) if row is not None else (0, 0)


def _add(s: Session, user_id: int, delta: int, pool: CreditPool, kind: CreditKind, *, video_id: int | None = None,
         stripe_ref: str | None = None, note: str | None = None) -> CreditEntry:
    entry = CreditEntry(user_id=user_id, delta=delta, pool=pool.value, kind=kind.value, video_id=video_id,
                        stripe_ref=stripe_ref, note=note)
    s.add(entry)
    s.flush()
    return entry


def _seen(s: Session, stripe_ref: str) -> bool:
    return s.scalar(select(CreditEntry.id).where(CreditEntry.stripe_ref == stripe_ref)) is not None


def reserve(s: Session, user: AppUser, video: Video, minutes: int) -> None:
    bal = lock_balance(s, user.id)
    if user.unlimited:
        _add(s, user.id, -minutes, CreditPool.NONE, CreditKind.USAGE_UNLIMITED, video_id=video.id)
        return
    available = bal.monthly + bal.pack
    if available < minutes:
        raise InsufficientCredits(minutes, available)
    from_monthly = min(bal.monthly, minutes)
    from_pack = minutes - from_monthly
    if from_monthly:
        bal.monthly -= from_monthly
        _add(s, user.id, -from_monthly, CreditPool.MONTHLY, CreditKind.RESERVE, video_id=video.id)
    if from_pack:
        bal.pack -= from_pack
        _add(s, user.id, -from_pack, CreditPool.PACK, CreditKind.RESERVE, video_id=video.id)


def refund(s: Session, video: Video, reason: str) -> int:
    """Rend à chaque pool ce que la réservation de la vidéo y a pris, une seule fois. La part du mois n'est pas rendue
    si une remise à zéro a eu lieu depuis la réservation (elle aurait expiré) ; une ligne à 0 marque alors le
    remboursement comme fait."""
    if video.owner_id is None:
        return 0
    bal = lock_balance(s, video.owner_id)   # sérialise deux remboursements de la même vidéo
    if s.scalar(select(CreditEntry.id).where(CreditEntry.video_id == video.id,
                                             CreditEntry.kind == CreditKind.REFUND)) is not None:
        return 0
    reserves = s.scalars(select(CreditEntry).where(CreditEntry.video_id == video.id,
                                                   CreditEntry.kind == CreditKind.RESERVE)).all()
    if not reserves:
        return 0
    first = min(r.id for r in reserves)
    expired = s.scalar(select(CreditEntry.id).where(CreditEntry.user_id == video.owner_id,
                                                    CreditEntry.kind == CreditKind.EXPIRE_MONTHLY,
                                                    CreditEntry.id > first)) is not None
    total = 0
    for pool in (CreditPool.MONTHLY, CreditPool.PACK):
        taken = -sum(r.delta for r in reserves if r.pool == pool)
        if taken <= 0 or (pool is CreditPool.MONTHLY and expired):
            continue
        _add(s, video.owner_id, taken, pool, CreditKind.REFUND, video_id=video.id, note=reason)
        if pool is CreditPool.MONTHLY:
            bal.monthly += taken
        else:
            bal.pack += taken
        total += taken
    if total == 0:
        _add(s, video.owner_id, 0, CreditPool.MONTHLY, CreditKind.REFUND, video_id=video.id,
             note=f"{reason} (crédits du mois expirés)")
    return total


def renew(s: Session, user_id: int, plan_credits: int, stripe_ref: str) -> bool:
    """Renouvellement (ou création) de l'abonnement : le reliquat du mois expire, le quota de la formule est accordé."""
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    _add(s, user_id, -bal.monthly, CreditPool.MONTHLY, CreditKind.EXPIRE_MONTHLY, stripe_ref=f"{stripe_ref}:expire")
    _add(s, user_id, plan_credits, CreditPool.MONTHLY, CreditKind.GRANT_MONTHLY, stripe_ref=stripe_ref)
    bal.monthly = plan_credits
    return True


def upgrade(s: Session, user_id: int, old_credits: int, new_credits: int, stripe_ref: str) -> bool:
    """Passage à une formule supérieure en cours de période : la différence de quota est accordée tout de suite."""
    diff = new_credits - old_credits
    if diff <= 0:
        return False
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    _add(s, user_id, diff, CreditPool.MONTHLY, CreditKind.GRANT_MONTHLY, stripe_ref=stripe_ref,
         note=f"formule supérieure : {old_credits} → {new_credits}")
    bal.monthly += diff
    return True


def grant_pack(s: Session, user_id: int, credits: int, stripe_ref: str) -> bool:
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    _add(s, user_id, credits, CreditPool.PACK, CreditKind.GRANT_PACK, stripe_ref=stripe_ref)
    bal.pack += credits
    return True


def expire(s: Session, user_id: int, stripe_ref: str) -> bool:
    """Fin d'abonnement : plus de renouvellement pour remettre le mois à zéro, son reliquat expire tout de suite
    (les packs restent)."""
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    _add(s, user_id, -bal.monthly, CreditPool.MONTHLY, CreditKind.EXPIRE_MONTHLY, stripe_ref=stripe_ref,
         note="fin de l'abonnement")
    bal.monthly = 0
    return True


def adjust(s: Session, user_id: int, delta: int, pool: str, note: str) -> None:
    """Correction manuelle (ligne `adjust`) ; refusée si le solde du pool deviendrait négatif."""
    if pool not in (CreditPool.MONTHLY, CreditPool.PACK):
        raise ValueError(f"pool invalide : {pool}")
    bal = lock_balance(s, user_id)
    current = bal.monthly if pool == CreditPool.MONTHLY else bal.pack
    if current + delta < 0:
        raise NegativeBalance(f"solde {pool} de {current} : impossible de retirer {-delta}")
    _add(s, user_id, delta, CreditPool(pool), CreditKind.ADJUST, note=note)
    if pool == CreditPool.MONTHLY:
        bal.monthly += delta
    else:
        bal.pack += delta


def check(s: Session) -> list[dict]:
    """Comptes dont le solde diffère de la somme du registre (par pool)."""
    sums: dict[int, list[int]] = {}
    rows = s.execute(select(CreditEntry.user_id, CreditEntry.pool, func.sum(CreditEntry.delta))
                     .where(CreditEntry.pool != CreditPool.NONE).group_by(CreditEntry.user_id, CreditEntry.pool))
    for user_id, pool, total in rows:
        sums.setdefault(user_id, [0, 0])[0 if pool == CreditPool.MONTHLY else 1] = int(total)
    stored = {b.user_id: (b.monthly, b.pack) for b in s.scalars(select(CreditBalance))}
    out = []
    for user_id in sorted(set(sums) | set(stored)):
        ledger = tuple(sums.get(user_id, [0, 0]))
        current = stored.get(user_id, (0, 0))
        if ledger != current:
            out.append({"user_id": user_id, "stored": current, "ledger": ledger})
    return out


def history(s: Session, user_id: int, page: int, per_page: int = 20) -> tuple[list[CreditEntry], bool]:
    """Lignes du registre, les plus récentes d'abord ; `page` commence à 1. Renvoie (lignes, il y en a d'autres)."""
    page = max(1, page)
    rows = s.scalars(select(CreditEntry).where(CreditEntry.user_id == user_id)
                     .order_by(CreditEntry.id.desc()).offset((page - 1) * per_page).limit(per_page + 1)).all()
    return list(rows[:per_page]), len(rows) > per_page
```

- [ ] **Étape 4 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_credits.py` — attendu : tout passe.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/credits.py tests/test_credits.py
git commit -m "feat(credits): registre en ajout seul et soldes verrouillés"
```

---

### Tâche 3 : sélection sans plafond de clips

**Dépend de :** rien (placée après la tâche 2). **Exécution :** séquentielle (étape 3).

**Fichiers :**
- Créer : `prompts/select/v3.md`
- Modifier : `clipfactory/config.py`, `config/profiles/default.yaml`, `config/profiles/storytelling.yaml`,
  `config/profiles/twitch.yaml`, `clipfactory/pipeline/select.py`, `tests/pipeline/test_select.py`,
  `tests/test_config.py`

**Interfaces :**
- Produit : `ProfileRules` sans `max_clips` (une clé `max_clips` encore présente dans `profile.rules` en base est
  ignorée : pydantic ignore les champs inconnus) ; `retain(cands, rules)` garde tous les moments valides sans
  chevauchement (plus de rejet `cap`) ; consigne `select/v3`.

- [ ] **Étape 1 : tests (ils échouent)**

`tests/pipeline/test_select.py` :
1. Remplacer `test_retain_filters_and_caps` par :

```python
def test_retain_keeps_every_good_moment():
    rules = ProfileRules(min_duration_s=20, max_duration_s=90, min_score=7)
    cs = [cand(0, 30, 9), cand(40, 50, 9), cand(60, 100, 6), cand(100, 140, 8, ["sponsor"]),
          cand(150, 190, 8), cand(200, 240, 7.5)] + [cand(300 + 50 * i, 340 + 50 * i, 8) for i in range(12)]
    kept = retain(cs, rules)
    assert len(kept) == 15                           # plus de plafond : 3 + 12 moments au-dessus du seuil
    assert [c.rejection for c in cs[:6]] == [None, "duration", "score", "flag", None, None]
    assert not any(c.rejection == "cap" for c in cs)


def test_old_rules_with_max_clips_are_ignored():
    rules = ProfileRules(**{"min_score": 7, "max_clips": 2})     # ligne profile.rules synchronisée avant D3
    assert not hasattr(rules, "max_clips")
    assert len(retain([cand(0, 30), cand(40, 70), cand(80, 110)], rules)) == 3
```

2. Dans `test_select_creates_moments_and_clips`, remplacer `"select/v2"` par `"select/v3"` et ajouter à la fin :
   `assert "$max_candidates" not in brain.prompts[0] and "au plus" not in brain.prompts[0]`.

`tests/test_config.py` : dans la fixture `cfg`, retirer `"max_clips": 5, ` des règles ; dans `test_load_all`,
remplacer `assert profiles["default"].rules.max_clips == 5` par `assert profiles["default"].rules.min_score == 7`.
Ajouter :

```python
def test_shipped_profiles_have_no_clip_cap():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "config"
    profiles = load_profiles(root, load_templates(root))
    assert profiles and all("max_clips" not in p.rules.model_dump() for p in profiles.values())
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/pipeline/test_select.py tests/test_config.py` — attendu : échecs
(`cap`, `select/v2`, `max_clips` encore présent).

- [ ] **Étape 3 : configuration et profils**

`clipfactory/config.py`, `ProfileRules` : supprimer la ligne `max_clips: int = 8`. Dans les trois fichiers
`config/profiles/*.yaml`, supprimer la ligne `max_clips: …`.

- [ ] **Étape 4 : consigne v3** — `prompts/select/v3.md` (copie de `v2.md` ; seul le paragraphe final change) :

```markdown
Tu es un monteur expert en clips courts viraux (TikTok, YouTube Shorts, Instagram Reels).

Voici la transcription horodatée d'une vidéo, ou d'une partie de vidéo (langue : $language).
Chaque ligne : [début-fin en secondes] texte.

Trouve les moments qui feraient les meilleurs clips autonomes. Un bon moment :
- accroche dès les 3 premières secondes (question, affirmation forte, contre-pied, situation intrigante) ;
- se comprend sans le reste de la vidéo ;
- se termine sur une chute, une réponse ou une réaction ;
- dure entre $min_duration et $max_duration secondes ;
- commence au début d'une phrase et finit à la fin d'une phrase.

$brief
Pour chaque moment, donne :
- start, end : en secondes, repris des horodatages de la transcription ;
- score : de 0 à 10, 10 = très fortes chances de bien performer. Sois exigeant : la plupart des moments valent moins de 7 ;
- hook : la phrase d'accroche telle qu'elle est prononcée ;
- reason : pourquoi ce moment fonctionne, en une phrase ;
- title_idea : un titre court et percutant pour le bandeau du clip, dans la langue de la vidéo ($language), 60 caractères au maximum ;
- flags : "sponsor" si c'est un passage sponsorisé ou publicitaire ; "sensitive" s'il aborde la drogue, une maladie grave, la violence, la sexualité explicite, ou s'il incite à enfreindre la loi. Sinon, liste vide.

Propose tous les moments qui tiennent seuls et respectent ces critères, sans chevauchement important entre eux, du
meilleur au moins bon. Ne te fixe aucun nombre : une longue vidéo peut en contenir beaucoup, une vidéo pauvre aucun.
Note honnêtement chaque moment : seuls ceux qui atteignent le seuil de qualité seront gardés.
S'il n'y a aucun bon moment, renvoie une liste vide.

Transcription :
$transcript
```

- [ ] **Étape 5 : `select.py`**

- `retain` : docstring `"""Applique durée, note et drapeaux, puis garde tous les meilleurs sans chevauchement."""` ;
  dans la boucle finale, supprimer la branche `elif len(selected) >= rules.max_clips: c.rejection = "cap"`.
- `select_moments` : dans `safe_substitute(...)`, supprimer l'argument `max_candidates=rules.max_clips * 2,`.

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/pipeline/test_select.py tests/test_config.py` puis
`grep -rn "max_clips" clipfactory config prompts tests` — attendu : tests verts, aucune occurrence hors
`prompts/select/v1.md`/`v2.md` (anciennes versions gardées pour l'historique).

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/config.py config/profiles prompts/select/v3.md clipfactory/pipeline/select.py \
  tests/pipeline/test_select.py tests/test_config.py
git commit -m "feat(select): tous les bons moments, sans plafond de clips"
```

---
### Tâche 4 : suivi des coûts par tâche (`usage_cost`)

**Dépend de :** tâche 1. **Exécution :** séquentielle (étape 4).

**Fichiers :**
- Créer : `config/costs.yaml`, `clipfactory/costs.py`, `tests/test_costs.py`
- Modifier : `clipfactory/workers/run.py`, `tests/test_worker.py`

**Interfaces :**
- Consomme : `UsageCost`, `Settings.gpu_eur_per_hour` (tâche 1), `BrainCall`, `video_id_of` (`pipeline/graph.py`).
- Produit (`clipfactory.costs`) : `ModelRate`, `Costs(usd_eur: float, brain: dict[str, ModelRate])`,
  `load_costs(config_dir: Path) -> Costs` (fichier absent ou invalide : tarifs vides, avertissement),
  `brain_eur(costs, model, input_tokens, output_tokens) -> float`,
  `record_usage(s, task: Task, duration_ms: int) -> UsageCost` (appelé par le worker dans la transaction qui termine
  la tâche) ; constante `WORKER = "local"` (remplacée en D2).

- [ ] **Étape 1 : tarifs** — `config/costs.yaml` :

```yaml
# Tarifs du cerveau, en dollars par million de jetons (tarifs publics Anthropic au 2026-09-25), convertis en euros
# avec usd_eur (à mettre à jour si le taux bouge). Modèle absent de la liste : coût 0 et avertissement dans le journal.
# Le coût GPU vient du réglage CF_GPU_EUR_PER_HOUR (défaut 0,64 €/h ≈ L4 RunPod, remplacé par le coût réel en D2).
usd_eur: 0.86
brain:
  claude-opus-5-5: {input_usd_per_mtok: 4.0, output_usd_per_mtok: 20.0}
  claude-sonnet-5-5: {input_usd_per_mtok: 2.0, output_usd_per_mtok: 10.0}
  claude-haiku-4-5: {input_usd_per_mtok: 1.0, output_usd_per_mtok: 5.0}
```

- [ ] **Étape 2 : tests (ils échouent)** — `tests/test_costs.py` :

```python
from pathlib import Path

import pytest

from clipfactory import costs
from clipfactory.db.models import AppUser, BrainCall, Clip, Moment, TaskKind, UsageCost, Video
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings


@pytest.fixture
def rates(tmp_path, monkeypatch):
    (tmp_path / "costs.yaml").write_text(
        "usd_eur: 0.5\nbrain:\n  fake-model: {input_usd_per_mtok: 4.0, output_usd_per_mtok: 20.0}\n")
    monkeypatch.setenv("CF_CONFIG_DIR", str(tmp_path))
    get_settings.cache_clear()
    costs.load_costs.cache_clear()
    yield tmp_path
    get_settings.cache_clear()
    costs.load_costs.cache_clear()


def test_shipped_costs_file_is_valid():
    c = costs.load_costs(Path(__file__).resolve().parents[1] / "config")
    assert c.brain["claude-opus-5-5"].input_usd_per_mtok == 4.0
    assert c.brain["claude-opus-5-5"].output_usd_per_mtok == 20.0


def test_missing_or_broken_file_gives_zero_cost(tmp_path, caplog):
    assert costs.load_costs(tmp_path).brain == {}
    (tmp_path / "costs.yaml").write_text("brain: [pas, un, dictionnaire]")
    costs.load_costs.cache_clear()
    assert costs.load_costs(tmp_path).brain == {}
    assert costs.brain_eur(costs.Costs(), "inconnu", 1000, 1000) == 0.0


def test_brain_eur(rates):
    c = costs.load_costs(rates)
    assert costs.brain_eur(c, "fake-model", 1_000_000, 100_000) == pytest.approx((4.0 + 2.0) * 0.5)
    assert costs.brain_eur(c, "fake-model", None, None) == 0.0


def test_gpu_task_gets_gpu_cost_and_owner(session, profile, rates):
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    v = Video(profile_id=profile.id, owner_id=u.id)
    session.add(v)
    session.flush()
    t = enqueue(session, TaskKind.TRANSCRIBE, video_id=v.id)
    row = costs.record_usage(session, t, 3_600_000)              # 1 h de GPU
    assert (row.user_id, row.video_id, row.clip_id, row.kind, row.worker) == (u.id, v.id, None, "transcribe", "local")
    assert row.gpu_eur == pytest.approx(0.64) and row.brain_eur == 0 and row.brain_model is None


def test_clip_task_is_attached_to_its_video(session, video, rates):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
               selected=True, prompt_version="v")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=30)
    session.add(c)
    session.flush()
    row = costs.record_usage(session, enqueue(session, TaskKind.RENDER, clip_id=c.id), 60_000)
    assert (row.video_id, row.clip_id, row.user_id) == (video.id, c.id, None)


def test_brain_task_sums_every_call_and_has_no_gpu_cost(session, video, rates):
    t = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    for tokens in (1_000_000, 500_000):                           # un appel invalide puis sa relance : deux appels payés
        session.add(BrainCall(task_id=t.id, stage="select", backend="fake", model="fake-model", prompt_version="v",
                              duration_ms=5, input_tokens=tokens, output_tokens=0, ok=True))
    session.flush()
    row = costs.record_usage(session, t, 90_000)
    assert row.gpu_eur == 0                                       # étape du worker io : pas de GPU
    assert (row.brain_model, row.brain_input_tokens, row.brain_output_tokens) == ("fake-model", 1_500_000, 0)
    assert row.brain_eur == pytest.approx(1.5 * 4.0 * 0.5)
    assert session.query(UsageCost).count() == 1
```

Dans `tests/test_worker.py`, ajouter :

```python
def test_done_task_records_its_cost(sf, video, tmp_path, monkeypatch):
    from clipfactory import costs
    from clipfactory.db.models import BrainCall, UsageCost
    from clipfactory.settings import get_settings
    (tmp_path / "costs.yaml").write_text("usd_eur: 1\nbrain:\n  m: {input_usd_per_mtok: 1, output_usd_per_mtok: 2}\n")
    monkeypatch.setenv("CF_CONFIG_DIR", str(tmp_path))
    get_settings.cache_clear()
    costs.load_costs.cache_clear()
    tid = setup_task(sf, video, TaskKind.SELECT)

    def brain(s, t):
        s.add(BrainCall(task_id=t.id, stage="select", backend="fake", model="m", prompt_version="v", duration_ms=1,
                        input_tokens=1_000_000, output_tokens=1_000_000, ok=True))

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: brain}, lease_s=60)
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.kind, row.video_id) == (tid, "select", video.id)
        assert row.brain_eur == 3.0 and row.duration_ms >= 0


def test_failed_attempt_records_no_cost(sf, video):
    from clipfactory.db.models import UsageCost
    setup_task(sf, video)

    def boom(s, t):
        raise RuntimeError("x")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: boom}, lease_s=60)
    with sf() as s:
        assert s.query(UsageCost).count() == 0          # tentative réessayée : coût compté à la fin


def test_final_failure_records_cost(sf, video):
    from clipfactory.db.models import BrainCall, UsageCost
    tid = setup_task(sf, video, TaskKind.SELECT)

    def refused(s, t):
        call = BrainCall(task_id=t.id, stage="select", backend="fake", model="m", prompt_version="v",
                         duration_ms=1, input_tokens=10, output_tokens=10, ok=True)
        with sf() as log:                              # le journal du cerveau survit au rollback (comme _log)
            log.add(call)
            log.commit()
        raise PermanentError("réponse invalide deux fois")

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: refused}, lease_s=60)
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.kind, row.brain_input_tokens) == (tid, "select", 10)


def test_cost_error_never_fails_the_task(sf, video, monkeypatch):
    from clipfactory.db.models import UsageCost
    from clipfactory.workers import run as run_mod
    tid = setup_task(sf, video)

    def broken(s, task, duration_ms):
        raise RuntimeError("costs.yaml illisible")

    monkeypatch.setattr(run_mod, "record_usage", broken)
    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: lambda s, t: None}, lease_s=60)
    assert state(sf, tid).state == TaskState.DONE
    with sf() as s:
        assert s.query(UsageCost).count() == 0
        assert [t.kind for t in s.query(Task).filter(Task.state == "pending")] == ["transcribe"]
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_costs.py tests/test_worker.py` — attendu :
`ModuleNotFoundError: clipfactory.costs` puis aucune ligne `usage_cost`.

- [ ] **Étape 4 : code** — `clipfactory/costs.py` :

```python
"""Coût de chaque tâche terminée : durée, GPU estimé (CF_GPU_EUR_PER_HOUR), cerveau (jetons × tarifs de
config/costs.yaml). Une ligne usage_cost par tâche, écrite par le worker dans la transaction qui la termine."""
import logging
from collections import Counter
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, BrainCall, Clip, Task, TaskKind, UsageCost, Video
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)

WORKER = "local"   # machine qui a exécuté la tâche ; RunPod en D2


class ModelRate(BaseModel):
    input_usd_per_mtok: float
    output_usd_per_mtok: float


class Costs(BaseModel):
    usd_eur: float = 0.86
    brain: dict[str, ModelRate] = {}


@lru_cache(maxsize=4)
def load_costs(config_dir: Path) -> Costs:
    path = config_dir / "costs.yaml"
    if not path.exists():
        log.warning("%s absent : coût du cerveau compté à 0", path)
        return Costs()
    try:
        return Costs.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("%s invalide, coût du cerveau compté à 0 : %s", path, e)
        return Costs()


def brain_eur(costs: Costs, model: str | None, input_tokens: int | None, output_tokens: int | None) -> float:
    rate = costs.brain.get(model or "")
    if rate is None:
        if model:
            log.warning("tarif inconnu pour le modèle %s : coût compté à 0", model)
        return 0.0
    usd = ((input_tokens or 0) * rate.input_usd_per_mtok + (output_tokens or 0) * rate.output_usd_per_mtok) / 1e6
    return usd * costs.usd_eur


def record_usage(s: Session, task: Task, duration_ms: int) -> UsageCost:
    settings = get_settings()
    costs = load_costs(settings.config_dir)
    video_id = task.video_id
    if video_id is None and task.clip_id is not None:
        clip = s.get(Clip, task.clip_id)
        video_id = clip.video_id if clip is not None else None
    video = s.get(Video, video_id) if video_id is not None else None
    calls = s.scalars(select(BrainCall).where(BrainCall.task_id == task.id)).all()
    gpu = TaskKind(task.kind) in GPU_KINDS
    row = UsageCost(
        task_id=task.id, user_id=video.owner_id if video is not None else None, video_id=video_id,
        clip_id=task.clip_id, kind=task.kind, duration_ms=duration_ms, worker=WORKER,
        gpu_eur=duration_ms / 3_600_000 * settings.gpu_eur_per_hour if gpu else 0.0,
        brain_model=Counter(c.model for c in calls).most_common(1)[0][0] if calls else None,
        brain_input_tokens=sum(c.input_tokens or 0 for c in calls),
        brain_output_tokens=sum(c.output_tokens or 0 for c in calls),
        brain_eur=sum(brain_eur(costs, c.model, c.input_tokens, c.output_tokens) for c in calls))
    s.add(row)
    s.flush()
    return row
```

Le coût GPU n'est compté que pour les étapes du worker GPU (`GPU_KINDS`) : les étapes io (téléchargement, appels au
cerveau) n'occupent pas de GPU.

- [ ] **Étape 5 : branchement dans le worker** — `clipfactory/workers/run.py` : importer
`from clipfactory.costs import record_usage` et ajouter :

```python
def _safe_usage(s: Session, task: Task, duration_ms: int) -> None:
    """Coût de la tâche ; une erreur ici (tarifs illisibles…) est journalisée sans faire échouer la tâche
    (point de sauvegarde : la transaction de la tâche reste valide)."""
    try:
        with s.begin_nested():
            record_usage(s, task, duration_ms)
    except Exception:
        log.exception("tâche %s : coût non enregistré", task.id)
```

Dans `process_one`, remplacer

```python
                complete(s, task, int((time.monotonic() - t0) * 1000))
                next_tasks(s, task)
```

par

```python
                duration_ms = int((time.monotonic() - t0) * 1000)
                complete(s, task, duration_ms)
                _safe_usage(s, task, duration_ms)
                next_tasks(s, task)
```

Échec définitif : le coût est aussi enregistré (appels au cerveau déjà payés, temps GPU de la dernière tentative).
`_record_failure` prend un paramètre `duration_ms: int` ; dans `process_one`, les deux appels deviennent
`_record_failure(sf, task_id, attempts, …, permanent=…, duration_ms=int((time.monotonic() - t0) * 1000))` ; dans
`_record_failure`, remplacer

```python
        if fail(s, task, error, permanent=permanent):
            on_final_failure(s, task)
```

par

```python
        if fail(s, task, error, permanent=permanent):
            on_final_failure(s, task)
            _safe_usage(s, task, duration_ms)
```

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_costs.py tests/test_worker.py` — attendu : tout passe.

- [ ] **Étape 7 : commit**

```bash
git add config/costs.yaml clipfactory/costs.py clipfactory/workers/run.py tests/test_costs.py tests/test_worker.py
git commit -m "feat(couts): coût GPU et cerveau de chaque tâche"
```

---
### Tâche 5 : Stripe — catalogue, Checkout, portail, webhooks (`clipfactory/billing.py`)

**Dépend de :** tâche 2. **Exécution :** séquentielle (étape 5).

**Fichiers :**
- Créer : `clipfactory/billing.py`, `tests/stripe_fakes.py`, `tests/test_billing.py`

**Interfaces :**
- Consomme : `credits.lock_balance/renew/upgrade/grant_pack` (tâche 2), `Subscription`, `StripeEvent`,
  `CreditEntry`, réglages Stripe (tâche 1).
- Produit (`clipfactory.billing`) :
  - constantes `PLANS = ("decouverte", "clippeur", "pro")`, `PACKS = ("100", "500", "1500")`, `LOOKUP_KEYS`,
    `CACHE_S = 600`, `FOOTER = "TVA non applicable, art. 293 B du CGI"` ;
  - exceptions `BillingUnavailable` (clé absente, Stripe injoignable ou en erreur), `BillingError` (catalogue
    incomplet), `AlreadySubscribed`, `SubscriptionRequired`, `NoCustomer` ;
  - `Price(lookup_key, id, product, credits, amount_cents)` avec `.key` (« clippeur », « 500 ») ;
  - `StripeApi` et l'instance `api` (méthodes `list_prices`, `create_customer`, `create_checkout`,
    `retrieve_checkout`, `create_portal`, `retrieve_subscription`, `portal_configurations`,
    `create_portal_configuration`, `update_portal_configuration`, `cancel_subscription`, toutes renvoyant des
    `dict`/`str` simples ; `retrieve_checkout` renvoie None pour une session inconnue) ;
  - `catalog(now: float | None = None) -> dict[str, Price]` (clé de recherche → prix), `clear_cache()`,
    `plan_credits(plan) -> int`, `plan_of(price: dict | str | None) -> str | None` ;
  - `subscription_of(s, user_id) -> Subscription | None`, `checkout_url(s, user, *, plan=None, pack=None) -> str`
    (valide la ligne `subscription` dès la création du client Stripe), `portal_url(s, user) -> str`,
    `checkout_done(s, user, session_id) -> bool | None` (None : session inconnue ou d'un autre compte),
    `cancel_for_deletion(s, user_id) -> None` (résilie tout de suite l'abonnement en cours, avant la suppression
    d'un compte) ;
  - `construct(payload: bytes, signature: str) -> dict` (lève `stripe.SignatureVerificationError` ou `ValueError`),
    `handle_event(s, event: dict) -> bool` (False : déjà traité ; pas de commit) ;
  - `portal_params() -> dict`, `setup_portal() -> str`, `portal_configuration_id() -> str | None`.
- Produit (`tests/stripe_fakes.py`) : `FakeStripe`, fixture `fake_stripe`, `PRICE`, `WEBHOOK_SECRET`,
  `subscription(...)`, `invoice(...)`, `checkout_session(...)`, `event(...)`, `signed(payload) -> (bytes, str)`.

- [ ] **Étape 1 : faux Stripe** — `tests/stripe_fakes.py` :

```python
"""Faux Stripe pour les tests (aucun réseau) : prix du compte de test, clients, sessions, abonnements, portail ;
événements signés comme le fait Stripe (en-tête Stripe-Signature, HMAC-SHA256)."""
import hashlib
import hmac
import json
import time
import uuid

import pytest

from clipfactory import billing
from clipfactory.settings import get_settings

WEBHOOK_SECRET = "whsec_test"


def _price(key: str, credits: int, cents: int, product: str) -> dict:
    return {"id": f"price_{key}", "object": "price", "lookup_key": key, "product": product, "unit_amount": cents,
            "metadata": {"credits": str(credits)},
            "recurring": {"interval": "month"} if key.startswith("plan_") else None}


PRICES = [_price("plan_decouverte", 120, 900, "prod_decouverte"), _price("plan_clippeur", 600, 2900, "prod_clippeur"),
          _price("plan_pro", 2000, 7900, "prod_pro"), _price("pack_100", 100, 499, "prod_packs"),
          _price("pack_500", 500, 1899, "prod_packs"), _price("pack_1500", 1500, 5499, "prod_packs")]
PRICE = {p["lookup_key"]: p for p in PRICES}


class FakeStripe:
    def __init__(self):
        self.prices = [dict(p) for p in PRICES]
        self.calls: list[tuple] = []
        self.subscriptions: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.configurations: list[dict] = []
        self.customers = 0

    def list_prices(self, lookup_keys):
        self.calls.append(("list_prices",))
        return [p for p in self.prices if p["lookup_key"] in lookup_keys]

    def create_customer(self, email, user_id):
        self.customers += 1
        self.calls.append(("create_customer", email, user_id))
        return f"cus_{self.customers}"

    def create_checkout(self, params):
        sid = f"cs_{len(self.sessions) + 1}"
        self.sessions[sid] = {"id": sid, "invoice": None, **params}
        self.calls.append(("create_checkout", params))
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}"}

    def retrieve_checkout(self, session_id):
        return self.sessions.get(session_id)         # inconnue : None (resource_missing chez Stripe)

    def cancel_subscription(self, subscription_id):
        self.calls.append(("cancel_subscription", subscription_id))

    def create_portal(self, customer, return_url, configuration):
        self.calls.append(("create_portal", customer, return_url, configuration))
        return f"https://billing.stripe.test/{customer}"

    def retrieve_subscription(self, subscription_id):
        return self.subscriptions[subscription_id]

    def portal_configurations(self):
        return self.configurations

    def create_portal_configuration(self, params):
        conf = {"id": f"bpc_{len(self.configurations) + 1}", **params}
        self.configurations.append(conf)
        self.calls.append(("create_portal_configuration", params))
        return conf

    def update_portal_configuration(self, configuration_id, params):
        conf = next(c for c in self.configurations if c["id"] == configuration_id)
        conf.update(params)
        self.calls.append(("update_portal_configuration", configuration_id, params))
        return conf


@pytest.fixture
def fake_stripe(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "api", fake)
    monkeypatch.setenv("CF_STRIPE_SECRET_KEY", "sk_test_faux")
    monkeypatch.setenv("CF_STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    get_settings.cache_clear()
    billing.clear_cache()
    yield fake
    get_settings.cache_clear()
    billing.clear_cache()


def subscription(sub_id="sub_1", customer="cus_1", plan="clippeur", status="active", period_end=1_790_000_000,
                 next_plan=None, cancel=False) -> dict:
    """Abonnement tel que renvoyé par Stripe (période portée par l'élément, comme dans les versions récentes)."""
    sub = {"id": sub_id, "object": "subscription", "customer": customer, "status": status,
           "cancel_at_period_end": cancel, "schedule": None,
           "items": {"data": [{"price": PRICE[f"plan_{plan}"], "current_period_end": period_end}]}}
    if next_plan:   # formule inférieure programmée par le portail : phase suivante d'un échéancier
        sub["schedule"] = {"id": "sub_sched_1", "phases": [
            {"start_date": period_end - 2_592_000, "items": [{"price": PRICE[f"plan_{plan}"]["id"]}]},
            {"start_date": period_end, "items": [{"price": PRICE[f"plan_{next_plan}"]["id"]}]}]}
    return sub


def invoice(invoice_id, reason, sub_id="sub_1", customer="cus_1") -> dict:
    return {"id": invoice_id, "object": "invoice", "customer": customer, "billing_reason": reason,
            "parent": {"type": "subscription_details", "subscription_details": {"subscription": sub_id}}}


def checkout_session(session_id, user_id, lookup_key, mode="payment", paid=True, invoice_id=None) -> dict:
    return {"id": session_id, "object": "checkout.session", "mode": mode,
            "payment_status": "paid" if paid else "unpaid", "invoice": invoice_id,
            "metadata": {"user_id": str(user_id), "lookup_key": lookup_key}}


def event(type_, obj, event_id=None) -> dict:
    return {"id": event_id or f"evt_{uuid.uuid4().hex[:16]}", "object": "event", "type": type_,
            "data": {"object": obj}}


def signed(payload: dict, secret=WEBHOOK_SECRET, timestamp=None) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    ts = int(time.time()) if timestamp is None else timestamp
    digest = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return body, f"t={ts},v1={digest}"
```

- [ ] **Étape 2 : tests (ils échouent)** — `tests/test_billing.py` :

```python
import pytest
import stripe

from clipfactory import billing, credits
from clipfactory.db.models import AppUser, StripeEvent, Subscription
from clipfactory.settings import get_settings
from tests.stripe_fakes import (  # noqa: F401  (fake_stripe est une fixture)
    PRICE, WEBHOOK_SECRET, checkout_session, event, fake_stripe, invoice, signed, subscription,
)


def make_user(s, name="moi", locale="fr"):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name, locale=locale)
    s.add(u)
    s.flush()
    return u


def subscribe(s, fake, user, plan="clippeur", sub_id="sub_1"):
    """Client créé par Checkout, abonnement payé : le webhook invoice.paid (création) arrive."""
    row = Subscription(user_id=user.id, stripe_customer_id=f"cus_{user.id}")
    s.add(row)
    s.flush()
    fake.subscriptions[sub_id] = subscription(sub_id, row.stripe_customer_id, plan)
    assert billing.handle_event(s, event("invoice.paid", invoice(f"in_{sub_id}_1", "subscription_create", sub_id,
                                                                 row.stripe_customer_id)))
    return row


def updated(s, fake, row, **sub):
    fake.subscriptions[row.stripe_subscription_id] = subscription(row.stripe_subscription_id, row.stripe_customer_id,
                                                                  **sub)
    return billing.handle_event(s, event("customer.subscription.updated",
                                         fake.subscriptions[row.stripe_subscription_id]))


def test_catalog_reads_credits_and_caches_ten_minutes(fake_stripe):
    cat = billing.catalog(now=1000.0)
    assert {k: p.credits for k, p in cat.items()} == {"plan_decouverte": 120, "plan_clippeur": 600, "plan_pro": 2000,
                                                      "pack_100": 100, "pack_500": 500, "pack_1500": 1500}
    assert cat["pack_500"].amount_cents == 1899 and cat["plan_pro"].key == "pro" and cat["pack_100"].key == "100"
    billing.catalog(now=1000.0 + 599)
    assert fake_stripe.calls.count(("list_prices",)) == 1
    billing.catalog(now=1000.0 + 601)
    assert fake_stripe.calls.count(("list_prices",)) == 2


def test_catalog_errors(fake_stripe):
    fake_stripe.prices = [p for p in fake_stripe.prices if p["lookup_key"] != "pack_1500"]
    with pytest.raises(billing.BillingError, match="pack_1500"):
        billing.catalog()
    fake_stripe.prices = [dict(p) for p in PRICE.values()]
    fake_stripe.prices[0]["metadata"] = {}
    with pytest.raises(billing.BillingError, match="credits"):
        billing.catalog()


def test_without_secret_key_stripe_is_unavailable(monkeypatch):
    monkeypatch.setenv("CF_STRIPE_SECRET_KEY", "")
    get_settings.cache_clear()
    billing.clear_cache()
    with pytest.raises(billing.BillingUnavailable, match="CF_STRIPE_SECRET_KEY"):
        billing.catalog()
    get_settings.cache_clear()


def test_checkout_plan_creates_customer_once(session, fake_stripe):
    u = make_user(session, locale="en")
    assert billing.checkout_url(session, u, plan="clippeur") == "https://checkout.stripe.test/cs_1"
    billing.checkout_url(session, u, plan="pro")
    assert fake_stripe.customers == 1 and ("create_customer", u.email, u.id) in fake_stripe.calls
    p = fake_stripe.sessions["cs_1"]
    assert p["mode"] == "subscription" and p["customer"] == "cus_1" and p["locale"] == "en"
    assert p["line_items"] == [{"price": "price_plan_clippeur", "quantity": 1}]
    assert p["success_url"] == "http://localhost:3010/en/app/billing/success?session_id={CHECKOUT_SESSION_ID}"
    assert p["cancel_url"] == "http://localhost:3010/en/app/settings?onglet=billing"
    assert p["subscription_data"] == {"metadata": {"user_id": str(u.id)}}
    assert p["metadata"] == {"user_id": str(u.id), "lookup_key": "plan_clippeur"}
    assert session.query(Subscription).one().stripe_customer_id == "cus_1"


def test_plan_and_pack_rules(session, fake_stripe):
    u = make_user(session)
    with pytest.raises(billing.SubscriptionRequired):
        billing.checkout_url(session, u, pack="100")
    row = subscribe(session, fake_stripe, u)
    with pytest.raises(billing.AlreadySubscribed):
        billing.checkout_url(session, u, plan="pro")
    url = billing.checkout_url(session, u, pack="500")
    p = fake_stripe.sessions[url.rsplit("/", 1)[1]]
    assert p["mode"] == "payment" and p["customer"] == f"cus_{u.id}"
    assert p["invoice_creation"] == {"enabled": True, "invoice_data": {"footer": billing.FOOTER}}
    row.status = "past_due"
    with pytest.raises(billing.SubscriptionRequired):
        billing.checkout_url(session, u, pack="100")
    with pytest.raises(billing.AlreadySubscribed):
        billing.checkout_url(session, u, plan="decouverte")


def test_cancel_for_deletion(session, fake_stripe):
    u = make_user(session)
    billing.cancel_for_deletion(session, u.id)                         # pas de client : rien à résilier
    row = subscribe(session, fake_stripe, u)
    billing.cancel_for_deletion(session, u.id)
    assert fake_stripe.calls[-1] == ("cancel_subscription", "sub_1")
    row.status = "canceled"
    calls = len(fake_stripe.calls)
    billing.cancel_for_deletion(session, u.id)
    assert len(fake_stripe.calls) == calls


def test_portal_url(session, fake_stripe):
    u = make_user(session)
    with pytest.raises(billing.NoCustomer):
        billing.portal_url(session, u)
    subscribe(session, fake_stripe, u)
    assert billing.portal_url(session, u) == f"https://billing.stripe.test/cus_{u.id}"
    assert fake_stripe.calls[-1] == ("create_portal", f"cus_{u.id}",
                                     "http://localhost:3010/fr/app/settings?onglet=billing", None)
    conf = billing.setup_portal()
    billing.portal_url(session, u)
    assert fake_stripe.calls[-1][3] == conf


def test_signature_is_verified(fake_stripe):
    evt = event("invoice.paid", invoice("in_1", "subscription_cycle"))
    body, sig = signed(evt)
    assert billing.construct(body, sig)["id"] == evt["id"]
    with pytest.raises(stripe.SignatureVerificationError):
        billing.construct(body, signed(evt, secret="whsec_autre")[1])
    with pytest.raises(stripe.SignatureVerificationError):
        billing.construct(body, signed(evt, timestamp=1)[1])            # trop ancien : rejoué
    with pytest.raises((stripe.SignatureVerificationError, ValueError)):
        billing.construct(body, "pas une signature")


def test_without_webhook_secret_webhooks_are_unavailable(monkeypatch):
    monkeypatch.setenv("CF_STRIPE_WEBHOOK_SECRET", "")
    get_settings.cache_clear()
    body, sig = signed(event("invoice.paid", {}))
    with pytest.raises(billing.BillingUnavailable):
        billing.construct(body, sig)
    get_settings.cache_clear()


def test_subscription_created_grants_monthly_once(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    assert (row.plan, row.status, row.stripe_subscription_id) == ("clippeur", "active", "sub_1")
    assert row.current_period_end.year == 2026 and row.pending_plan is None
    assert credits.balance(session, u.id) == (600, 0)
    replay = event("invoice.paid", invoice("in_sub_1_1", "subscription_create", "sub_1", row.stripe_customer_id),
                   event_id="evt_meme")
    assert billing.handle_event(session, replay) is True                # autre événement, même facture : ignorée
    assert billing.handle_event(session, replay) is False               # même événement : déjà traité
    assert credits.balance(session, u.id) == (600, 0)
    assert session.query(StripeEvent).filter_by(id="evt_meme").count() == 1


def test_renewal_resets_monthly_keeps_packs(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    credits.grant_pack(session, u.id, 100, "cs_x")
    credits.adjust(session, u.id, -50, "monthly", "consommé")
    billing.handle_event(session, event("invoice.paid", invoice("in_2", "subscription_cycle", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (600, 100)


def test_upgrade_invoice_first_grants_once(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    fake_stripe.subscriptions["sub_1"] = subscription("sub_1", row.stripe_customer_id, "pro")
    billing.handle_event(session, event("invoice.paid", invoice("in_up", "subscription_update", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (2000, 0) and row.plan == "pro"
    updated(session, fake_stripe, row, plan="pro")
    assert credits.balance(session, u.id) == (2000, 0)


def test_upgrade_subscription_first_grants_once(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    updated(session, fake_stripe, row, plan="pro")
    assert credits.balance(session, u.id) == (2000, 0)
    billing.handle_event(session, event("invoice.paid", invoice("in_up", "subscription_update", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (2000, 0)


def test_downgrade_is_scheduled_then_applied_at_renewal(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="pro")
    updated(session, fake_stripe, row, plan="pro", next_plan="decouverte")
    assert (row.plan, row.pending_plan) == ("pro", "decouverte")
    assert credits.balance(session, u.id) == (2000, 0)                  # rien ne change avant la fin de période
    updated(session, fake_stripe, row, plan="decouverte", period_end=1_792_592_000)
    assert (row.plan, row.pending_plan) == ("decouverte", None) and credits.balance(session, u.id) == (2000, 0)
    billing.handle_event(session, event("invoice.paid", invoice("in_2", "subscription_cycle", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (120, 0)


def test_cancel_at_period_end_then_deleted_keeps_packs(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    billing.handle_event(session, event("checkout.session.completed", checkout_session("cs_9", u.id, "pack_100")))
    updated(session, fake_stripe, row, plan="clippeur", cancel=True)
    assert row.cancel_at_period_end is True and row.status == "active"
    billing.handle_event(session, event("customer.subscription.deleted",
                                        subscription("sub_1", row.stripe_customer_id, status="canceled")))
    assert row.status == "canceled" and row.cancel_at_period_end is False
    assert credits.balance(session, u.id) == (0, 100)                   # le mois expire, les packs restent
    with pytest.raises(billing.SubscriptionRequired):
        billing.checkout_url(session, u, pack="100")


def test_payment_failed_sets_past_due_without_credits(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    billing.handle_event(session, event("invoice.payment_failed", invoice("in_2", "subscription_cycle", "sub_1",
                                                                          row.stripe_customer_id)))
    assert row.status == "past_due" and credits.balance(session, u.id) == (600, 0)


def test_pack_checkout_completed_grants_once(session, fake_stripe):
    u = make_user(session)
    subscribe(session, fake_stripe, u)
    cs = checkout_session("cs_9", u.id, "pack_500")
    billing.handle_event(session, event("checkout.session.completed", cs))
    billing.handle_event(session, event("checkout.session.completed", cs))   # autre livraison, même session
    billing.handle_event(session, event("checkout.session.completed",
                                        checkout_session("cs_10", u.id, "plan_pro", mode="subscription")))
    billing.handle_event(session, event("checkout.session.completed",
                                        checkout_session("cs_11", u.id, "pack_100", paid=False)))
    assert credits.balance(session, u.id) == (600, 500)


def test_unknown_customer_and_other_events_are_recorded_only(session, fake_stripe):
    assert billing.handle_event(session, event("invoice.paid", invoice("in_1", "subscription_create", "sub_x",
                                                                       "cus_inconnu"))) is True
    assert billing.handle_event(session, event("customer.created", {"id": "cus_2"})) is True
    assert session.query(StripeEvent).count() == 2


def test_setup_portal_creates_then_updates(fake_stripe):
    conf_id = billing.setup_portal()
    conf = fake_stripe.configurations[0]
    f = conf["features"]
    assert f["subscription_update"]["proration_behavior"] == "always_invoice"
    assert f["subscription_update"]["schedule_at_period_end"] == {"conditions": [{"type": "decreasing_item_amount"}]}
    assert f["subscription_update"]["default_allowed_updates"] == ["price"]
    assert sorted(p["product"] for p in f["subscription_update"]["products"]) == \
        ["prod_clippeur", "prod_decouverte", "prod_pro"]
    assert f["subscription_cancel"] == {"enabled": True, "mode": "at_period_end", "proration_behavior": "none"}
    assert f["payment_method_update"] == {"enabled": True} and f["invoice_history"] == {"enabled": True}
    assert conf["metadata"] == {"app": "clipy"}
    assert billing.setup_portal() == conf_id and len(fake_stripe.configurations) == 1
    assert billing.portal_configuration_id() == conf_id


def test_checkout_done(session, fake_stripe):
    u, other = make_user(session), make_user(session, "autre")
    subscribe(session, fake_stripe, u)
    sid = billing.checkout_url(session, u, pack="100").rsplit("/", 1)[1]
    assert billing.checkout_done(session, u, sid) is False
    assert billing.checkout_done(session, other, sid) is None
    assert billing.checkout_done(session, u, "cs_inconnue") is None
    billing.handle_event(session, event("checkout.session.completed", checkout_session(sid, u.id, "pack_100")))
    assert billing.checkout_done(session, u, sid) is True
    fake_stripe.sessions["cs_sub"] = checkout_session("cs_sub", u.id, "plan_clippeur", mode="subscription",
                                                      invoice_id="in_sub_1_1")
    assert billing.checkout_done(session, u, "cs_sub") is True          # facture de création déjà créditée
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_billing.py` — attendu : `ModuleNotFoundError: clipfactory.billing`.

- [ ] **Étape 4 : code** — `clipfactory/billing.py` :

```python
"""Stripe : catalogue des prix (clés de recherche, métadonnée `credits`, cache 10 min), client et sessions
Checkout, portail client, webhooks (signature vérifiée, effet unique) et réglage du portail.

Tout appel à Stripe passe par `api` (StripeApi), que les tests remplacent par un faux : aucun réseau en test.
Les webhooks relisent l'abonnement chez Stripe : l'ordre d'arrivée des événements n'a pas d'importance.
"""
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import stripe
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory import credits
from clipfactory.db.models import AppUser, CreditEntry, StripeEvent, Subscription
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)

PLANS = ("decouverte", "clippeur", "pro")
PACKS = ("100", "500", "1500")
LOOKUP_KEYS = tuple(f"plan_{p}" for p in PLANS) + tuple(f"pack_{p}" for p in PACKS)
CACHE_S = 600
FOOTER = "TVA non applicable, art. 293 B du CGI"
PORTAL_TAG = {"app": "clipy"}
STATUS = {"active": "active", "trialing": "active", "past_due": "past_due", "unpaid": "past_due",
          "canceled": "canceled", "incomplete_expired": "canceled"}   # incomplete : statut inchangé
# Factures qui ouvrent une période (crédits du mois remis à zéro puis accordés). Provisoire : à confirmer à la
# tâche 15 avec une horloge de test Stripe (renouvellement, passage à une formule inférieure programmé) ; si la facture
# d'une transition d'échéancier porte une autre billing_reason, l'ajouter ici avec son test.
RENEWALS = ("subscription_create", "subscription_cycle")


class BillingUnavailable(Exception):
    """Stripe non configuré (clé absente de .env), injoignable ou en erreur."""


class BillingError(Exception):
    """Catalogue Stripe mal réglé : prix ou métadonnée `credits` absents."""


class AlreadySubscribed(Exception):
    pass


class SubscriptionRequired(Exception):
    pass


class NoCustomer(Exception):
    pass


@dataclass(frozen=True)
class Price:
    lookup_key: str
    id: str
    product: str
    credits: int
    amount_cents: int

    @property
    def key(self) -> str:
        return self.lookup_key.split("_", 1)[1]


def _plain(obj):
    """Objet de la bibliothèque stripe → dict/list JSON simples, quelle que soit la version de la bibliothèque."""
    def conv(o):
        to_dict = getattr(o, "to_dict", None)
        if to_dict is None:
            raise TypeError(f"objet non convertible : {type(o).__name__}")
        return to_dict()
    return json.loads(json.dumps(obj, default=conv))


class StripeApi:
    """Seul point de contact avec Stripe ; renvoie des dict simples."""

    def _key(self) -> str:
        key = get_settings().stripe_secret_key
        if not key:
            raise BillingUnavailable("CF_STRIPE_SECRET_KEY absent de .env")
        return key

    def _call(self, fn, *args, **params):
        try:
            return _plain(fn(*args, api_key=self._key(), **params))
        except stripe.StripeError as e:
            raise BillingUnavailable(f"Stripe : {e.user_message or e}") from e

    def list_prices(self, lookup_keys) -> list[dict]:
        return self._call(stripe.Price.list, lookup_keys=list(lookup_keys), active=True, limit=100)["data"]

    def create_customer(self, email: str, user_id: int) -> str:
        params = {"email": email, "metadata": {"user_id": str(user_id)}, "invoice_settings": {"footer": FOOTER}}
        if get_settings().stripe_test_clock:   # essais de renouvellement : client rattaché à une horloge de test
            params["test_clock"] = get_settings().stripe_test_clock
        return self._call(stripe.Customer.create, **params)["id"]

    def create_checkout(self, params: dict) -> dict:
        return self._call(stripe.checkout.Session.create, **params)

    def retrieve_checkout(self, session_id: str) -> dict | None:
        """Session Checkout, ou None si Stripe ne la connaît pas."""
        try:
            return self._call(stripe.checkout.Session.retrieve, session_id)
        except BillingUnavailable as e:
            cause = e.__cause__
            if isinstance(cause, stripe.InvalidRequestError) and getattr(cause, "code", None) == "resource_missing":
                return None
            raise

    def cancel_subscription(self, subscription_id: str) -> None:
        self._call(stripe.Subscription.cancel, subscription_id)

    def create_portal(self, customer: str, return_url: str, configuration: str | None) -> str:
        params = {"customer": customer, "return_url": return_url}
        if configuration:
            params["configuration"] = configuration
        return self._call(stripe.billing_portal.Session.create, **params)["url"]

    def retrieve_subscription(self, subscription_id: str) -> dict:
        return self._call(stripe.Subscription.retrieve, subscription_id, expand=["schedule"])

    def portal_configurations(self) -> list[dict]:
        return self._call(stripe.billing_portal.Configuration.list, active=True, limit=100)["data"]

    def create_portal_configuration(self, params: dict) -> dict:
        return self._call(stripe.billing_portal.Configuration.create, **params)

    def update_portal_configuration(self, configuration_id: str, params: dict) -> dict:
        return self._call(stripe.billing_portal.Configuration.modify, configuration_id, **params)


api = StripeApi()

_lock = threading.Lock()
_catalog: tuple[float, dict[str, Price]] | None = None
_portal: tuple[float, str | None] | None = None


def clear_cache() -> None:
    global _catalog, _portal
    with _lock:
        _catalog = _portal = None


def catalog(now: float | None = None) -> dict[str, Price]:
    """Prix par clé de recherche ; crédits lus dans la métadonnée `credits` (seule source de vérité)."""
    global _catalog
    now = time.monotonic() if now is None else now
    with _lock:
        if _catalog is not None and now - _catalog[0] < CACHE_S:
            return _catalog[1]
    prices: dict[str, Price] = {}
    for p in api.list_prices(LOOKUP_KEYS):
        key = p.get("lookup_key")
        if key not in LOOKUP_KEYS:
            continue
        try:
            n = int((p.get("metadata") or {})["credits"])
        except (KeyError, TypeError, ValueError):
            raise BillingError(f"prix {key} : métadonnée « credits » absente ou invalide") from None
        product = p["product"]["id"] if isinstance(p["product"], dict) else p["product"]
        prices[key] = Price(key, p["id"], product, n, int(p.get("unit_amount") or 0))
    missing = [k for k in LOOKUP_KEYS if k not in prices]
    if missing:
        raise BillingError(f"prix absents dans Stripe : {', '.join(missing)}")
    with _lock:
        _catalog = (now, prices)
    return prices


def plan_credits(plan: str) -> int:
    return catalog()[f"plan_{plan}"].credits


def plan_of(price: dict | str | None) -> str | None:
    """Formule d'un prix (objet prix, ou identifiant de prix)."""
    if isinstance(price, dict):
        lookup = price.get("lookup_key") or ""
        if lookup.startswith("plan_") and lookup[5:] in PLANS:
            return lookup[5:]
        price = price.get("id")
    if not price:
        return None
    return next((p.key for p in catalog().values() if p.id == price and p.lookup_key.startswith("plan_")), None)


# --- compte connecté : Checkout, portail -------------------------------------------------------------------

def subscription_of(s: Session, user_id: int) -> Subscription | None:
    return s.scalar(select(Subscription).where(Subscription.user_id == user_id))


def _locale(user: AppUser) -> str:
    return user.locale if user.locale in ("fr", "en") else "fr"


def _site() -> str:
    return get_settings().site_url.rstrip("/")


def billing_url(user: AppUser) -> str:
    return f"{_site()}/{_locale(user)}/app/settings?onglet=billing"


def ensure_customer(s: Session, user: AppUser) -> Subscription:
    credits.lock_balance(s, user.id)   # verrou par compte : deux clics simultanés ne créent qu'un client
    row = subscription_of(s, user.id)
    if row is None:
        row = Subscription(user_id=user.id, stripe_customer_id=api.create_customer(user.email, user.id))
        s.add(row)
        s.commit()   # le client existe chez Stripe : on le garde même si la création de la session échoue
        row = subscription_of(s, user.id)
    return row


def checkout_url(s: Session, user: AppUser, *, plan: str | None = None, pack: str | None = None) -> str:
    row = subscription_of(s, user.id)
    if plan is not None and row is not None and row.status in ("active", "past_due"):
        raise AlreadySubscribed()
    if pack is not None and (row is None or row.status != "active"):
        raise SubscriptionRequired()
    price = catalog()[f"plan_{plan}" if plan is not None else f"pack_{pack}"]
    row = ensure_customer(s, user)
    loc = _locale(user)
    params = {
        "mode": "subscription" if plan is not None else "payment",
        "customer": row.stripe_customer_id,
        "line_items": [{"price": price.id, "quantity": 1}],
        "client_reference_id": str(user.id),
        "locale": loc,
        "success_url": f"{_site()}/{loc}/app/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": billing_url(user),
        "metadata": {"user_id": str(user.id), "lookup_key": price.lookup_key},
    }
    if plan is not None:
        params["subscription_data"] = {"metadata": {"user_id": str(user.id)}}
    else:
        params["invoice_creation"] = {"enabled": True, "invoice_data": {"footer": FOOTER}}
    return api.create_checkout(params)["url"]


def _find_portal_config() -> str | None:
    return next((c["id"] for c in api.portal_configurations()
                 if (c.get("metadata") or {}).get("app") == PORTAL_TAG["app"]), None)


def portal_configuration_id() -> str | None:
    """Réglage du portail créé par `clip billing portal-setup` (None : réglage par défaut du compte Stripe)."""
    global _portal
    now = time.monotonic()
    with _lock:
        if _portal is not None and now - _portal[0] < CACHE_S:
            return _portal[1]
    found = _find_portal_config()
    with _lock:
        _portal = (now, found)
    return found


def portal_url(s: Session, user: AppUser) -> str:
    row = subscription_of(s, user.id)
    if row is None:
        raise NoCustomer()
    return api.create_portal(row.stripe_customer_id, billing_url(user), portal_configuration_id())


def cancel_for_deletion(s: Session, user_id: int) -> None:
    """Suppression d'un compte : son abonnement en cours est résilié tout de suite chez Stripe (sinon le client
    continuerait d'être prélevé). Lève BillingUnavailable si Stripe ne répond pas : la suppression est refusée."""
    row = subscription_of(s, user_id)
    if row is not None and row.stripe_subscription_id and row.status in ("active", "past_due"):
        api.cancel_subscription(row.stripe_subscription_id)


def checkout_done(s: Session, user: AppUser, session_id: str) -> bool | None:
    """Le webhook de cette session Checkout a-t-il crédité le compte ? None : session d'un autre compte."""
    cs = api.retrieve_checkout(session_id)
    if cs is None or (cs.get("metadata") or {}).get("user_id") != str(user.id):
        return None
    ref = cs.get("id") if cs.get("mode") == "payment" else cs.get("invoice")
    return bool(ref) and s.scalar(select(CreditEntry.id).where(CreditEntry.stripe_ref == ref)) is not None


# --- webhooks -------------------------------------------------------------------------------------------------

def construct(payload: bytes, signature: str) -> dict:
    """Vérifie la signature (secret CF_STRIPE_WEBHOOK_SECRET, tolérance de 5 min) et renvoie l'événement en dict."""
    secret = get_settings().stripe_webhook_secret
    if not secret:
        raise BillingUnavailable("CF_STRIPE_WEBHOOK_SECRET absent de .env")
    stripe.Webhook.construct_event(payload, signature, secret)
    return json.loads(payload)


@dataclass
class SubInfo:
    id: str
    plan: str | None
    status: str | None
    period_end: datetime | None
    pending_plan: str | None
    cancel_at_period_end: bool


def _ts(value) -> datetime | None:
    return datetime.fromtimestamp(value, timezone.utc) if value else None


def sub_info(sub: dict) -> SubInfo:
    item = ((sub.get("items") or {}).get("data") or [{}])[0]
    plan = plan_of(item.get("price"))
    end = item.get("current_period_end") or sub.get("current_period_end")
    pending = None
    schedule = sub.get("schedule")
    if isinstance(schedule, dict) and end:
        for phase in schedule.get("phases") or []:
            if (phase.get("start_date") or 0) >= end and phase.get("items"):
                nxt = plan_of(phase["items"][0].get("price"))
                pending = nxt if nxt != plan else None
                break
    return SubInfo(id=sub["id"], plan=plan, status=STATUS.get(sub.get("status")), period_end=_ts(end),
                   pending_plan=pending, cancel_at_period_end=bool(sub.get("cancel_at_period_end") or sub.get("cancel_at")))


def _row_for(s: Session, customer_id: str | None) -> Subscription | None:
    if not customer_id:
        return None
    row = s.scalar(select(Subscription).where(Subscription.stripe_customer_id == customer_id).with_for_update())
    if row is None:
        log.warning("événement Stripe pour un client inconnu : %s", customer_id)
    return row


def _invoice_subscription(inv: dict) -> str | None:
    details = (inv.get("parent") or {}).get("subscription_details") or {}
    return details.get("subscription") or inv.get("subscription")


def _apply(s: Session, row: Subscription, info: SubInfo, *, upgrade_ref: str | None) -> None:
    """Met la ligne à jour ; un passage à une formule supérieure du même abonnement actif accorde la différence
    (le premier événement qui voit le changement l'accorde, les suivants ne voient plus de changement)."""
    old_plan, was_active = row.plan, row.status == "active"
    same = row.stripe_subscription_id == info.id
    row.stripe_subscription_id = info.id
    row.plan = info.plan or row.plan
    if info.status:
        row.status = info.status
    row.current_period_end = info.period_end
    row.pending_plan = info.pending_plan
    row.cancel_at_period_end = info.cancel_at_period_end
    if upgrade_ref and same and was_active and old_plan and info.plan and info.plan != old_plan:
        credits.upgrade(s, row.user_id, plan_credits(old_plan), plan_credits(info.plan), upgrade_ref)


def _on_checkout_completed(s: Session, event: dict) -> None:
    cs = event["data"]["object"]
    meta = cs.get("metadata") or {}
    if cs.get("mode") != "payment" or cs.get("payment_status") != "paid" \
            or not str(meta.get("lookup_key", "")).startswith("pack_"):
        return
    credits.grant_pack(s, int(meta["user_id"]), catalog()[meta["lookup_key"]].credits, cs["id"])


def _on_invoice_paid(s: Session, event: dict) -> None:
    inv = event["data"]["object"]
    sub_id = _invoice_subscription(inv)
    row = _row_for(s, inv.get("customer")) if sub_id else None
    if row is None:
        return
    info = sub_info(api.retrieve_subscription(sub_id))
    if row.stripe_subscription_id not in (None, info.id) and row.status == "active":
        # deux Checkout d'abonnement ouverts avant le premier webhook : rare, à régler à la main (portail Stripe)
        log.warning("client %s : deuxième abonnement actif %s (déjà %s)", row.stripe_customer_id, info.id,
                    row.stripe_subscription_id)
    renewal = inv.get("billing_reason") in RENEWALS
    _apply(s, row, info, upgrade_ref=None if renewal else f"upgrade:{event['id']}")
    row.status = "active"
    if renewal and info.plan:
        credits.renew(s, row.user_id, plan_credits(info.plan), inv["id"])


def _on_subscription_updated(s: Session, event: dict) -> None:
    sub = event["data"]["object"]
    row = _row_for(s, sub.get("customer"))
    if row is None or (row.stripe_subscription_id not in (None, sub["id"]) and row.status == "active"):
        return   # événement d'un ancien abonnement
    _apply(s, row, sub_info(api.retrieve_subscription(sub["id"])), upgrade_ref=f"upgrade:{event['id']}")


def _on_subscription_deleted(s: Session, event: dict) -> None:
    sub = event["data"]["object"]
    row = _row_for(s, sub.get("customer"))
    if row is None or row.stripe_subscription_id not in (None, sub["id"]):
        return
    row.status, row.pending_plan, row.cancel_at_period_end = "canceled", None, False
    credits.expire(s, row.user_id, f"deleted:{sub['id']}")   # plus de renouvellement : le reliquat du mois expire


def _on_payment_failed(s: Session, event: dict) -> None:
    inv = event["data"]["object"]
    sub_id = _invoice_subscription(inv)
    row = _row_for(s, inv.get("customer")) if sub_id else None
    if row is None or row.stripe_subscription_id not in (None, sub_id):
        return
    row.stripe_subscription_id, row.status = sub_id, "past_due"


HANDLERS = {
    "checkout.session.completed": _on_checkout_completed,
    "invoice.paid": _on_invoice_paid,
    "customer.subscription.updated": _on_subscription_updated,
    "customer.subscription.deleted": _on_subscription_deleted,
    "invoice.payment_failed": _on_payment_failed,
}


def handle_event(s: Session, event: dict) -> bool:
    """Traite l'événement une seule fois (False s'il l'était déjà), dans la transaction de l'appelant."""
    new = s.execute(insert(StripeEvent).values(id=event["id"], type=event["type"])
                    .on_conflict_do_nothing(index_elements=["id"]).returning(StripeEvent.id)).scalar_one_or_none()
    if new is None:
        return False
    handler = HANDLERS.get(event["type"])
    if handler is not None:
        handler(s, event)
    return True


# --- réglage du portail client (clip billing portal-setup) ---------------------------------------------------

def portal_params() -> dict:
    cat = catalog()
    products: dict[str, list[str]] = {}
    for plan in PLANS:
        p = cat[f"plan_{plan}"]
        products.setdefault(p.product, []).append(p.id)
    return {
        "business_profile": {"headline": "Clipy : ton abonnement"},
        "default_return_url": f"{_site()}/fr/app/settings?onglet=billing",
        "metadata": PORTAL_TAG,
        "features": {
            "customer_update": {"enabled": False},
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            # résiliation à la fin de la période payée
            "subscription_cancel": {"enabled": True, "mode": "at_period_end", "proration_behavior": "none"},
            "subscription_update": {
                "enabled": True,
                "default_allowed_updates": ["price"],
                # formule supérieure : immédiate, différence facturée au prorata tout de suite
                "proration_behavior": "always_invoice",
                "products": [{"product": k, "prices": v} for k, v in products.items()],
                # formule inférieure : appliquée à la fin de la période
                "schedule_at_period_end": {"conditions": [{"type": "decreasing_item_amount"}]},
            },
        },
    }


def setup_portal() -> str:
    """Crée ou met à jour le réglage du portail client de Clipy ; renvoie son identifiant."""
    global _portal
    params = portal_params()
    existing = _find_portal_config()
    conf = api.update_portal_configuration(existing, params) if existing else api.create_portal_configuration(params)
    with _lock:
        _portal = None
    return conf["id"]
```

Si la version installée de `stripe` refuse le paramètre `api_key=` sur les méthodes de classe (`stripe.Price.list`,
…), remplacer le corps de `StripeApi._call` par un client `stripe.StripeClient(self._key())` et ses services
équivalents (`client.v1.prices.list(params={...})`, …) en gardant **exactement** les signatures et les `dict`
renvoyés par `StripeApi` : le reste du code et les tests n'en dépendent pas.

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_billing.py` — attendu : tout passe.

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/billing.py tests/stripe_fakes.py tests/test_billing.py
git commit -m "feat(billing): catalogue Stripe, Checkout, portail et webhooks idempotents"
```

---

### Tâche 6 : routes `/billing`, Stripe CLI dans Compose

**Dépend de :** tâches 5 et 8 (les deux modifient `clipfactory/api/app.py`). **Exécution :** séquentielle (étape 8, après la tâche 8).

**Fichiers :**
- Créer : `clipfactory/api/billing.py`, `tests/api/test_billing_api.py`
- Modifier : `clipfactory/api/app.py`, `compose.yaml`, `scripts/test.sh`, `tests/test_script_tests.py`

**Interfaces :**
- Consomme : `clipfactory.billing` (tâche 5), `credits.balance/history` (tâche 2), `tests/stripe_fakes.py`.
- Produit (contrat pour le site) :
  - `GET /billing?page=N` → `{"plan", "status", "current_period_end", "pending_plan", "cancel_at_period_end",
    "unlimited", "balance": {"monthly", "pack", "total"}, "entries": [{"id", "delta", "pool", "kind", "video_id",
    "video_title", "note", "created_at"}], "page", "has_more", "catalog": {"plans": [{"key", "credits",
    "amount_cents"}], "packs": [...]} | null}` (`catalog` nul si Stripe est indisponible) ;
  - `GET /billing/balance` → `{"monthly", "pack", "total", "unlimited"}` ;
  - `POST /billing/checkout {"plan"} | {"pack"}` → `{"url"}` ; 409 `{"code": "already_subscribed"}`, 403
    `{"code": "subscription_required"}`, 503 `{"code": "billing_unavailable"}` ;
  - `POST /billing/portal` → `{"url"}` ; 409 `{"code": "no_customer"}` ; 503 ;
  - `GET /billing/checkout-status?session_id=…` → `{"done": bool}` ; 404 `{"code": "unknown_session"}` (session
    inconnue ou d'un autre compte) ; 503 ;
  - `POST /billing/webhook` → 200 `{"received": true, "duplicate": bool}` ; 400 signature invalide ; 503 sans secret.
  - Service Compose `stripe-cli` (profil `tools`).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/api/test_billing_api.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory import credits
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Subscription, Video
from tests.api.conftest import ORIGIN, login, make_user
from tests.stripe_fakes import checkout_session, event, fake_stripe, invoice, signed, subscription  # noqa: F401


@pytest.fixture
def client(sf):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def subscribed(sf, fake, user_id, plan="clippeur"):
    with sf() as s:
        s.add(Subscription(user_id=user_id, stripe_customer_id=f"cus_{user_id}"))
        s.commit()
    fake.subscriptions["sub_1"] = subscription("sub_1", f"cus_{user_id}", plan)
    return signed(event("invoice.paid", invoice("in_1", "subscription_create", "sub_1", f"cus_{user_id}")))


def test_billing_routes_require_login(client):
    assert client.get("/billing").status_code == 401
    assert client.get("/billing/balance").status_code == 401
    assert client.post("/billing/checkout", json={"plan": "pro"}).status_code == 401


def test_billing_page_data(client, sf, profile, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    with sf() as s:
        for i in range(24):
            credits.adjust(s, u.id, 1, "pack", f"n{i}")
        v = Video(profile_id=profile.id, owner_id=u.id, title="Ma vidéo")
        s.add(v)
        s.flush()
        credits.reserve(s, s.get(AppUser, u.id), v, 3)
        s.commit()
    login(client, "moi@ex.fr")
    d = client.get("/billing").json()
    assert (d["plan"], d["status"], d["unlimited"], d["cancel_at_period_end"]) == (None, None, False, False)
    assert d["balance"] == {"monthly": 0, "pack": 21, "total": 21}
    assert len(d["entries"]) == 20 and d["has_more"] is True and d["page"] == 1
    assert d["entries"][0] == {**d["entries"][0], "kind": "reserve", "delta": -3, "video_title": "Ma vidéo"}
    assert [p["amount_cents"] for p in d["catalog"]["plans"]] == [900, 2900, 7900]
    assert [(p["key"], p["credits"], p["amount_cents"]) for p in d["catalog"]["packs"]] == \
        [("100", 100, 499), ("500", 500, 1899), ("1500", 1500, 5499)]
    d2 = client.get("/billing?page=2").json()
    assert len(d2["entries"]) == 5 and d2["has_more"] is False
    assert client.get("/billing/balance").json() == {"monthly": 0, "pack": 21, "total": 21, "unlimited": False}


def test_billing_without_stripe_still_shows_balances(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    r = client.get("/billing")
    assert r.status_code == 200 and r.json()["catalog"] is None
    r = client.post("/billing/checkout", json={"plan": "pro"})
    assert r.status_code == 503 and r.json()["detail"] == {"code": "billing_unavailable"}


def test_checkout_and_portal_routes(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    assert client.post("/billing/portal").json()["detail"] == {"code": "no_customer"}
    r = client.post("/billing/checkout", json={"plan": "clippeur"})
    assert r.status_code == 200 and r.json() == {"url": "https://checkout.stripe.test/cs_1"}
    with sf() as s:
        assert s.query(Subscription).one().user_id == u.id         # client Stripe gardé (validé)
    assert client.post("/billing/checkout", json={"pack": "100"}).json()["detail"] == {"code": "subscription_required"}
    assert client.post("/billing/checkout", json={"plan": "inconnue"}).status_code == 422
    assert client.post("/billing/checkout", json={}).status_code == 422
    assert client.post("/billing/checkout", json={"plan": "pro", "pack": "100"}).status_code == 422
    assert client.post("/billing/portal").json() == {"url": "https://billing.stripe.test/cus_1"}
    no_origin = TestClient(app)
    no_origin.cookies = client.cookies
    assert no_origin.post("/billing/checkout", json={"plan": "pro"}).status_code == 403


def test_subscriber_gets_409_for_a_plan(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": sig}).status_code == 200
    login(client, "moi@ex.fr")
    r = client.post("/billing/checkout", json={"plan": "pro"})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "already_subscribed"}
    assert client.post("/billing/checkout", json={"pack": "500"}).status_code == 200


def test_webhook_signature_and_replay(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    r = client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    assert r.status_code == 200 and r.json() == {"received": True, "duplicate": False}
    r = client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    assert r.json() == {"received": True, "duplicate": True}
    with sf() as s:
        assert credits.balance(s, u.id) == (600, 0)
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": "t=1,v1=00"}).status_code == 400
    assert client.post("/billing/webhook", content=body).status_code == 400


def test_webhook_without_secret_is_503(client):
    body, sig = signed(event("invoice.paid", {}))
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": sig}).status_code == 503


def test_checkout_status(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    login(client, "moi@ex.fr")
    sid = client.post("/billing/checkout", json={"pack": "100"}).json()["url"].rsplit("/", 1)[1]
    assert client.get(f"/billing/checkout-status?session_id={sid}").json() == {"done": False}
    body, sig = signed(event("checkout.session.completed", checkout_session(sid, u.id, "pack_100")))
    client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    assert client.get(f"/billing/checkout-status?session_id={sid}").json() == {"done": True}
    r = client.get("/billing/checkout-status?session_id=cs_inconnue")
    assert r.status_code == 404 and r.json()["detail"] == {"code": "unknown_session"}
    other = TestClient(app, headers={"Origin": ORIGIN})
    make_user(sf, "autre@ex.fr")
    login(other, "autre@ex.fr")
    r = other.get(f"/billing/checkout-status?session_id={sid}")
    assert r.status_code == 404 and r.json()["detail"] == {"code": "unknown_session"}
```

`tests/test_script_tests.py`, ajouter :

```python
@pytest.mark.parametrize("f", ["clipfactory/credits.py", "clipfactory/billing.py", "clipfactory/urls.py"])
def test_billing_change_runs_access_tests(f):
    assert "pytest -q tests/api" in plan(f)
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/api/test_billing_api.py tests/test_script_tests.py` — attendu : 404 sur
`/billing…`, sélection du script inchangée.

- [ ] **Étape 3 : routes** — `clipfactory/api/billing.py` :

```python
"""Facturation du compte connecté (formule, soldes, historique, Checkout, portail) et webhook Stripe."""
import logging
from typing import Literal

import stripe
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, model_validator
from sqlalchemy import select

from clipfactory import billing, credits
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import Video

log = logging.getLogger(__name__)
router = APIRouter(prefix="/billing")


class CheckoutIn(BaseModel):
    plan: Literal["decouverte", "clippeur", "pro"] | None = None
    pack: Literal["100", "500", "1500"] | None = None

    @model_validator(mode="after")
    def _one(self) -> "CheckoutIn":
        if (self.plan is None) == (self.pack is None):
            raise ValueError("donner soit `plan`, soit `pack`")
        return self


def _unavailable(e: Exception) -> HTTPException:
    log.warning("paiement indisponible : %s", e)
    return HTTPException(503, {"code": "billing_unavailable"})


def _catalog() -> dict | None:
    try:
        cat = billing.catalog()
    except (billing.BillingUnavailable, billing.BillingError) as e:
        log.warning("catalogue Stripe indisponible : %s", e)
        return None

    def item(p: billing.Price) -> dict:
        return {"key": p.key, "credits": p.credits, "amount_cents": p.amount_cents}
    return {"plans": [item(cat[f"plan_{k}"]) for k in billing.PLANS],
            "packs": [item(cat[f"pack_{k}"]) for k in billing.PACKS]}


@router.get("")
def get_billing(request: Request, s: SessionDep, page: int = Query(1, ge=1, le=10_000)) -> dict:
    user = current_user(request, s)
    row = billing.subscription_of(s, user.id)
    monthly, pack = credits.balance(s, user.id)
    rows, more = credits.history(s, user.id, page)
    ids = {r.video_id for r in rows if r.video_id is not None}
    titles = dict(s.execute(select(Video.id, Video.title).where(Video.id.in_(ids))).all()) if ids else {}
    return {
        "plan": row.plan if row else None,
        "status": row.status if row else None,
        "current_period_end": row.current_period_end.isoformat() if row and row.current_period_end else None,
        "pending_plan": row.pending_plan if row else None,
        "cancel_at_period_end": bool(row and row.cancel_at_period_end),
        "unlimited": user.unlimited,
        "balance": {"monthly": monthly, "pack": pack, "total": monthly + pack},
        "entries": [{"id": r.id, "delta": r.delta, "pool": r.pool, "kind": r.kind, "video_id": r.video_id,
                     "video_title": titles.get(r.video_id), "note": r.note, "created_at": r.created_at.isoformat()}
                    for r in rows],
        "page": page,
        "has_more": more,
        "catalog": _catalog(),
    }


@router.get("/balance")
def get_balance(request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    monthly, pack = credits.balance(s, user.id)
    return {"monthly": monthly, "pack": pack, "total": monthly + pack, "unlimited": user.unlimited}


@router.post("/checkout")
def checkout(body: CheckoutIn, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    try:
        url = billing.checkout_url(s, user, plan=body.plan, pack=body.pack)
    except billing.AlreadySubscribed:
        raise HTTPException(409, {"code": "already_subscribed"})
    except billing.SubscriptionRequired:
        raise HTTPException(403, {"code": "subscription_required"})
    except (billing.BillingUnavailable, billing.BillingError) as e:
        s.rollback()
        raise _unavailable(e)
    s.commit()   # client Stripe créé à la première fois
    return {"url": url}


@router.post("/portal")
def portal(request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    try:
        return {"url": billing.portal_url(s, user)}
    except billing.NoCustomer:
        raise HTTPException(409, {"code": "no_customer"})
    except (billing.BillingUnavailable, billing.BillingError) as e:
        raise _unavailable(e)


@router.get("/checkout-status")
def checkout_status(request: Request, s: SessionDep, session_id: str = Query(min_length=1, max_length=255)) -> dict:
    user = current_user(request, s)
    try:
        done = billing.checkout_done(s, user, session_id)
    except (billing.BillingUnavailable, billing.BillingError) as e:
        raise _unavailable(e)
    if done is None:
        raise HTTPException(404, {"code": "unknown_session"})
    return {"done": done}


@router.post("/webhook")
async def webhook(request: Request, s: SessionDep) -> dict:
    payload = await request.body()
    try:
        event = billing.construct(payload, request.headers.get("stripe-signature", ""))
    except billing.BillingUnavailable as e:
        raise _unavailable(e)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(400, "signature invalide")

    def process() -> bool:
        try:
            new = billing.handle_event(s, event)
            s.commit()
            return new
        except Exception:
            s.rollback()   # 500 : Stripe renverra l'événement
            raise

    new = await run_in_threadpool(process)
    return {"received": True, "duplicate": not new}
```

Dans `clipfactory/api/app.py`, avec les autres routeurs : `from clipfactory.api.billing import router as
billing_router  # noqa: E402` et `app.include_router(billing_router)`.

- [ ] **Étape 4 : sélection des tests** — dans `scripts/test.sh`, remplacer la ligne `API_RE=…` par :

```bash
API_RE='^(clipfactory/api/|clipfactory/accounts\.py$|clipfactory/usernames\.py$|clipfactory/credits\.py$|clipfactory/billing\.py$|clipfactory/urls\.py$|clipfactory/db/|clipfactory/migrations/)'
```

- [ ] **Étape 5 : Stripe CLI dans Compose** — dans `compose.yaml`, après le service `lighthouse`, ajouter :

```yaml
  # relais des webhooks Stripe du mode test vers l'API (clé sk_test_… lue dans .env par Compose).
  # Secret de signature à copier une fois dans .env (CF_STRIPE_WEBHOOK_SECRET) :
  #   docker compose --profile tools run --rm stripe-cli listen --print-secret
  # puis : docker compose --profile tools up -d stripe-cli && docker compose up -d api worker-io
  # (ne jamais lire `docker compose logs stripe-cli` : le secret y apparaît)
  stripe-cli:
    image: stripe/stripe-cli:v1.53.0
    profiles: ["tools"]
    environment:
      STRIPE_API_KEY: ${CF_STRIPE_SECRET_KEY:-}
    command: >-
      listen --forward-to http://api:8000/billing/webhook
      --events checkout.session.completed,invoice.paid,invoice.payment_failed,customer.subscription.updated,customer.subscription.deleted
    depends_on: [api]
    restart: unless-stopped
```

Si l'étiquette `v1.53.0` n'est plus téléchargeable, prendre la plus récente `vX.Y.Z` de `stripe/stripe-cli` (jamais
`latest`). Vérifier : `docker compose config --quiet` (aucune erreur).

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/api tests/test_script_tests.py tests/test_billing.py` — attendu : tout
passe.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/api/billing.py clipfactory/api/app.py compose.yaml scripts/test.sh \
  tests/api/test_billing_api.py tests/test_script_tests.py
git commit -m "feat(api): facturation, Checkout, portail et webhook Stripe"
```

---
### Tâche 7 : ingestion — plage, fichiers envoyés, doublons du même compte, remboursements

**Dépend de :** tâche 2. **Exécution :** séquentielle (étape 6).

**Fichiers :**
- Modifier : `clipfactory/pipeline/ingest.py`, `clipfactory/pipeline/graph.py`, `clipfactory/media.py`,
  `tests/helpers.py`, `tests/test_media.py`, `tests/pipeline/test_ingest.py`, `tests/pipeline/test_graph.py`

**Interfaces :**
- Consomme : `credits.refund` (tâche 2), `storage.is_upload_key/upload_meta_key/upload_key` (tâche 1),
  `Video.range_start_s/range_end_s/credits_reserved` (tâche 1), `workspace`, `blobstore` (D1).
- Produit : `ALLOWED_EXTRACTORS = ["default", "-generic"]` (extracteurs yt-dlp permis pour les liens des comptes :
  pas d'extracteur générique, qui ferait lire n'importe quelle adresse interne par le serveur) ;
  `media.probe(path: Path | str)` (accepte une adresse signée ; durée absente ou illisible →
  `subprocess.CalledProcessError`, donc « fichier illisible ») ;
  `download(url, dest_dir, section: tuple[float, float] | None = None)` ;
  `cut(src: Path, dest: Path, section: tuple[float, float] | None) -> None` ;
  `section_of(video) -> tuple[float, float] | None` ; `Video.source_path` peut contenir une clé `uploads/…`
  (fichier envoyé depuis le site) ; `on_final_failure` rembourse quand `ingest` ou `transcribe` échoue
  définitivement ; un doublon (même empreinte, **même compte**) est remboursé. Aide de test :
  `make_test_video(..., gop: int | None = None)`.

- [ ] **Étape 1 : aide de test et `probe`** — dans `tests/helpers.py`, `make_test_video` prend un paramètre
`gop: int | None = None` (après `audio_filter`) et ajoute `*(["-g", str(gop)] if gop else []),` juste avant
`"-c:a", "aac"` dans la commande ffmpeg (une image clé toutes les `gop` images : découpes précises dans les tests).

`tests/test_media.py`, ajouter (imports `json`, `subprocess`, `pytest`, `from clipfactory import media` si absents) :

```python
@pytest.mark.parametrize("fmt", [{}, {"duration": "N/A"}])
def test_probe_without_duration_is_unreadable(monkeypatch, fmt):
    # WebM de MediaRecorder, certains MKV : pas de durée dans l'en-tête
    out = json.dumps({"streams": [{"width": 320, "height": 240, "r_frame_rate": "25/1"}], "format": fmt})
    monkeypatch.setattr(media.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out))
    with pytest.raises(subprocess.CalledProcessError):
        media.probe("http://minio:9000/clipy-test/x.webm")
```

Dans `clipfactory/media.py`, `probe` devient `def probe(path: Path | str) -> VideoInfo:` (le corps fait déjà
`str(path)` ; une adresse signée fonctionne avec ffprobe) et sa dernière instruction est remplacée par :

```python
    try:
        duration = float(data["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        raise subprocess.CalledProcessError(1, "ffprobe", output="durée inconnue") from None
    return VideoInfo(int(stream["width"]), int(stream["height"]), num / den, stream["r_frame_rate"], duration)
```

- [ ] **Étape 2 : tests (ils échouent)**

Dans `tests/pipeline/test_ingest.py`, toutes les fonctions `fake_download(url, dest_dir)` existantes prennent
désormais un troisième paramètre `section=None`. Ajouter (imports en tête si absents :
`from clipfactory import credits`, `from clipfactory.db.models import AppUser`, `from clipfactory.media import probe`,
`from clipfactory.storage import source_key, upload_key, upload_meta_key`,
`from tests.helpers import make_test_video, put_test_video`) :

```python
def owner(session, name="moi"):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name)
    session.add(u)
    session.flush()
    return u


def paid_video(session, profile, user, minutes=1, **fields):
    v = Video(profile_id=profile.id, owner_id=user.id, credits_reserved=minutes, **fields)
    session.add(v)
    session.flush()
    credits.reserve(session, user, v, minutes)
    session.commit()
    return v


def test_download_asks_only_for_the_range(monkeypatch, tmp_path):
    seen = {}

    class FakeYDL:
        def __init__(self, opts):
            seen.clear()
            seen.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            out = make_test_video(tmp_path / "dl.mp4")
            return {"requested_downloads": [{"filepath": str(out)}], "title": "t"}

    monkeypatch.setattr(ingest_mod.yt_dlp, "YoutubeDL", FakeYDL)
    ingest_mod.download("https://x.y/v", tmp_path, (10.0, 70.0))
    ranges = list(seen["download_ranges"]({"duration": 100.0}, None))
    assert ranges[0]["start_time"] == 10.0 and ranges[0]["end_time"] == 70.0
    ingest_mod.download("https://x.y/v", tmp_path)
    assert "download_ranges" not in seen
    assert seen["allowed_extractors"] == ["default", "-generic"]


def test_generic_links_are_refused_without_fetching(tmp_path):
    # extracteur générique exclu : une adresse interne n'est jamais lue par le serveur (pas de réseau ici)
    with pytest.raises(yt_dlp.utils.DownloadError, match="(?i)unsupported url"):
        ingest_mod.download("http://minio:9000/clipy-test/x.mp4", tmp_path)


def test_url_ingest_passes_the_range(monkeypatch, session, profile, data_dir, store):
    calls = []

    def fake_download(url, dest_dir, section=None):
        calls.append(section)
        return make_test_video(dest_dir / "dl.mp4"), {"title": "Vegas"}

    monkeypatch.setattr(ingest_mod, "download", fake_download)
    v = Video(url="https://x.y/v", profile_id=profile.id, range_start_s=10.0, range_end_s=70.0)
    session.add(v)
    session.commit()
    run(session, v)
    assert calls == [(10.0, 70.0)] and store.exists(source_key(v.id))


def test_uploaded_file_is_cut_to_the_range(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    key = upload_key(u.id, "a" * 32 + ".mp4")
    put_test_video(key, tmp_path, seconds=30, gop=25)
    store.put_bytes(upload_meta_key(key), b'{"filename": "talk.mp4", "duration_s": 30}')
    v = paid_video(session, profile, u, source_path=key, range_start_s=5.0, range_end_s=20.0, title="talk")
    run(session, v)
    assert abs(v.duration_s - 15) < 1.1 and v.state != VideoState.FAILED
    assert store.exists(source_key(v.id))
    assert not store.exists(key) and not store.exists(upload_meta_key(key))    # envoi supprimé après l'ingestion


def test_uploaded_mkv_without_range_becomes_mp4_source(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    key = upload_key(u.id, "b" * 32 + ".mkv")
    put_test_video(key, tmp_path, seconds=3)
    v = paid_video(session, profile, u, source_path=key)
    run(session, v)
    local = tmp_path / "check.mp4"
    store.get_file(source_key(v.id), local)
    assert abs(probe(local).duration - 3) < 0.2


def test_unreadable_upload_is_permanent(session, profile, data_dir, store):
    u = owner(session)
    key = upload_key(u.id, "c" * 32 + ".mp4")
    store.put_bytes(key, b"pas une video")
    with pytest.raises(PermanentError, match="illisible"):
        run(session, paid_video(session, profile, u, source_path=key))


def test_missing_upload_is_permanent(session, profile, data_dir, store):
    u = owner(session)
    v = paid_video(session, profile, u, source_path=upload_key(u.id, "d" * 32 + ".mp4"))
    with pytest.raises(PermanentError, match="introuvable"):
        run(session, v)


def test_duplicate_of_same_account_is_refunded(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    credits.grant_pack(session, u.id, 10, "cs_1")
    session.commit()
    local = make_test_video(tmp_path / "same.mp4", seconds=3)
    k1, k2 = upload_key(u.id, "e" * 32 + ".mp4"), upload_key(u.id, "f" * 32 + ".mp4")
    store.put_file(k1, local)
    store.put_file(k2, local)
    a = paid_video(session, profile, u, source_path=k1)
    run(session, a)
    b = paid_video(session, profile, u, source_path=k2)
    run(session, b)
    assert b.state == VideoState.DUPLICATE and b.duplicate_of == a.id
    assert credits.balance(session, u.id) == (0, 9)                             # 10 − 1 − 1 + 1 rendu
    assert not store.exists(k2) and not store.exists(source_key(b.id))


def test_same_file_from_another_account_is_not_a_duplicate(session, profile, data_dir, store, tmp_path):
    u1, u2 = owner(session, "un"), owner(session, "deux")
    credits.grant_pack(session, u1.id, 5, "cs_1")
    credits.grant_pack(session, u2.id, 5, "cs_2")
    session.commit()
    local = make_test_video(tmp_path / "same.mp4", seconds=3)
    k1, k2 = upload_key(u1.id, "1" * 32 + ".mp4"), upload_key(u2.id, "2" * 32 + ".mp4")
    store.put_file(k1, local)
    store.put_file(k2, local)
    a = paid_video(session, profile, u1, source_path=k1)
    run(session, a)
    b = paid_video(session, profile, u2, source_path=k2)
    run(session, b)
    assert b.state != VideoState.DUPLICATE and b.sha256 == a.sha256
    assert credits.balance(session, u2.id) == (0, 4)
```

Dans `tests/pipeline/test_graph.py`, ajouter (imports : `from clipfactory import credits`,
`from clipfactory.db.models import AppUser`) :

```python
def charge(session, video, minutes=2):
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    video.owner_id = u.id
    credits.grant_pack(session, u.id, 10, "cs_1")
    credits.reserve(session, u, video, minutes)
    session.flush()
    return u


@pytest.mark.parametrize("kind", [TaskKind.INGEST, TaskKind.TRANSCRIBE])
def test_final_failure_before_selection_refunds(session, video, kind):
    u = charge(session, video)
    t = enqueue(session, kind, video_id=video.id)
    t.state, t.error = TaskState.FAILED, "boom"
    on_final_failure(session, t)
    assert video.state == VideoState.FAILED and credits.balance(session, u.id) == (0, 10)


def test_final_failure_at_selection_does_not_refund(session, video):
    u = charge(session, video)
    t = enqueue(session, TaskKind.SELECT, video_id=video.id)
    t.state, t.error = TaskState.FAILED, "boom"
    on_final_failure(session, t)
    assert video.state == VideoState.FAILED and credits.balance(session, u.id) == (0, 8)
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/pipeline/test_ingest.py tests/pipeline/test_graph.py` — attendu :
échecs (`download` sans `section`, `source_path` en `uploads/…` traité comme un chemin d'inbox, pas de
remboursement).

- [ ] **Étape 4 : `ingest.py`**

Docstring : `"""Étape ingest : récupère la vidéo — lien (yt-dlp, seulement la plage demandée), fichier envoyé depuis
le site (uploads/…, découpé sans réencodage) ou fichier de data/inbox (administration) —, envoie la source dans le
stockage, la décrit et détecte les doublons parmi les vidéos du même compte (doublon : crédits remboursés)."""`

Imports : `from clipfactory import blobstore, credits` et
`from clipfactory.storage import is_upload_key, source_key, upload_meta_key`.

Remplacer `download` et `ingest`, et ajouter `ALLOWED_EXTRACTORS`, `cut`, `section_of`, `_drop_upload` :

```python
# liens des comptes : extracteurs connus seulement ; le générique lirait n'importe quelle adresse (y compris les
# services internes : api, minio, métadonnées du VPS) et en renverrait le titre
ALLOWED_EXTRACTORS = ["default", "-generic"]


def download(url: str, dest_dir: Path, section: tuple[float, float] | None = None) -> tuple[Path, dict]:
    opts = {"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
            "merge_output_format": "mp4", "outtmpl": str(dest_dir / "dl.%(ext)s"),
            "quiet": True, "noprogress": True, "allowed_extractors": ALLOWED_EXTRACTORS}
    if section is not None:
        # seule la plage est téléchargée (coupe aux images clés : quelques secondes de marge possibles)
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [section])
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    # le conteneur réel peut différer de mp4 (formats de repli) : on prend le fichier effectivement écrit
    downloads = info.get("requested_downloads") or []
    if downloads and downloads[0].get("filepath") and Path(downloads[0]["filepath"]).exists():
        return Path(downloads[0]["filepath"]), info
    found = sorted(dest_dir.glob("dl.*"))
    if not found:
        raise PermanentError("téléchargement terminé mais aucun fichier trouvé")
    return found[0], info


def cut(src: Path, dest: Path, section: tuple[float, float] | None) -> None:
    """Extrait la plage (ou tout) sans réencodage et la remet en MP4 (mov, mkv, webm acceptés en entrée)."""
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if section is not None:
        cmd += ["-ss", f"{section[0]:.3f}", "-to", f"{section[1]:.3f}"]
    cmd += ["-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-avoid_negative_ts", "make_zero",
            "-movflags", "+faststart", str(dest)]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise PermanentError(f"fichier vidéo illisible : {done.stderr.strip()[-500:]}")


def section_of(video: Video) -> tuple[float, float] | None:
    if video.range_start_s is None or video.range_end_s is None:
        return None
    return video.range_start_s, video.range_end_s


def _drop_upload(key: str) -> None:
    blobstore.delete(key)
    blobstore.delete(upload_meta_key(key))


def ingest(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    video.state = VideoState.PROCESSING
    key = source_key(video.id)
    section = section_of(video)
    inbox_file = upload = None
    with workspace(task) as ws:
        if video.url:
            try:
                path, info = download(video.url, ws.dir, section)
            except yt_dlp.utils.DownloadError as e:
                if is_permanent_download_error(str(e)):
                    raise PermanentError(str(e)) from e
                raise
            video.title = info.get("title") or video.title
            video.channel = info.get("channel") or info.get("uploader")
        elif is_upload_key(video.source_path):
            upload = video.source_path
            if blobstore.exists(key):     # reprise : source déjà découpée et envoyée par une tentative précédente
                path = ws.fetch(key)
            else:
                try:
                    src = ws.fetch(upload)
                except blobstore.StorageNotFound:
                    raise PermanentError("fichier envoyé introuvable (supprimé après 24 h ?) : "
                                         "ajoute-le à nouveau") from None
                path = ws.path("source.mp4")
                cut(src, path, section)
        else:
            src = Path(video.source_path)
            inbox = (get_settings().data_dir / "inbox").resolve()
            if src.exists() and src.resolve().is_relative_to(inbox):
                path = inbox_file = src
            elif blobstore.exists(key):   # reprise : la source a déjà été envoyée et l'inbox vidée
                path = ws.fetch(key)
            else:
                raise PermanentError(f"fichier introuvable dans data/inbox : {src}")
            video.title = video.title or src.stem

        digest = sha256_file(path)
        same_owner = Video.owner_id.is_(None) if video.owner_id is None else Video.owner_id == video.owner_id
        original = s.scalar(select(Video).where(Video.sha256 == digest, Video.id != video.id, same_owner))
        if original is not None and original.state == VideoState.FAILED:
            # l'original a échoué : la nouvelle vidéo reprend son empreinte au lieu d'être un doublon
            original.sha256 = None
            s.flush()
            original = None
        if original is not None:
            video.state = VideoState.DUPLICATE
            video.duplicate_of = original.id
            blobstore.delete(key)         # envoyée par une tentative précédente
            if upload is not None:
                _drop_upload(upload)
            credits.refund(s, video, f"doublon de la vidéo {original.id}")
            return
        try:
            info = probe(path)
        except subprocess.CalledProcessError as e:
            raise PermanentError(f"fichier vidéo illisible : {e}") from e
        ws.publish(path, key, "video/mp4")
    video.sha256 = digest
    video.width, video.height = info.width, info.height
    video.fps, video.fps_str, video.duration_s = info.fps, info.fps_str, info.duration
    if inbox_file is not None:
        inbox_file.unlink(missing_ok=True)
    if upload is not None:
        _drop_upload(upload)
```

Garder telles quelles les lignes de la version D1 qui suivraient `video.fps, …` si elles existent (les reporter avant
la suppression de l'inbox).

- [ ] **Étape 5 : remboursement sur échec définitif** — dans `clipfactory/pipeline/graph.py`, importer
`from clipfactory import credits` et, dans `on_final_failure`, branche `elif task.video_id is not None:`, remplacer

```python
        if not regen and video.state not in (VideoState.DONE, *_FINAL_VIDEO_STATES):
            video.state = VideoState.FAILED
            video.error = task.error
```

par

```python
        if not regen and video.state not in (VideoState.DONE, *_FINAL_VIDEO_STATES):
            video.state = VideoState.FAILED
            video.error = task.error
            # échec avant la sélection des moments : crédits rendus ; arrivée à la sélection : jamais
            if TaskKind(task.kind) in (TaskKind.INGEST, TaskKind.TRANSCRIBE):
                credits.refund(s, video, f"échec de l'étape {task.kind}")
```

et compléter la docstring : `… la vidéo échoue (et ses crédits sont rendus si l'échec précède la sélection).`

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_media.py tests/pipeline/test_ingest.py tests/pipeline/test_graph.py tests/test_worker.py`
— attendu : tout passe.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/pipeline/ingest.py clipfactory/pipeline/graph.py clipfactory/media.py tests/helpers.py \
  tests/test_media.py tests/pipeline/test_ingest.py tests/pipeline/test_graph.py
git commit -m "feat(pipeline): plage, fichiers envoyés, doublons par compte et remboursements"
```

---

### Tâche 8 : API d'ajout de vidéo — aperçu d'un lien, envoi en parties, réservation

**Dépend de :** tâches 2 et 7 (`media.probe` et `ALLOWED_EXTRACTORS`). **Exécution :** séquentielle (étape 7).

**Fichiers :**
- Créer : `clipfactory/urls.py`, `clipfactory/api/videos.py`, `tests/api/test_videos.py`
- Modifier : `clipfactory/api/app.py`, `clipfactory/blobstore.py`, `clipfactory/pipeline/cleanup.py`,
  `tests/test_blobstore.py`, `tests/pipeline/test_cleanup.py`

**Interfaces :**
- Consomme : `credits.lock_balance/reserve/minutes_for/InsufficientCredits` (tâche 2), clés des envois (tâche 1),
  `ingest.ALLOWED_EXTRACTORS` et `media.probe(Path | str)` (tâche 7).
- Produit :
  - `clipfactory.urls.normalize_url(url) -> str` (déplacée de `api/app.py`, qui la réimporte) ;
  - `blobstore.multipart_start(key, content_type=None) -> str`, `multipart_put(key, upload_id, number, data)`,
    `multipart_parts(key, upload_id) -> list[dict]`, `multipart_complete(key, upload_id)`,
    `multipart_abort(key, upload_id)`, `list_objects(prefix) -> Iterator[tuple[str, ObjectInfo]]` ;
    `NoSuchUpload` → `StorageNotFound` ;
  - `blobstore.set_expiration(days)` pose aussi une règle « envois en parties abandonnés après 1 jour »
    (`AbortIncompleteMultipartUpload`, préfixe `uploads/`) ;
  - `cleanup.cleanup_uploads(s, now) -> int` (appelé par `cleanup`, `payload["uploads_deleted"]`) ;
  - routes (contrat pour le site) :
    - `POST /me/videos/probe {"url"}` → `{"url", "title", "channel", "duration_s", "thumbnail", "profile"}` ;
      422 `{"code": "bad_url" | "private" | "unavailable" | "playlist" | "no_duration"}` ;
    - `GET /me/profiles` → `["default", …]` ;
    - `POST /me/uploads {"filename", "size"}` → 201 `{"upload_id", "part_size", "parts"}` ; 415
      `{"code": "bad_format"}` ; 413 `{"code": "too_big"}` ;
    - `PUT /me/uploads/{upload_id}/parts/{n}` (corps brut) → 204 ; 400 `{"code": "bad_part"}` ; 404
      `{"code": "unknown_upload"}` ; 409 `{"code": "upload_complete"}` ;
    - `POST /me/uploads/{upload_id}/complete` → `{"upload_id", "filename", "duration_s"}` ; 409
      `{"code": "missing_parts"}` ; 415 `{"code": "unreadable"}` ;
    - `POST /me/videos {"url"} | {"upload_id"}, "profile", "start_s"?, "end_s"?` → 201 `{"id", "state", "title",
      "existing": false, "credits_reserved"}` ou 200 `existing: true` ; 402
      `{"code": "insufficient_credits", "needed", "available"}` ; 422 `{"code": "bad_range" | "bad_profile" | …}` ;
      409 `{"code": "upload_incomplete"}` ; 429 `{"code": "too_many", "message": "Attends la fin d'un traitement"}`.
  - constantes `videos.PART_SIZE = 16 Mio`, `MAX_UPLOAD = 4 Gio`, `MIN_RANGE_S = 10`, `MAX_BUSY = 3`.

- [ ] **Étape 1 : tests du stockage et du nettoyage (ils échouent)**

`tests/test_blobstore.py`, ajouter :

```python
def test_multipart_upload_in_parts(store):
    key = "uploads/1/" + "e" * 32 + ".mp4"
    mp = store.multipart_start(key, "video/mp4")
    a, b = b"a" * (5 * 1024 * 1024), b"b" * 1000          # 5 Mio : taille minimale d'une partie non finale
    store.multipart_put(key, mp, 2, b)
    store.multipart_put(key, mp, 1, a)
    assert [p["PartNumber"] for p in store.multipart_parts(key, mp)] == [1, 2]
    assert not store.exists(key)                         # invisible avant la fin
    store.multipart_complete(key, mp)
    assert store.get_bytes(key) == a + b


def test_multipart_abort_and_list_objects(store):
    key = "uploads/1/" + "f" * 32 + ".mp4"
    mp = store.multipart_start(key)
    store.multipart_put(key, mp, 1, b"x")
    store.multipart_abort(key, mp)
    store.multipart_abort(key, mp)                       # déjà abandonné : sans erreur
    with pytest.raises(store.StorageNotFound):
        store.multipart_parts(key, mp)
    store.put_bytes("uploads/2/a.mp4", b"12345")
    store.put_bytes("uploads/2/a.mp4.json", b"{}")
    found = dict(store.list_objects("uploads/2/"))
    assert set(found) == {"uploads/2/a.mp4", "uploads/2/a.mp4.json"} and found["uploads/2/a.mp4"].size == 5
```

`tests/pipeline/test_cleanup.py`, ajouter (imports : `import json`, `import pytest`,
`from clipfactory.pipeline.cleanup import cleanup_uploads`) :

```python
def test_stale_uploads_are_deleted_unless_used(session, profile, store):
    done = "uploads/1/" + "a" * 32 + ".mp4"
    used = "uploads/1/" + "b" * 32 + ".mp4"
    partial = "uploads/1/" + "c" * 32 + ".mp4"
    for key in (done, used):
        store.put_bytes(key, b"x")
        store.put_bytes(key + ".json", b'{"duration_s": 3}')
    mp = store.multipart_start(partial)
    store.multipart_put(partial, mp, 1, b"p")
    store.put_bytes(partial + ".json", json.dumps({"multipart": mp, "duration_s": None}).encode())
    session.add(Video(profile_id=profile.id, source_path=used))          # vidéo en file : envoi gardé
    session.flush()
    assert cleanup_uploads(session, utcnow()) == 0                       # tout a moins de 24 h
    assert cleanup_uploads(session, utcnow() + timedelta(hours=25)) == 2
    assert not store.exists(done) and not store.exists(done + ".json") and not store.exists(partial + ".json")
    assert store.exists(used) and store.exists(used + ".json")
    with pytest.raises(store.StorageNotFound):
        store.multipart_parts(partial, mp)                               # envoi en parties abandonné


def test_cleanup_reports_deleted_uploads(session, store):
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert task.payload["uploads_deleted"] == 0
```

- [ ] **Étape 2 : tests de l'API (ils échouent)** — `tests/api/test_videos.py` :

```python
import pytest
import yt_dlp
from fastapi.testclient import TestClient

from clipfactory import credits
from clipfactory.api import videos as videos_api
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, CreditEntry, Task, Video
from clipfactory.storage import upload_key, upload_meta_key
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import make_test_video

YT = "https://www.youtube.com/watch?v=abc"
INFO = {"title": "Vegas", "channel": "Sara", "duration": 600.0, "thumbnail": "https://i.ytimg.com/x.jpg"}


@pytest.fixture
def client(sf, profile, store):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    videos_api._PROBES.clear()
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


@pytest.fixture
def links(monkeypatch):
    """Liens connus de yt-dlp simulé : url → infos (ou exception levée)."""
    known, calls = {}, []

    def probe_url(url):
        calls.append(url)
        value = known.get(url, yt_dlp.utils.DownloadError("ERROR: Video unavailable"))
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(videos_api, "probe_url", probe_url)
    return known, calls


def account(sf, client, email="moi@ex.fr", pack=0, unlimited=False):
    u = make_user(sf, email)
    with sf() as s:
        s.get(AppUser, u.id).unlimited = unlimited
        if pack:
            credits.grant_pack(s, u.id, pack, f"cs_{u.id}")
        s.commit()
    login(client, email)
    return u


def upload(client, path, name=None):
    data = path.read_bytes()
    r = client.post("/me/uploads", json={"filename": name or path.name, "size": len(data)})
    assert r.status_code == 201, r.text
    up = r.json()
    for n in range(1, up["parts"] + 1):
        chunk = data[(n - 1) * up["part_size"]:n * up["part_size"]]
        assert client.put(f"/me/uploads/{up['upload_id']}/parts/{n}", content=chunk).status_code == 204
    return up["upload_id"], client.post(f"/me/uploads/{up['upload_id']}/complete")


def test_probe_link(client, sf, links):
    known, _ = links
    known[YT] = INFO
    known["https://www.twitch.tv/videos/1"] = {**INFO, "uploader": "streamer", "channel": None}
    known["https://x.y/prive"] = yt_dlp.utils.DownloadError("ERROR: Private video. Sign in")
    known["https://x.y/liste"] = {"_type": "playlist", "entries": []}
    known["https://x.y/direct"] = {"title": "Live", "is_live": True, "duration": None}
    account(sf, client)
    r = client.post("/me/videos/probe", json={"url": "https://youtu.be/abc"})
    assert r.status_code == 200 and r.json() == {"url": YT, "title": "Vegas", "channel": "Sara", "duration_s": 600.0,
                                                 "thumbnail": INFO["thumbnail"], "profile": "default"}
    r = client.post("/me/videos/probe", json={"url": "https://www.twitch.tv/videos/1"})
    assert r.json()["profile"] == "twitch" and r.json()["channel"] == "streamer"
    for url, code in [("pas un lien", "bad_url"), ("ftp://x.y/v", "bad_url"), ("https://x.y/prive", "private"),
                      ("https://x.y/absent", "unavailable"), ("https://x.y/liste", "playlist"),
                      ("https://x.y/direct", "no_duration")]:
        r = client.post("/me/videos/probe", json={"url": url})
        assert r.status_code == 422 and r.json()["detail"]["code"] == code, url


def test_generic_links_are_unsupported(client, sf):
    # vrai yt-dlp, sans réseau : l'extracteur générique est exclu, une adresse interne n'est jamais lue
    account(sf, client)
    for url in ("http://minio:9000/clipy-test/x.mp4", "http://api:8000/me", "http://169.254.169.254/latest/"):
        r = client.post("/me/videos/probe", json={"url": url})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "unavailable", url


def test_add_video_by_link_reserves_and_queues(client, sf, links):
    known, calls = links
    known[YT] = INFO
    u = account(sf, client, pack=20)
    client.post("/me/videos/probe", json={"url": YT})
    r = client.post("/me/videos", json={"url": "https://youtu.be/abc", "start_s": 60, "end_s": 180.5})
    assert r.status_code == 201, r.text
    assert r.json()["credits_reserved"] == 3 and r.json()["existing"] is False
    assert calls == [YT]                                   # l'ajout réutilise l'aperçu
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.owner_id, v.url, v.title, v.channel) == (u.id, YT, "Vegas", "Sara")
        assert (v.range_start_s, v.range_end_s, v.credits_reserved) == (60, 180.5, 3)
        assert [t.kind for t in s.query(Task).filter_by(video_id=v.id)] == ["ingest"]
        assert credits.balance(s, u.id) == (0, 17)
    again = client.post("/me/videos", json={"url": YT, "start_s": 60, "end_s": 180.5})
    assert again.status_code == 200 and again.json()["existing"] is True and again.json()["id"] == r.json()["id"]
    with sf() as s:
        assert credits.balance(s, u.id) == (0, 17)             # même lien, même plage : aucun débit


def test_same_link_other_range_is_a_new_video(client, sf, links):
    links[0][YT] = INFO
    u = account(sf, client, pack=30)
    first = client.post("/me/videos", json={"url": YT, "start_s": 0, "end_s": 120})
    other = client.post("/me/videos", json={"url": YT, "start_s": 300, "end_s": 420})   # autre passage de la rediff
    assert first.status_code == other.status_code == 201 and other.json()["id"] != first.json()["id"]
    whole = client.post("/me/videos", json={"url": YT})
    whole_again = client.post("/me/videos", json={"url": YT})                           # les deux sans plage
    assert whole.status_code == 201 and whole_again.status_code == 200
    assert whole_again.json()["id"] == whole.json()["id"] and whole_again.json()["existing"] is True
    with sf() as s:
        assert credits.balance(s, u.id) == (0, 30 - 2 - 2 - 10)


def test_whole_video_has_no_range(client, sf, links):
    links[0][YT] = INFO
    account(sf, client, pack=20)
    r = client.post("/me/videos", json={"url": YT, "profile": "default"})
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.range_start_s, v.range_end_s, v.credits_reserved) == (None, None, 10)


def test_range_bounds(client, sf, links):
    known, _ = links
    account(sf, client, pack=100)
    for i in range(6):
        known[f"https://x.y/{i}"] = {**INFO, "duration": 600.0}
    cases = [({"start_s": 0, "end_s": 9.9}, 422), ({"start_s": 50, "end_s": 40}, 422), ({"end_s": 602}, 422),
             ({"start_s": 600, "end_s": 600.5}, 422), ({"start_s": -1}, 422)]
    for i, (rng, status) in enumerate(cases):
        r = client.post("/me/videos", json={"url": f"https://x.y/{i}", **rng})
        assert r.status_code == status, (rng, r.text)
    r = client.post("/me/videos", json={"url": "https://x.y/5", "start_s": 590, "end_s": 600.6})   # durée arrondie
    assert r.status_code == 201 and r.json()["credits_reserved"] == 1
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.range_start_s, v.range_end_s) == (590, 600.0)
    assert client.post("/me/videos", json={"url": YT, "profile": "inconnu"}).json()["detail"]["code"] == "bad_profile"


def test_insufficient_credits_is_402_without_video(client, sf, links):
    links[0][YT] = INFO
    account(sf, client, pack=5)
    r = client.post("/me/videos", json={"url": YT})
    assert r.status_code == 402
    assert r.json()["detail"] == {"code": "insufficient_credits", "needed": 10, "available": 5}
    with sf() as s:
        assert s.query(Video).count() == 0 and s.query(Task).count() == 0


def test_too_many_in_progress(client, sf, profile, links):
    known, _ = links
    known[YT] = INFO
    u = account(sf, client, pack=100)
    with sf() as s:
        s.add_all([Video(profile_id=profile.id, owner_id=u.id, state=st) for st in ("queued", "processing", "queued")])
        s.add(Video(profile_id=profile.id, owner_id=u.id, state="done"))
        s.commit()
    r = client.post("/me/videos", json={"url": YT})
    assert r.status_code == 429 and r.json()["detail"]["message"] == "Attends la fin d'un traitement"
    other = TestClient(app, headers={"Origin": ORIGIN})
    vip = account(sf, other, "vip@ex.fr", unlimited=True)
    with sf() as s:
        s.add_all([Video(profile_id=profile.id, owner_id=vip.id, state="queued") for _ in range(3)])
        s.commit()
    r = other.post("/me/videos", json={"url": YT})
    assert r.status_code == 201                              # compte sans limite : ni plafond ni débit
    with sf() as s:
        e = s.query(CreditEntry).filter_by(user_id=vip.id).one()
        assert (e.kind, e.pool, e.delta) == ("usage_unlimited", "none", -10)


@pytest.mark.video          # envoi réel et ffprobe
def test_upload_flow_then_add(client, sf, tmp_path):
    u = account(sf, client, pack=10)
    upload_id, done = upload(client, make_test_video(tmp_path / "talk.mov", seconds=12))
    assert done.status_code == 200 and done.json()["filename"] == "talk.mov"
    assert abs(done.json()["duration_s"] - 12) < 0.2
    r = client.post("/me/videos", json={"upload_id": upload_id, "end_s": 11})
    assert r.status_code == 201 and r.json()["credits_reserved"] == 1 and r.json()["title"] == "talk"
    with sf() as s:
        assert s.get(Video, r.json()["id"]).source_path == upload_key(u.id, upload_id)


@pytest.mark.video          # envoi réel et ffprobe
def test_same_upload_twice_returns_existing_video(client, sf, tmp_path):
    u = account(sf, client, pack=10)
    upload_id, _ = upload(client, make_test_video(tmp_path / "talk.mp4", seconds=12))
    first = client.post("/me/videos", json={"upload_id": upload_id})
    again = client.post("/me/videos", json={"upload_id": upload_id})
    assert again.status_code == 200 and again.json() == {**first.json(), "existing": True}
    with sf() as s:
        assert credits.balance(s, u.id) == (0, 9)


def test_upload_rejects_bad_parts_and_other_accounts(client, sf, store):
    account(sf, client)
    assert client.post("/me/uploads", json={"filename": "virus.exe", "size": 10}).json()["detail"]["code"] == "bad_format"
    r = client.post("/me/uploads", json={"filename": "film.mkv", "size": 5 * 1024 ** 3})
    assert r.status_code == 413 and r.json()["detail"]["code"] == "too_big"
    up = client.post("/me/uploads", json={"filename": "court.webm", "size": 100}).json()
    assert up["parts"] == 1 and up["part_size"] == videos_api.PART_SIZE
    path = f"/me/uploads/{up['upload_id']}"
    assert client.post(f"{path}/complete").json()["detail"]["code"] == "missing_parts"
    assert client.put(f"{path}/parts/2", content=b"x" * 100).json()["detail"]["code"] == "bad_part"
    assert client.put(f"{path}/parts/1", content=b"x" * 99).json()["detail"]["code"] == "bad_part"
    assert client.put("/me/uploads/zzz.mp4/parts/1", content=b"x").json()["detail"]["code"] == "unknown_upload"
    other = TestClient(app, headers={"Origin": ORIGIN})
    account(sf, other, "autre@ex.fr")
    r = other.put(f"{path}/parts/1", content=b"x" * 100)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_upload"
    r = other.post("/me/videos", json={"upload_id": up["upload_id"]})
    assert r.status_code == 404


@pytest.mark.video          # envoi réel et ffprobe
def test_unreadable_upload_is_415_and_deleted(client, sf, store, tmp_path):
    u = account(sf, client)
    bad = tmp_path / "faux.mp4"
    bad.write_bytes(b"pas une video" * 10)
    upload_id, done = upload(client, bad)
    assert done.status_code == 415 and done.json()["detail"]["code"] == "unreadable"
    key = upload_key(u.id, upload_id)
    assert not store.exists(key) and not store.exists(upload_meta_key(key))


def test_profiles_login_and_origin(client, sf):
    assert client.get("/me/profiles").status_code == 401
    assert client.post("/me/videos", json={"url": YT}).status_code == 401
    account(sf, client)
    assert client.get("/me/profiles").json() == ["default"]
    no_origin = TestClient(app)
    no_origin.cookies = client.cookies
    assert no_origin.post("/me/videos", json={"url": YT}).status_code == 403
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_blobstore.py tests/pipeline/test_cleanup.py tests/api/test_videos.py`
— attendu : `AttributeError` (fonctions multipart absentes), 404 sur les routes.

- [ ] **Étape 4 : `normalize_url` partagée** — créer `clipfactory/urls.py` avec la fonction `normalize_url`
**copiée telle quelle** depuis `clipfactory/api/app.py` (docstring comprise) et ses imports
(`from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit`), plus la docstring de module
`"""Forme normalisée des liens de vidéos (une même vidéo = une seule adresse)."""`. Dans `api/app.py`, supprimer la
fonction et l'import `urllib.parse` devenu inutile, et ajouter
`from clipfactory.urls import normalize_url  # noqa: F401  (utilisée par submit_video, importée par les tests)`.

- [ ] **Étape 5 : stockage** — dans `clipfactory/blobstore.py` :

1. Dans `_errors`, remplacer `if code in ("404", "NoSuchKey", "NotFound") or status == 404:` par
   `if code in ("404", "NoSuchKey", "NotFound", "NoSuchUpload") or status == 404:`.
2. Ajouter après `delete_prefix` :

```python
def list_objects(prefix: str) -> Iterator[tuple[str, ObjectInfo]]:
    with _errors(prefix):
        for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=prefix):
            for obj in page.get("Contents", []):
                yield obj["Key"], ObjectInfo(size=obj["Size"], etag=obj["ETag"].strip('"'),
                                             last_modified=obj["LastModified"])


# Envoi en plusieurs parties (fichiers envoyés depuis le site) : visible seulement après multipart_complete.
def multipart_start(key: str, content_type: str | None = None) -> str:
    with _errors(key):
        return _s3().create_multipart_upload(Bucket=_bucket(), Key=key,
                                             ContentType=_type(key, content_type))["UploadId"]


def multipart_put(key: str, upload_id: str, number: int, data: bytes) -> None:
    with _errors(key):
        _s3().upload_part(Bucket=_bucket(), Key=key, UploadId=upload_id, PartNumber=number, Body=data)


def multipart_parts(key: str, upload_id: str) -> list[dict]:
    parts = []
    with _errors(key):
        for page in _s3().get_paginator("list_parts").paginate(Bucket=_bucket(), Key=key, UploadId=upload_id):
            parts += [{"PartNumber": p["PartNumber"], "ETag": p["ETag"]} for p in page.get("Parts", [])]
    return sorted(parts, key=lambda p: p["PartNumber"])


def multipart_complete(key: str, upload_id: str) -> None:
    parts = multipart_parts(key, upload_id)
    with _errors(key):
        _s3().complete_multipart_upload(Bucket=_bucket(), Key=key, UploadId=upload_id,
                                        MultipartUpload={"Parts": parts})


def multipart_abort(key: str, upload_id: str) -> None:
    try:
        with _errors(key):
            _s3().abort_multipart_upload(Bucket=_bucket(), Key=key, UploadId=upload_id)
    except StorageNotFound:
        pass
```

3. Dans `set_expiration` (D1), ajouter une seconde règle à la liste `Rules` : les envois en parties jamais terminés
   (fiche `.json` perdue, navigateur fermé…) sont abandonnés par le stockage après un jour :

```python
            {"ID": "envois-abandonnes", "Status": "Enabled", "Filter": {"Prefix": "uploads/"},
             "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}},
```

   Si le test D1 de `set_expiration` compare la configuration exacte, y ajouter cette règle.

- [ ] **Étape 6 : nettoyage des envois** — dans `clipfactory/pipeline/cleanup.py`, importer `json`,
`VideoState` (modèles) et ajouter :

```python
UPLOAD_TTL = timedelta(hours=24)


def cleanup_uploads(s: Session, now: datetime) -> int:
    """Envois du site non utilisés depuis 24 h : envoi en parties abandonné, fichier et fiche supprimés. Un envoi
    rattaché à une vidéo pas encore ingérée est gardé."""
    used = set(s.scalars(select(Video.source_path).where(
        Video.source_path.like("uploads/%"), Video.state.in_((VideoState.QUEUED, VideoState.PROCESSING)))))
    objects = dict(blobstore.list_objects("uploads/"))
    deleted = 0
    for key, info in objects.items():
        if info.last_modified >= now - UPLOAD_TTL:
            continue
        if key.endswith(".json"):
            data = key.removesuffix(".json")
            if data in used:
                continue
            try:
                meta = json.loads(blobstore.get_bytes(key))
            except (blobstore.StorageNotFound, ValueError):
                meta = {}
            if meta.get("multipart") and meta.get("duration_s") is None:
                blobstore.multipart_abort(data, meta["multipart"])
            blobstore.delete(data)
            blobstore.delete(key)
            deleted += 1
        elif f"{key}.json" not in objects and key not in used:
            blobstore.delete(key)
            deleted += 1
    return deleted
```

et, à la fin de `cleanup`, après la mise à jour de `task.payload` de D1 :
`task.payload = {**task.payload, "uploads_deleted": cleanup_uploads(s, now)}`.

- [ ] **Étape 7 : routes** — `clipfactory/api/videos.py` :

```python
"""Ajout de vidéo depuis le site : aperçu d'un lien (yt-dlp sans téléchargement), envoi de fichier en parties vers
le stockage, création de la vidéo et réservation des crédits dans la même transaction.

L'envoi passe par le relais /backend de Next.js, qui garde chaque requête en mémoire (210 Mo au plus) : le fichier
part donc en parties de 16 Mio (envoi S3 en plusieurs parties, toutes de même taille sauf la dernière, comme l'exige
R2). La fiche uploads/<compte>/<id>.json garde le nom, la taille, l'envoi en cours et, une fois complet, la durée.
"""
import json
import subprocess
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from clipfactory import blobstore, credits
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import Profile, TaskKind, Video, VideoState
from clipfactory.media import probe
from clipfactory.queue import enqueue
from clipfactory.storage import UPLOAD_EXTS, UPLOAD_ID_RE, put_json, upload_key, upload_meta_key
from clipfactory.pipeline.ingest import ALLOWED_EXTRACTORS
from clipfactory.urls import normalize_url

router = APIRouter()

PART_SIZE = 16 * 1024 * 1024
MAX_UPLOAD = 4 * 1024 ** 3        # bêta : 4 Go
MIN_RANGE_S = 10
MAX_BUSY = 3                      # vidéos en file ou en traitement par compte (sauf compte sans limite)
DURATION_SLACK_S = 1.0            # durée de yt-dlp arrondie : une fin un peu au-delà est ramenée à la durée
PROBE_TTL_S = 1800
CONTENT_TYPES = {"mp4": "video/mp4", "mov": "video/quicktime", "mkv": "video/x-matroska", "webm": "video/webm"}
_PROBES: dict[tuple[int, str], tuple[float, dict]] = {}


def _err(status: int, code: str, **extra) -> HTTPException:
    return HTTPException(status, {"code": code, **extra})


def guess_profile(url: str) -> str:
    host = urlsplit(url).netloc.lower().split(":")[0]
    return "twitch" if host == "twitch.tv" or host.endswith(".twitch.tv") else "default"


def probe_url(url: str) -> dict:
    """Infos d'un lien sans téléchargement (yt-dlp)."""
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            "allowed_extractors": ALLOWED_EXTRACTORS}   # pas d'extracteur générique (adresses internes)
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def _http_url(raw: str) -> str:
    raw = raw.strip()
    if not raw.lower().startswith(("http://", "https://")) or not urlsplit(raw).netloc:
        raise _err(422, "bad_url")
    return normalize_url(raw)


def _probe(user_id: int, url: str) -> dict:
    """Aperçu d'un lien, gardé 30 min par compte : l'ajout qui suit ne relance pas yt-dlp."""
    hit = _PROBES.get((user_id, url))
    if hit is not None and time.monotonic() - hit[0] < PROBE_TTL_S:
        return hit[1]
    try:
        info = probe_url(url)
    except yt_dlp.utils.DownloadError as e:
        raise _err(422, "private" if "private" in str(e).lower() else "unavailable") from e
    if info.get("_type") == "playlist" or info.get("entries") is not None:
        raise _err(422, "playlist")
    if not info.get("duration") or info.get("is_live"):
        raise _err(422, "no_duration")
    out = {"url": url, "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
           "duration_s": float(info["duration"]), "thumbnail": info.get("thumbnail"), "profile": guess_profile(url)}
    _PROBES[(user_id, url)] = (time.monotonic(), out)
    return out


class ProbeIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


@router.post("/me/videos/probe")
def probe_link(body: ProbeIn, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    return _probe(user.id, _http_url(body.url))


@router.get("/me/profiles")
def list_profiles(request: Request, s: SessionDep) -> list[str]:
    current_user(request, s)
    return list(s.scalars(select(Profile.name).order_by(Profile.name)))


# --- envoi de fichier -----------------------------------------------------------------------------------------

class UploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)


def _own_upload(user_id: int, upload_id: str) -> str:
    if not UPLOAD_ID_RE.match(upload_id):
        raise _err(404, "unknown_upload")
    return upload_key(user_id, upload_id)


def _meta(key: str) -> dict:
    try:
        return json.loads(blobstore.get_bytes(upload_meta_key(key)))
    except blobstore.StorageNotFound:
        raise _err(404, "unknown_upload") from None


def _parts(size: int) -> int:
    return max(1, -(-size // PART_SIZE))


@router.post("/me/uploads", status_code=201)
def start_upload(body: UploadIn, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    ext = Path(body.filename).suffix.lower().lstrip(".")
    if ext not in UPLOAD_EXTS:
        raise _err(415, "bad_format")
    if body.size > MAX_UPLOAD:
        raise _err(413, "too_big")
    upload_id = f"{uuid.uuid4().hex}.{ext}"
    key = upload_key(user.id, upload_id)
    multipart = blobstore.multipart_start(key, CONTENT_TYPES[ext])
    put_json(upload_meta_key(key), json.dumps({"filename": Path(body.filename).name, "size": body.size,
                                               "multipart": multipart, "parts": _parts(body.size),
                                               "duration_s": None}))
    return {"upload_id": upload_id, "part_size": PART_SIZE, "parts": _parts(body.size)}


@router.put("/me/uploads/{upload_id}/parts/{number}", status_code=204)
async def upload_part(upload_id: str, number: int, request: Request, s: SessionDep) -> Response:
    user = current_user(request, s)
    key = _own_upload(user.id, upload_id)
    meta = await run_in_threadpool(_meta, key)
    if meta["duration_s"] is not None:
        raise _err(409, "upload_complete")
    if not 1 <= number <= meta["parts"]:
        raise _err(400, "bad_part")
    expected = PART_SIZE if number < meta["parts"] else meta["size"] - PART_SIZE * (meta["parts"] - 1)
    data = await request.body()
    if len(data) != expected:
        raise _err(400, "bad_part")
    await run_in_threadpool(blobstore.multipart_put, key, meta["multipart"], number, data)
    return Response(status_code=204)


@router.post("/me/uploads/{upload_id}/complete")
def complete_upload(upload_id: str, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    key = _own_upload(user.id, upload_id)
    meta = _meta(key)
    if meta["duration_s"] is None:
        if len(blobstore.multipart_parts(key, meta["multipart"])) != meta["parts"]:
            raise _err(409, "missing_parts")
        blobstore.multipart_complete(key, meta["multipart"])
        try:
            meta["duration_s"] = probe(blobstore.signed_url(key, internal=True)).duration
        except subprocess.CalledProcessError:
            blobstore.delete(key)
            blobstore.delete(upload_meta_key(key))
            raise _err(415, "unreadable") from None
        put_json(upload_meta_key(key), json.dumps(meta))
    return {"upload_id": upload_id, "filename": meta["filename"], "duration_s": meta["duration_s"]}


# --- ajout ----------------------------------------------------------------------------------------------------

class AddVideoIn(BaseModel):
    url: str | None = Field(None, max_length=2000)
    upload_id: str | None = Field(None, max_length=64)
    profile: str = Field("default", max_length=100)
    start_s: float | None = Field(None, ge=0)
    end_s: float | None = Field(None, gt=0)

    @model_validator(mode="after")
    def _one_source(self) -> "AddVideoIn":
        self.url = self.url.strip() if self.url and self.url.strip() else None
        if (self.url is None) == (self.upload_id is None):
            raise ValueError("donner soit `url`, soit `upload_id`")
        return self


def _same(column, value):
    return column.is_(None) if value is None else column == value


def _out(v: Video, existing: bool = False) -> dict:
    return {"id": v.id, "state": v.state, "title": v.title, "existing": existing,
            "credits_reserved": v.credits_reserved}


@router.post("/me/videos", status_code=201)
def add_video(body: AddVideoIn, request: Request, response: Response, s: SessionDep) -> dict:
    user = current_user(request, s)
    profile = s.scalar(select(Profile).where(Profile.name == body.profile))
    if profile is None:
        raise _err(422, "bad_profile")
    url = None
    if body.url is not None:
        url = _http_url(body.url)
        info = _probe(user.id, url)    # yt-dlp (parfois lent) avant de prendre le verrou du solde
        source, duration, title, channel = {"url": url}, info["duration_s"], info["title"], info["channel"]
    credits.lock_balance(s, user.id)   # verrou par compte : deux ajouts simultanés passent l'un après l'autre
    if body.upload_id is not None:
        key = _own_upload(user.id, body.upload_id)
        existing = s.scalar(select(Video).where(Video.owner_id == user.id, Video.source_path == key))
        if existing is not None:
            response.status_code = 200
            return _out(existing, existing=True)
        meta = _meta(key)
        if meta["duration_s"] is None:
            raise _err(409, "upload_incomplete")
        source, duration = {"source_path": key}, float(meta["duration_s"])
        title, channel = Path(meta["filename"]).stem, None
    start = body.start_s or 0.0
    if body.end_s is not None and body.end_s > duration + DURATION_SLACK_S:
        raise _err(422, "bad_range")
    end = duration if body.end_s is None else min(body.end_s, duration)
    if start >= end or end - start < MIN_RANGE_S:
        raise _err(422, "bad_range")
    partial = start > 0 or end < duration
    range_start, range_end = (start, end) if partial else (None, None)
    if url is not None:
        # même lien et même plage (ou les deux sans plage) : vidéo existante, sans débit ; autre plage : nouvelle
        # vidéo (plusieurs passages d'une longue rediff)
        existing = s.scalar(select(Video).where(
            Video.owner_id == user.id, Video.url == url, Video.state != VideoState.FAILED,
            _same(Video.range_start_s, range_start), _same(Video.range_end_s, range_end)).order_by(Video.id.desc()))
        if existing is not None:
            response.status_code = 200
            return _out(existing, existing=True)
    minutes = credits.minutes_for(end - start)
    if not user.unlimited:
        busy = s.scalar(select(func.count()).select_from(Video).where(
            Video.owner_id == user.id, Video.state.in_((VideoState.QUEUED, VideoState.PROCESSING))))
        if busy >= MAX_BUSY:
            raise HTTPException(429, {"code": "too_many", "message": "Attends la fin d'un traitement"})
    video = Video(**source, title=title, channel=channel, owner_id=user.id, profile_id=profile.id,
                  range_start_s=range_start, range_end_s=range_end, credits_reserved=minutes)
    s.add(video)
    s.flush()
    try:
        credits.reserve(s, user, video, minutes)
    except credits.InsufficientCredits as e:
        s.rollback()
        raise _err(402, "insufficient_credits", needed=e.needed, available=e.available) from None
    enqueue(s, TaskKind.INGEST, video_id=video.id)
    s.commit()
    return _out(video)
```

Dans `clipfactory/api/app.py`, avec les autres routeurs : `from clipfactory.api.videos import router as
videos_router  # noqa: E402` et `app.include_router(videos_router)`.

- [ ] **Étape 8 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_blobstore.py tests/pipeline/test_cleanup.py tests/api` — attendu :
tout passe (y compris `tests/api/test_api.py`, qui importe toujours `normalize_url` depuis `api.app`).

- [ ] **Étape 9 : commit**

```bash
git add clipfactory/urls.py clipfactory/api/videos.py clipfactory/api/app.py clipfactory/blobstore.py \
  clipfactory/pipeline/cleanup.py tests/api/test_videos.py tests/test_blobstore.py tests/pipeline/test_cleanup.py
git commit -m "feat(api): ajout de vidéo par lien ou fichier, plage et réservation des crédits"
```

---
### Tâche 9 : administration — `clip usage`, `clip credits`, `clip unlimited`, `clip billing portal-setup`

**Dépend de :** tâches 2, 4, 5 et 8. **Exécution :** séquentielle (étape 9).

**Fichiers :**
- Créer : `clipfactory/usage.py`, `tests/test_usage.py`, `tests/api/test_admin_billing.py`
- Modifier : `clipfactory/api/admin.py` (dont `DELETE /admin/users/{email}` : résiliation Stripe),
  `clipfactory/cli.py`, `tests/test_cli.py`

**Interfaces :**
- Consomme : `credits.balance/history/adjust/check/NegativeBalance` (tâche 2), `UsageCost` (tâches 1 et 4),
  `billing.setup_portal/cancel_for_deletion/BillingUnavailable/BillingError` (tâche 5), `tests/stripe_fakes.py`,
  `storage.video_prefix/is_upload_key/
  upload_meta_key`, `blobstore.delete_prefix/delete`.
- Produit :
  - `clipfactory.usage.video_rows(s, user_id, since: date | None = None) -> list[dict]` (clés `video_id`, `title`,
    `created_at`, `state`, `minutes`, `reserved`, `refunded`, `unlimited`, `clips`, `gpu_s`, `gpu_eur`,
    `brain_eur`, `total_eur`), `totals(rows) -> dict`, `account_rows(s, since=None) -> list[dict]` ;
  - routes d'administration (jeton `X-Admin-Token`) : `GET /admin/credits/{email}`, `POST /admin/credits/{email}
    {"delta", "pool", "note"}` (409 si solde négatif), `GET /admin/credits-check`, `PUT
    /admin/users/{email}/unlimited {"unlimited"}`, `GET /admin/usage?email=…&since=AAAA-MM-JJ` ou `?all=true`,
    `DELETE /admin/videos/{video_id}` (fiche, fichiers du stockage et envoi d'origine ; sert aussi aux e2e) ;
  - commandes : `clip usage <email> [--depuis AAAA-MM-JJ]`, `clip usage --tous [--depuis …]`,
    `clip unlimited <email> [--off]`, `clip credits <email> [--ajuster N --note "…" --pool pack|monthly]`,
    `clip credits check`, `clip billing portal-setup` (dans le conteneur api, appelle Stripe directement).

- [ ] **Étape 1 : tests (ils échouent)**

`tests/test_usage.py` :

```python
from datetime import date, timedelta

from clipfactory import credits, usage
from clipfactory.db.models import AppUser, Clip, Moment, UsageCost, Video
from clipfactory.queue import utcnow


def test_video_rows_and_totals(session, profile):
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    credits.grant_pack(session, u.id, 100, "cs_1")
    ok = Video(profile_id=profile.id, owner_id=u.id, title="Bonne", credits_reserved=12)
    bad = Video(profile_id=profile.id, owner_id=u.id, title="Ratée", credits_reserved=5, state="failed")
    old = Video(profile_id=profile.id, owner_id=u.id, title="Ancienne", credits_reserved=1,
                created_at=utcnow() - timedelta(days=40))
    session.add_all([ok, bad, old])
    session.flush()
    credits.reserve(session, u, ok, 12)
    credits.reserve(session, u, bad, 5)
    credits.refund(session, bad, "échec")
    for state in ("to_review", "approved", "auto_rejected"):
        m = Moment(video_id=ok.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
                   selected=True, prompt_version="v")
        session.add(Clip(video_id=ok.id, moment=m, start_s=0, end_s=30, state=state))
    session.add_all([
        UsageCost(video_id=ok.id, user_id=u.id, kind="transcribe", duration_ms=120_000, gpu_eur=0.02, brain_eur=0),
        UsageCost(video_id=ok.id, user_id=u.id, kind="select", duration_ms=60_000, gpu_eur=0, brain_eur=0.15,
                  brain_model="claude-opus-5-5", brain_input_tokens=30_000, brain_output_tokens=2_000)])
    session.flush()
    rows = usage.video_rows(session, u.id, since=date.today() - timedelta(days=7))
    assert [r["title"] for r in rows] == ["Bonne", "Ratée"]
    good = rows[0]
    assert (good["minutes"], good["reserved"], good["refunded"], good["clips"]) == (12, 12, 0, 2)
    assert (good["gpu_s"], good["gpu_eur"], good["brain_eur"], good["total_eur"]) == (120.0, 0.02, 0.15, 0.17)
    assert (rows[1]["reserved"], rows[1]["refunded"]) == (5, 5)
    t = usage.totals(rows)
    assert (t["minutes"], t["reserved"], t["refunded"], t["total_eur"]) == (17, 17, 5, 0.17)
    assert len(usage.video_rows(session, u.id)) == 3                       # sans date : tout
    acc = usage.account_rows(session)
    assert acc == [{"email": "a@ex.fr", "unlimited": False, "videos": 3, **usage.totals(usage.video_rows(session, u.id))}]


def test_unlimited_account_shows_what_it_would_have_paid(session, profile):
    u = AppUser(email="vip@ex.fr", password_hash="x", username="vip", unlimited=True)
    session.add(u)
    session.flush()
    v = Video(profile_id=profile.id, owner_id=u.id, credits_reserved=30)
    session.add(v)
    session.flush()
    credits.reserve(session, u, v, 30)
    row = usage.video_rows(session, u.id)[0]
    assert (row["minutes"], row["reserved"], row["unlimited"]) == (30, 0, 30)
```

`tests/api/test_admin_billing.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory import credits
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, UsageCost, Video
from clipfactory.storage import source_key, upload_key, upload_meta_key
from tests.api.conftest import make_user


@pytest.fixture
def client(sf, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


def test_admin_routes_need_the_token(sf, admin_token):
    make_user(sf, "a@ex.fr")
    anonymous = TestClient(app)
    for method, path in [("GET", "/admin/credits/a@ex.fr"), ("GET", "/admin/credits-check"),
                         ("GET", "/admin/usage?all=true"), ("DELETE", "/admin/videos/1")]:
        assert anonymous.request(method, path).status_code == 403


def test_adjust_and_check(client, sf):
    u = make_user(sf, "a@ex.fr")
    r = client.post("/admin/credits/a@ex.fr", json={"delta": 50, "pool": "pack", "note": "geste"})
    assert r.status_code == 200 and r.json()["balance"] == {"monthly": 0, "pack": 50, "total": 50}
    assert r.json()["entries"][0]["kind"] == "adjust" and r.json()["entries"][0]["note"] == "geste"
    r = client.post("/admin/credits/a@ex.fr", json={"delta": -60, "pool": "pack", "note": "trop"})
    assert r.status_code == 409
    assert client.post("/admin/credits/a@ex.fr", json={"delta": 0, "note": "rien"}).status_code == 422
    assert client.post("/admin/credits/a@ex.fr", json={"delta": 5, "note": ""}).status_code == 422
    assert client.get("/admin/credits/inconnu@ex.fr").status_code == 404
    assert client.get("/admin/credits-check").json() == {"ok": True, "mismatches": []}
    with sf() as s:
        credits.lock_balance(s, u.id).pack = 99
        s.commit()
    check = client.get("/admin/credits-check").json()
    assert check["ok"] is False and check["mismatches"] == [
        {"user_id": u.id, "email": "a@ex.fr", "stored": [0, 99], "ledger": [0, 50]}]


def test_unlimited_toggle(client, sf):
    u = make_user(sf, "a@ex.fr")
    assert client.put("/admin/users/a@ex.fr/unlimited", json={"unlimited": True}).json() == \
        {"email": "a@ex.fr", "unlimited": True}
    with sf() as s:
        assert s.get(AppUser, u.id).unlimited is True
    client.put("/admin/users/a@ex.fr/unlimited", json={"unlimited": False})
    with sf() as s:
        assert s.get(AppUser, u.id).unlimited is False


def test_usage_routes(client, sf, profile):
    u = make_user(sf, "a@ex.fr")
    with sf() as s:
        v = Video(profile_id=profile.id, owner_id=u.id, title="V", credits_reserved=3)
        s.add(v)
        s.flush()
        s.add(UsageCost(video_id=v.id, user_id=u.id, kind="render", duration_ms=60_000, gpu_eur=0.01, brain_eur=0))
        s.commit()
    r = client.get("/admin/usage?email=a@ex.fr&since=2020-01-01").json()
    assert r["email"] == "a@ex.fr" and r["videos"][0]["title"] == "V" and r["totals"]["gpu_eur"] == 0.01
    assert client.get("/admin/usage?all=true").json()["accounts"][0]["videos"] == 1
    assert client.get("/admin/usage").status_code == 422
    assert client.get("/admin/usage?email=a@ex.fr&since=hier").status_code == 422


def test_delete_video_removes_files_and_upload(client, sf, profile, store):
    u = make_user(sf, "a@ex.fr")
    key = upload_key(u.id, "a" * 32 + ".mp4")
    with sf() as s:
        v = Video(profile_id=profile.id, owner_id=u.id, source_path=key)
        s.add(v)
        s.commit()
        vid = v.id
    for k in (source_key(vid), key, upload_meta_key(key)):
        store.put_bytes(k, b"x")
    assert client.delete(f"/admin/videos/{vid}").status_code == 204
    assert not any(store.exists(k) for k in (source_key(vid), key, upload_meta_key(key)))
    with sf() as s:
        assert s.get(Video, vid) is None
    assert client.delete(f"/admin/videos/{vid}").status_code == 404


def test_delete_video_with_clips_and_duplicates(client, sf, profile, store):
    u = make_user(sf, "a@ex.fr")
    with sf() as s:
        original = Video(profile_id=profile.id, owner_id=u.id)
        s.add(original)
        s.flush()
        m = Moment(video_id=original.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
                   selected=True, prompt_version="v")
        s.add(Clip(video_id=original.id, moment=m, start_s=0, end_s=30))
        dup = Video(profile_id=profile.id, owner_id=u.id, state="duplicate", duplicate_of=original.id)
        s.add(dup)
        s.commit()
        vid, dup_id = original.id, dup.id
    assert client.delete(f"/admin/videos/{vid}").status_code == 204
    with sf() as s:
        assert s.get(Video, vid) is None and s.query(Clip).count() == 0 and s.query(Moment).count() == 0
        assert s.get(Video, dup_id).duplicate_of is None                  # le doublon reste, sans original


def test_deleting_an_account_cancels_its_subscription(client, sf, fake_stripe):
    u = make_user(sf, "abonne@ex.fr")
    with sf() as s:
        s.add(Subscription(user_id=u.id, stripe_customer_id="cus_9", stripe_subscription_id="sub_9", plan="pro",
                           status="active"))
        s.commit()
    assert client.delete("/admin/users/abonne@ex.fr").status_code == 204
    assert ("cancel_subscription", "sub_9") in fake_stripe.calls
    with sf() as s:
        assert s.get(AppUser, u.id) is None


def test_account_with_subscription_is_kept_if_stripe_is_down(client, sf):
    u = make_user(sf, "abonne@ex.fr")
    with sf() as s:
        s.add(Subscription(user_id=u.id, stripe_customer_id="cus_9", stripe_subscription_id="sub_9", plan="pro",
                           status="active"))
        s.commit()
    assert client.delete("/admin/users/abonne@ex.fr").status_code == 503      # pas de clé Stripe en test
    with sf() as s:
        assert s.get(AppUser, u.id) is not None
```

Imports de ce fichier de test : ajouter `Clip`, `Moment`, `Subscription` aux modèles importés et
`from tests.stripe_fakes import fake_stripe  # noqa: F401`.

`tests/test_cli.py`, ajouter :

```python
@pytest.fixture
def admin_api(monkeypatch):
    calls = []
    row = {"video_id": 4, "title": "Vegas", "created_at": "2026-10-03T10:00:00+00:00", "state": "done", "minutes": 12,
           "reserved": 12, "refunded": 0, "unlimited": 0, "clips": 5, "gpu_s": 750.0, "gpu_eur": 0.13,
           "brain_eur": 0.21, "total_eur": 0.34}
    totals = {k: row[k] for k in ("minutes", "reserved", "refunded", "unlimited", "clips", "gpu_s", "gpu_eur",
                                  "brain_eur", "total_eur")}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params),
                      json.loads(request.content or b"null")))
        path = request.url.path
        if path == "/admin/usage" and request.url.params.get("all") == "true":
            return httpx.Response(200, json={"accounts": [{"email": "a@b.fr", "unlimited": True, "videos": 1,
                                                           **totals}]})
        if path == "/admin/usage":
            return httpx.Response(200, json={"email": "a@b.fr", "videos": [row], "totals": totals})
        if path.endswith("/unlimited"):
            return httpx.Response(200, json={"email": "a@b.fr", "unlimited": json.loads(request.content)["unlimited"]})
        if path == "/admin/credits-check":
            return httpx.Response(200, json={"ok": False, "mismatches": [
                {"user_id": 3, "email": "a@b.fr", "stored": [0, 99], "ledger": [0, 50]}]})
        if path.startswith("/admin/credits/"):
            return httpx.Response(200, json={"email": "a@b.fr", "unlimited": False,
                                             "balance": {"monthly": 120, "pack": 50, "total": 170},
                                             "entries": [{"id": 1, "delta": 50, "pool": "pack", "kind": "adjust",
                                                          "video_id": None, "note": "geste",
                                                          "created_at": "2026-10-03T10:00:00+00:00"}]})
        return httpx.Response(404, json={"detail": "?"})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    return calls


def test_usage_per_video(admin_api):
    r = runner.invoke(cli.app, ["usage", "a@b.fr", "--depuis", "2026-10-01"])
    assert r.exit_code == 0 and "Vegas" in r.output and "0.34" in r.output and "total" in r.output
    assert admin_api[0][2] == {"email": "a@b.fr", "since": "2026-10-01"}


def test_usage_all_accounts(admin_api):
    r = runner.invoke(cli.app, ["usage", "--tous"])
    assert r.exit_code == 0 and "a@b.fr" in r.output and "illimité" in r.output
    assert admin_api[0][2] == {"all": "true"}


def test_usage_needs_email_or_all_and_a_valid_date(admin_api):
    assert runner.invoke(cli.app, ["usage"]).exit_code == 2
    assert runner.invoke(cli.app, ["usage", "a@b.fr", "--depuis", "hier"]).exit_code == 2
    assert admin_api == []


def test_unlimited_on_and_off(admin_api):
    assert "sans limite" in runner.invoke(cli.app, ["unlimited", "a@b.fr"]).output
    runner.invoke(cli.app, ["unlimited", "a@b.fr", "--off"])
    assert [c[3] for c in admin_api] == [{"unlimited": True}, {"unlimited": False}]


def test_credits_show_and_adjust(admin_api):
    r = runner.invoke(cli.app, ["credits", "a@b.fr"])
    assert r.exit_code == 0 and "170" in r.output and "geste" in r.output
    assert runner.invoke(cli.app, ["credits", "a@b.fr", "--ajuster", "50"]).exit_code == 2     # --note obligatoire
    r = runner.invoke(cli.app, ["credits", "a@b.fr", "--ajuster", "-20", "--note", "correction"])
    assert r.exit_code == 0
    assert admin_api[-2][:2] == ("POST", "/admin/credits/a@b.fr")
    assert admin_api[-2][3] == {"delta": -20, "pool": "pack", "note": "correction"}


def test_credits_check_reports_mismatch(admin_api):
    r = runner.invoke(cli.app, ["credits", "check"])
    assert r.exit_code == 1 and "a@b.fr" in r.output and "99" in r.output


def test_billing_portal_setup(monkeypatch):
    from clipfactory import billing
    monkeypatch.setattr(billing, "setup_portal", lambda: "bpc_1")
    r = runner.invoke(cli.app, ["billing", "portal-setup"])
    assert r.exit_code == 0 and "bpc_1" in r.output

    def unavailable():
        raise billing.BillingUnavailable("CF_STRIPE_SECRET_KEY absent de .env")
    monkeypatch.setattr(billing, "setup_portal", unavailable)
    r = runner.invoke(cli.app, ["billing", "portal-setup"])
    assert r.exit_code == 1 and "CF_STRIPE_SECRET_KEY" in r.output
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_usage.py tests/api/test_admin_billing.py tests/test_cli.py` —
attendu : `ModuleNotFoundError: clipfactory.usage`, 404 sur les routes, commandes inconnues.

- [ ] **Étape 3 : `clipfactory/usage.py`**

```python
"""Tableaux de `clip usage` : par vidéo d'un compte (minutes, crédits, clips, temps GPU, coûts), ou par compte."""
from datetime import date, datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, AppUser, Clip, ClipState, CreditEntry, UsageCost, Video

TOTAL_KEYS = ("minutes", "reserved", "refunded", "unlimited", "clips", "gpu_s", "gpu_eur", "brain_eur", "total_eur")


def video_rows(s: Session, user_id: int, since: date | None = None) -> list[dict]:
    q = select(Video).where(Video.owner_id == user_id)
    if since is not None:
        q = q.where(Video.created_at >= datetime.combine(since, time.min, tzinfo=timezone.utc))
    videos = s.scalars(q.order_by(Video.id)).all()
    ids = [v.id for v in videos]
    if not ids:
        return []
    ledger: dict[int, dict[str, int]] = {}
    for vid, kind, total in s.execute(select(CreditEntry.video_id, CreditEntry.kind, func.sum(CreditEntry.delta))
                                      .where(CreditEntry.video_id.in_(ids))
                                      .group_by(CreditEntry.video_id, CreditEntry.kind)):
        ledger.setdefault(vid, {})[kind] = int(total)
    clips = dict(s.execute(select(Clip.video_id, func.count()).where(
        Clip.video_id.in_(ids), Clip.state != ClipState.AUTO_REJECTED).group_by(Clip.video_id)).all())
    gpu_kinds = [k.value for k in GPU_KINDS]
    costs: dict[int, tuple[float, float, float]] = {}
    for vid, gpu_ms, gpu_eur, brain_eur in s.execute(
            select(UsageCost.video_id,
                   func.coalesce(func.sum(UsageCost.duration_ms).filter(UsageCost.kind.in_(gpu_kinds)), 0),
                   func.sum(UsageCost.gpu_eur), func.sum(UsageCost.brain_eur))
            .where(UsageCost.video_id.in_(ids)).group_by(UsageCost.video_id)):
        costs[vid] = (int(gpu_ms) / 1000, float(gpu_eur or 0), float(brain_eur or 0))
    rows = []
    for v in videos:
        entries, (gpu_s, gpu_eur, brain_eur) = ledger.get(v.id, {}), costs.get(v.id, (0.0, 0.0, 0.0))
        rows.append({
            "video_id": v.id, "title": v.title or v.url or "", "created_at": v.created_at.isoformat(),
            "state": v.state, "minutes": v.credits_reserved, "reserved": -entries.get("reserve", 0),
            "refunded": entries.get("refund", 0), "unlimited": -entries.get("usage_unlimited", 0),
            "clips": clips.get(v.id, 0), "gpu_s": round(gpu_s, 1), "gpu_eur": round(gpu_eur, 4),
            "brain_eur": round(brain_eur, 4), "total_eur": round(gpu_eur + brain_eur, 4)})
    return rows


def totals(rows: list[dict]) -> dict:
    return {k: round(sum(r[k] for r in rows), 4) for k in TOTAL_KEYS}


def account_rows(s: Session, since: date | None = None) -> list[dict]:
    out = []
    for u in s.scalars(select(AppUser).order_by(AppUser.id)):
        rows = video_rows(s, u.id, since)
        out.append({"email": u.email, "unlimited": u.unlimited, "videos": len(rows), **totals(rows)})
    return out
```

- [ ] **Étape 4 : routes d'administration** — dans `clipfactory/api/admin.py`, docstring complétée
(`… corriger la webcam d'une vidéo, crédits, comptes sans limite, coûts, suppression d'une vidéo.`), imports
`from datetime import date`, `from typing import Literal`, `from pydantic import Field`, `from clipfactory import
blobstore, credits, usage`, `from clipfactory.storage import is_upload_key, upload_meta_key, video_prefix`, puis :

```python
def _user(s, email: str) -> AppUser:
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, f"compte inconnu : {email}")
    return user


def _credits_view(s, user: AppUser) -> dict:
    monthly, pack = credits.balance(s, user.id)
    rows, _ = credits.history(s, user.id, 1)
    return {"email": user.email, "unlimited": user.unlimited,
            "balance": {"monthly": monthly, "pack": pack, "total": monthly + pack},
            "entries": [{"id": e.id, "delta": e.delta, "pool": e.pool, "kind": e.kind, "video_id": e.video_id,
                         "note": e.note, "created_at": e.created_at.isoformat()} for e in rows]}


class AdjustIn(BaseModel):
    delta: int
    pool: Literal["monthly", "pack"] = "pack"
    note: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _not_zero(self) -> "AdjustIn":
        if self.delta == 0:
            raise ValueError("delta ne peut pas être nul")
        return self


@router.get("/credits/{email}")
def get_credits(email: str, s: SessionDep) -> dict:
    return _credits_view(s, _user(s, email))


@router.post("/credits/{email}")
def adjust_credits(email: str, body: AdjustIn, s: SessionDep) -> dict:
    user = _user(s, email)
    try:
        credits.adjust(s, user.id, body.delta, body.pool, body.note.strip())
    except credits.NegativeBalance as e:
        raise HTTPException(409, str(e))
    s.commit()
    return _credits_view(s, user)


@router.get("/credits-check")
def credits_check(s: SessionDep) -> dict:
    mismatches = credits.check(s)
    emails = dict(s.execute(select(AppUser.id, AppUser.email)
                            .where(AppUser.id.in_([m["user_id"] for m in mismatches]))).all()) if mismatches else {}
    return {"ok": not mismatches, "mismatches": [{**m, "email": emails.get(m["user_id"])} for m in mismatches]}


class UnlimitedIn(BaseModel):
    unlimited: bool


@router.put("/users/{email}/unlimited")
def set_unlimited(email: str, body: UnlimitedIn, s: SessionDep) -> dict:
    user = _user(s, email)
    user.unlimited = body.unlimited
    s.commit()
    return {"email": user.email, "unlimited": user.unlimited}


@router.get("/usage")
def get_usage(s: SessionDep, email: str | None = None, since: date | None = None,
              all_accounts: bool = Query(False, alias="all")) -> dict:
    if all_accounts:
        return {"accounts": usage.account_rows(s, since)}
    if not email:
        raise HTTPException(422, "donner `email` ou `all=true`")
    user = _user(s, email)
    rows = usage.video_rows(s, user.id, since)
    return {"email": user.email, "videos": rows, "totals": usage.totals(rows)}


@router.delete("/videos/{video_id}", status_code=204)
def delete_video(video_id: int, s: SessionDep) -> Response:
    """Supprime une vidéo (clips, tâches), ses fichiers du stockage et son envoi d'origine. Les lignes du registre
    des crédits restent (historique) ; aucun remboursement automatique."""
    video = s.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "vidéo inconnue")
    blobstore.delete_prefix(video_prefix(video.id))
    if is_upload_key(video.source_path):
        blobstore.delete(video.source_path)
        blobstore.delete(upload_meta_key(video.source_path))
    # en SQL (pas s.delete) : la relation Video.clips n'a pas de cascade ORM et mettrait clip.video_id à NULL ;
    # les cascades de la base suppriment clips, moments, tâches ; les doublons perdent leur original
    s.execute(update(Video).where(Video.duplicate_of == video_id).values(duplicate_of=None))
    s.execute(delete(Video).where(Video.id == video_id))
    s.commit()
    return Response(status_code=204)
```

Imports : `from sqlalchemy import delete, select, update` (au lieu de `select` seul).

Suppression d'un compte (`DELETE /admin/users/{email}`, existante) : avant `s.delete(user)`, résilier son abonnement
en cours chez Stripe (sinon il continuerait d'être prélevé) — `from clipfactory import billing` et :

```python
    try:
        billing.cancel_for_deletion(s, user.id)
    except (billing.BillingUnavailable, billing.BillingError):
        raise HTTPException(503, "Stripe injoignable : abonnement non résilié, compte gardé")
```

Les `stored`/`ledger` de `credits.check` sont des tuples : FastAPI les sérialise en listes (`[0, 99]`).

- [ ] **Étape 5 : commandes** — dans `clipfactory/cli.py`, ajouter les imports `from datetime import date` et
`from urllib.parse import quote`, puis (avant le bloc `storage_app`) :

```python
def _check_date(value: str | None) -> None:
    if value is None:
        return
    try:
        date.fromisoformat(value)
    except ValueError:
        typer.echo(f"date invalide : {value} (format AAAA-MM-JJ)", err=True)
        raise typer.Exit(2)


USAGE_HEAD = (f"{'min':>5} {'payés':>6} {'rendus':>6} {'illim.':>6} {'clips':>5} {'GPU':>9} {'GPU €':>7} "
              f"{'cerveau €':>9} {'total €':>8}")


def _usage_cols(r: dict) -> str:
    return (f"{r['minutes']:>5} {r['reserved']:>6} {r['refunded']:>6} {r['unlimited']:>6} {r['clips']:>5} "
            f"{r['gpu_s'] / 60:>7.1f}mn {r['gpu_eur']:>7.2f} {r['brain_eur']:>9.2f} {r['total_eur']:>8.2f}")


@app.command()
def usage(email: str | None = typer.Argument(None, help="compte (e-mail)"),
          depuis: str | None = typer.Option(None, "--depuis", help="vidéos ajoutées depuis AAAA-MM-JJ"),
          tous: bool = typer.Option(False, "--tous", help="un total par compte")) -> None:
    """Minutes, crédits (payés, rendus, sans limite), clips, temps GPU, coût du cerveau et coût total."""
    _check_date(depuis)
    since = {"since": depuis} if depuis else {}
    if tous:
        res = _call("GET", "/admin/usage", params={"all": "true", **since})
        typer.echo(f"{'compte':<34} {'vidéos':>6} {USAGE_HEAD}")
        for a in res["accounts"]:
            label = f"{a['email']}{' (illimité)' if a['unlimited'] else ''}"
            typer.echo(f"{label:<34} {a['videos']:>6} {_usage_cols(a)}")
        return
    if not email:
        typer.echo("indiquer un e-mail, ou --tous", err=True)
        raise typer.Exit(2)
    res = _call("GET", "/admin/usage", params={"email": email, **since})
    typer.echo(f"{'vidéo':>6} {'ajoutée':<10} {USAGE_HEAD}  titre")
    for r in res["videos"]:
        typer.echo(f"{r['video_id']:>6} {r['created_at'][:10]:<10} {_usage_cols(r)}  {_sans_controle(r['title'])[:60]}")
    typer.echo(f"{'total':>6} {'':<10} {_usage_cols(res['totals'])}")


@app.command()
def unlimited(email: str, off: bool = typer.Option(False, "--off", help="retire l'accès sans limite")) -> None:
    """Compte sans limite (bêta) : aucun débit, tout reste tracé."""
    res = _call("PUT", f"/admin/users/{quote(email)}/unlimited", json={"unlimited": not off})
    typer.echo(f"{res['email']} : {'sans limite' if res['unlimited'] else 'crédits normaux'}")


@app.command()
def credits(target: str = typer.Argument(..., help="e-mail du compte, ou « check » (soldes = registre)"),
            ajuster: int | None = typer.Option(None, "--ajuster", help="crédits ajoutés (ou retirés si négatif)"),
            note: str = typer.Option("", "--note", help="raison de l'ajustement (obligatoire avec --ajuster)"),
            pool: str = typer.Option("pack", "--pool", help="pack (jamais remis à zéro) ou monthly")) -> None:
    """Solde et derniers mouvements d'un compte ; ajustement manuel ; contrôle des soldes."""
    if target == "check":
        res = _call("GET", "/admin/credits-check")
        if res["ok"]:
            typer.echo("soldes conformes au registre")
            return
        for m in res["mismatches"]:
            typer.echo(f"{m['email']} (#{m['user_id']}) : solde {m['stored']} ≠ registre {m['ledger']} "
                       "(mois, packs)")
        raise typer.Exit(1)
    if ajuster is not None:
        if not note.strip():
            typer.echo("--note obligatoire avec --ajuster", err=True)
            raise typer.Exit(2)
        _call("POST", f"/admin/credits/{quote(target)}", json={"delta": ajuster, "pool": pool, "note": note})
    res = _call("GET", f"/admin/credits/{quote(target)}")
    b = res["balance"]
    typer.echo(f"{res['email']}{' (sans limite)' if res['unlimited'] else ''} : {b['total']} crédits "
               f"(mois {b['monthly']}, packs {b['pack']})")
    for e in res["entries"]:
        extra = f" vidéo {e['video_id']}" if e["video_id"] else ""
        typer.echo(f"  {e['created_at'][:16]}  {e['delta']:>+6}  {e['pool']:<7} {e['kind']:<15}{extra}  "
                   f"{_sans_controle(e['note'] or '')}")
```

et, après le bloc `storage_app` existant :

```python
billing_app = typer.Typer(help="Stripe ; à lancer dans le conteneur api : docker compose exec api clip billing …",
                          no_args_is_help=True)
app.add_typer(billing_app, name="billing")


@billing_app.command("portal-setup")
def billing_portal_setup() -> None:
    """Règle le portail client Stripe : formule supérieure immédiate au prorata, formule inférieure et résiliation à
    la fin de la période."""
    from clipfactory import billing
    try:
        conf_id = billing.setup_portal()
    except (billing.BillingUnavailable, billing.BillingError) as e:
        typer.echo(f"impossible de régler le portail : {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"portail client Stripe réglé ({conf_id}) : formule supérieure immédiate au prorata, formule "
               "inférieure et résiliation à la fin de la période")
```

`_sans_controle` existe déjà dans `cli.py` (retire les caractères de contrôle). Si la sortie d'erreur de `typer.echo(...,
err=True)` n'apparaît pas dans `r.output` du `CliRunner` (version de Click), construire le runner des tests concernés
avec `CliRunner(mix_stderr=True)` ou lire `r.stderr`.

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_usage.py tests/api/test_admin_billing.py tests/test_cli.py` —
attendu : tout passe.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/usage.py clipfactory/api/admin.py clipfactory/cli.py tests/test_usage.py \
  tests/api/test_admin_billing.py tests/test_cli.py
git commit -m "feat(admin): clip usage, crédits, comptes sans limite et portail Stripe"
```

---
### Tâche 10 : site — textes, routes et bibliothèques (facturation, plages, envoi)

**Dépend de :** tâches 6 et 8 (contrats d'API). **Exécution :** séquentielle (étape 10), avant les tâches 11, 12 et
13 (qui ne touchent ni aux messages, ni à `session.ts`, ni aux formules de l'accueil).

**Fichiers :**
- Créer : `web/src/lib/billing.ts`, `web/src/lib/billing.test.ts`, `web/src/lib/timecode.ts`,
  `web/src/lib/timecode.test.ts`, `web/src/lib/videos.ts`, `web/src/lib/videos.test.ts`
- Modifier : `web/messages/fr.json`, `web/messages/en.json`, `web/src/i18n/messages.test.ts`,
  `web/src/i18n/routing.ts`, `web/src/lib/session.ts`, `config/landing.yaml`, `clipfactory/landing.py`,
  `tests/test_landing.py`

**Interfaces :**
- Produit (`@/lib/billing`) : `PLANS`, `PACKS`, types `Plan`, `Pack`, `EntryKind`, `Balance`, `Entry`,
  `CatalogItem`, `BillingInfo` ; `class BillingError(code)` ; `fetchBilling(page?)`, `fetchBalance()`,
  `startCheckout({plan} | {pack}) -> Promise<string>` (adresse Stripe), `openPortal() -> Promise<string>`,
  `checkoutDone(sessionId) -> Promise<boolean>`, `euros(cents)`, `isPlan(v)`.
- Produit (`@/lib/timecode`) : `parseTimecode(text) -> number | null`, `formatTimecode(seconds) -> "hh:mm:ss"`,
  `minutesFor(seconds) -> number` (même règle que l'API).
- Produit (`@/lib/videos`) : `MAX_UPLOAD`, `VIDEO_EXT`, `MIN_RANGE_S`, types `Probe`, `Uploaded`, `Added`, `AddBody` ;
  `class AddVideoError(code, needed?, available?)` ; `probeUrl(url)`, `uploadFile(file, onProgress)`,
  `fetchProfiles()`, `addVideo(body)`.
- Produit (messages) : espaces de noms `billing` et `addVideo` ; `settings.tabs.billing`, `settings.billing.*` ;
  `landing.pricing.subscribe` ; `dashboard.creditsMonthly`, `dashboard.creditsPacks` ; textes « import bientôt »
  remplacés. Route `/app/billing/success`.
- Produit (`@/lib/session`) : `getBalance(): Promise<Balance | null>` ; `Landing.plans[].key`
  (`"decouverte" | "clippeur" | "pro"`), aussi dans `config/landing.yaml` et `clipfactory.landing.Plan.key`.

- [ ] **Étape 1 : textes**

Dans `web/messages/fr.json` :
- `settings.tabs` : ajouter `"billing": "Facturation"` ; `settings` : ajouter
  `"billing": {"title": "Facturation", "text": "Ta formule, tes crédits et l'historique de leur utilisation."}`.
- `landing.pricing` : ajouter `"subscribe": "S'abonner"`.
- `dashboard` : `"emptyText": "Ajoute une vidéo : tes clips apparaîtront ici."`, ajouter
  `"creditsMonthly": "{count} du mois"`, `"creditsPacks": "dont {count} en packs, jamais remis à zéro"`.
- `clips.emptyText` : `"Ajoute une vidéo : tes clips apparaîtront ici."`
- nouveaux espaces de noms :

```json
"billing": {
  "plan": "Formule",
  "noPlan": "Aucune formule",
  "status": {"active": "Active", "past_due": "Paiement en échec", "canceled": "Résiliée"},
  "renewsOn": "Renouvellement le {date}",
  "endsOn": "Se termine le {date}",
  "pendingPlan": "Passage à {plan} le {date}",
  "pastDueHint": "Le dernier paiement a échoué : mets à jour ton moyen de paiement pour recevoir tes crédits du mois.",
  "unlimited": "Compte sans limite (bêta) : rien n'est débité, mais ton utilisation est suivie.",
  "monthly": "Crédits du mois",
  "monthlyHint": "Remis à zéro à chaque renouvellement",
  "pack": "Crédits des packs",
  "packHint": "Jamais remis à zéro",
  "total": "Total disponible",
  "totalHint": "1 crédit = 1 minute de vidéo traitée",
  "choosePlan": "Choisir une formule",
  "buyCredits": "Acheter des crédits",
  "manage": "Gérer l'abonnement",
  "subscribe": "S'abonner",
  "buy": "Acheter",
  "price": "{price} €",
  "perMonth": "/mois",
  "planCredits": "{count} crédits par mois",
  "packCredits": "{count} crédits",
  "plansTitle": "Formules",
  "plansText": "Mensuelles, sans engagement. Prix nets, TVA non applicable (art. 293 B du CGI).",
  "packsTitle": "Acheter des crédits",
  "packsText": "Ils s'ajoutent à ton solde et ne sont jamais remis à zéro.",
  "packsOnlySubscribers": "L'achat de crédits est réservé aux abonnés.",
  "history": "Historique",
  "historyEmpty": "Aucun mouvement pour l'instant.",
  "colDate": "Date",
  "colLabel": "Mouvement",
  "colDelta": "Crédits",
  "colPool": "Origine",
  "kinds": {
    "grant_monthly": "Crédits du mois",
    "expire_monthly": "Crédits du mois expirés",
    "grant_pack": "Achat de crédits",
    "reserve": "Vidéo ajoutée",
    "refund": "Remboursement",
    "adjust": "Ajustement",
    "usage_unlimited": "Vidéo ajoutée (sans limite)"
  },
  "pools": {"monthly": "Mois", "pack": "Packs", "none": "—"},
  "prev": "Précédent",
  "next": "Suivant",
  "pageLabel": "Pages de l'historique",
  "planNames": {"decouverte": "Découverte", "clippeur": "Clippeur", "pro": "Pro"},
  "errors": {
    "already_subscribed": "Tu as déjà une formule : change-la depuis « Gérer l'abonnement ».",
    "subscription_required": "L'achat de crédits est réservé aux abonnés.",
    "no_customer": "Aucun abonnement à gérer pour l'instant.",
    "billing_unavailable": "Le paiement est indisponible pour le moment. Réessaie plus tard.",
    "generic": "Erreur, réessaie dans un instant"
  },
  "success": {
    "title": "Merci !",
    "waiting": "Nous attendons la confirmation du paiement…",
    "done": "Paiement confirmé : tes crédits sont disponibles.",
    "slow": "La confirmation prend plus de temps que prévu. Elle arrivera d'elle-même : tu peux revenir plus tard.",
    "missing": "Session de paiement introuvable.",
    "back": "Voir ma facturation"
  },
  "sidebar": {
    "credits": "{count, plural, one {# crédit} other {# crédits}}",
    "unlimited": "Sans limite",
    "label": "Solde : {balance}, voir la facturation"
  }
},
"addVideo": {
  "open": "Ajouter une vidéo",
  "title": "Ajouter une vidéo",
  "stepOf": "Étape {n} sur 3 : {name}",
  "steps": {"source": "source", "preview": "aperçu", "confirm": "confirmation"},
  "link": "Lien",
  "file": "Fichier",
  "urlLabel": "Lien de la vidéo",
  "urlHint": "YouTube, Twitch et la plupart des sites de vidéos.",
  "fileLabel": "Fichier vidéo",
  "fileHint": "MP4, MOV, MKV ou WebM, 4 Go maximum.",
  "checking": "Vérification du lien…",
  "uploading": "Envoi : {pct} %",
  "uploadingLabel": "Progression de l'envoi",
  "continue": "Continuer",
  "back": "Retour",
  "duration": "Durée : {duration}",
  "start": "Début",
  "end": "Fin",
  "rangeHint": "Garde la vidéo entière ou choisis un passage d'au moins 10 secondes (hh:mm:ss).",
  "profile": "Profil",
  "profiles": {"default": "Standard", "twitch": "Twitch (webcam + jeu)", "storytelling": "Storytelling"},
  "cost": "Coût",
  "costValue": "{count, plural, one {# crédit} other {# crédits}}",
  "balanceAfter": "Solde après l'ajout",
  "unlimited": "Compte sans limite : rien ne sera débité.",
  "insufficient": "Solde insuffisant : il te manque {count, plural, one {# crédit} other {# crédits}}.",
  "seePlans": "Voir les formules",
  "buyCredits": "Acheter des crédits",
  "confirm": "Ajouter la vidéo",
  "added": "Vidéo ajoutée : tes clips arriveront d'ici quelques minutes.",
  "existing": "Cette vidéo est déjà dans tes clips.",
  "errors": {
    "bad_url": "Lien invalide : colle l'adresse complète de la vidéo (https://…).",
    "private": "Cette vidéo est privée : rends-la publique ou envoie le fichier.",
    "unavailable": "Vidéo introuvable ou site non pris en charge.",
    "playlist": "C'est une playlist : colle le lien d'une seule vidéo.",
    "no_duration": "Durée inconnue (direct en cours ?) : réessaie une fois la rediffusion disponible.",
    "bad_format": "Format non pris en charge : MP4, MOV, MKV ou WebM.",
    "too_big": "Fichier trop gros : 4 Go maximum.",
    "unreadable": "Fichier illisible : vérifie qu'il s'agit bien d'une vidéo.",
    "upload_failed": "L'envoi a été interrompu : réessaie.",
    "missing_parts": "L'envoi a été interrompu : réessaie.",
    "bad_time": "Format attendu : hh:mm:ss.",
    "bad_range": "La plage doit commencer avant sa fin et durer au moins 10 secondes.",
    "too_many": "Attends la fin d'un traitement : 3 vidéos sont déjà en cours.",
    "insufficient_credits": "Solde insuffisant pour cette plage.",
    "generic": "Erreur, réessaie dans un instant"
  }
}
```

Dans `web/messages/en.json`, les mêmes clés :
- `settings.tabs.billing`: `"Billing"` ; `settings.billing`: `{"title": "Billing", "text": "Your plan, your
  credits and how you used them."}` ; `landing.pricing.subscribe`: `"Subscribe"` ;
  `dashboard.emptyText` et `clips.emptyText` : `"Add a video: your clips will show up here."` ;
  `dashboard.creditsMonthly`: `"{count} this month"` ; `dashboard.creditsPacks`: `"including {count} from packs,
  never reset"`.

```json
"billing": {
  "plan": "Plan",
  "noPlan": "No plan",
  "status": {"active": "Active", "past_due": "Payment failed", "canceled": "Canceled"},
  "renewsOn": "Renews on {date}",
  "endsOn": "Ends on {date}",
  "pendingPlan": "Switching to {plan} on {date}",
  "pastDueHint": "Your last payment failed: update your payment method to get this month's credits.",
  "unlimited": "Unlimited account (beta): nothing is charged, but your usage is tracked.",
  "monthly": "Monthly credits",
  "monthlyHint": "Reset at each renewal",
  "pack": "Pack credits",
  "packHint": "Never reset",
  "total": "Total available",
  "totalHint": "1 credit = 1 minute of processed video",
  "choosePlan": "Choose a plan",
  "buyCredits": "Buy credits",
  "manage": "Manage subscription",
  "subscribe": "Subscribe",
  "buy": "Buy",
  "price": "€{price}",
  "perMonth": "/month",
  "planCredits": "{count} credits per month",
  "packCredits": "{count} credits",
  "plansTitle": "Plans",
  "plansText": "Monthly, cancel anytime. Net prices, VAT not applicable (art. 293 B of the French tax code).",
  "packsTitle": "Buy credits",
  "packsText": "They add to your balance and are never reset.",
  "packsOnlySubscribers": "Buying credits is for subscribers only.",
  "history": "History",
  "historyEmpty": "No activity yet.",
  "colDate": "Date",
  "colLabel": "Activity",
  "colDelta": "Credits",
  "colPool": "Source",
  "kinds": {
    "grant_monthly": "Monthly credits",
    "expire_monthly": "Monthly credits expired",
    "grant_pack": "Credits purchase",
    "reserve": "Video added",
    "refund": "Refund",
    "adjust": "Adjustment",
    "usage_unlimited": "Video added (unlimited)"
  },
  "pools": {"monthly": "Month", "pack": "Packs", "none": "—"},
  "prev": "Previous",
  "next": "Next",
  "pageLabel": "History pages",
  "planNames": {"decouverte": "Discovery", "clippeur": "Clipper", "pro": "Pro"},
  "errors": {
    "already_subscribed": "You already have a plan: change it from “Manage subscription”.",
    "subscription_required": "Buying credits is for subscribers only.",
    "no_customer": "No subscription to manage yet.",
    "billing_unavailable": "Payments are unavailable right now. Try again later.",
    "generic": "Something went wrong, try again in a moment"
  },
  "success": {
    "title": "Thank you!",
    "waiting": "Waiting for the payment confirmation…",
    "done": "Payment confirmed: your credits are available.",
    "slow": "The confirmation is taking longer than expected. It will arrive on its own: you can come back later.",
    "missing": "Payment session not found.",
    "back": "See my billing"
  },
  "sidebar": {
    "credits": "{count, plural, one {# credit} other {# credits}}",
    "unlimited": "Unlimited",
    "label": "Balance: {balance}, see billing"
  }
},
"addVideo": {
  "open": "Add a video",
  "title": "Add a video",
  "stepOf": "Step {n} of 3: {name}",
  "steps": {"source": "source", "preview": "preview", "confirm": "confirmation"},
  "link": "Link",
  "file": "File",
  "urlLabel": "Video link",
  "urlHint": "YouTube, Twitch and most video sites.",
  "fileLabel": "Video file",
  "fileHint": "MP4, MOV, MKV or WebM, 4 GB max.",
  "checking": "Checking the link…",
  "uploading": "Uploading: {pct}%",
  "uploadingLabel": "Upload progress",
  "continue": "Continue",
  "back": "Back",
  "duration": "Duration: {duration}",
  "start": "Start",
  "end": "End",
  "rangeHint": "Keep the whole video or pick a part of at least 10 seconds (hh:mm:ss).",
  "profile": "Profile",
  "profiles": {"default": "Standard", "twitch": "Twitch (webcam + game)", "storytelling": "Storytelling"},
  "cost": "Cost",
  "costValue": "{count, plural, one {# credit} other {# credits}}",
  "balanceAfter": "Balance after adding",
  "unlimited": "Unlimited account: nothing will be charged.",
  "insufficient": "Not enough credits: you need {count, plural, one {# more credit} other {# more credits}}.",
  "seePlans": "See plans",
  "buyCredits": "Buy credits",
  "confirm": "Add the video",
  "added": "Video added: your clips will arrive in a few minutes.",
  "existing": "This video is already in your clips.",
  "errors": {
    "bad_url": "Invalid link: paste the full video address (https://…).",
    "private": "This video is private: make it public or upload the file.",
    "unavailable": "Video not found or site not supported.",
    "playlist": "This is a playlist: paste the link of a single video.",
    "no_duration": "Unknown duration (live stream?): try again once the replay is available.",
    "bad_format": "Unsupported format: MP4, MOV, MKV or WebM.",
    "too_big": "File too large: 4 GB max.",
    "unreadable": "Unreadable file: make sure it is a video.",
    "upload_failed": "The upload was interrupted: try again.",
    "missing_parts": "The upload was interrupted: try again.",
    "bad_time": "Expected format: hh:mm:ss.",
    "bad_range": "The range must start before it ends and last at least 10 seconds.",
    "too_many": "Wait for a video to finish: 3 are already processing.",
    "insufficient_credits": "Not enough credits for this range.",
    "generic": "Something went wrong, try again in a moment"
  }
}
```

Dans `web/src/i18n/messages.test.ts`, ajouter `"billing"` et `"addVideo"` à `NS`.

Dans `web/src/i18n/routing.ts`, `pathnames` : ajouter `"/app/billing/success": "/app/billing/success",`.

- [ ] **Étape 2 : tests des bibliothèques (ils échouent)**

`web/src/lib/timecode.test.ts` :

```ts
import { expect, it } from "vitest";
import { formatTimecode, minutesFor, parseTimecode } from "./timecode";

it("lit hh:mm:ss, mm:ss et des secondes", () => {
  expect(parseTimecode("01:02:03")).toBe(3723);
  expect(parseTimecode("2:03")).toBe(123);
  expect(parseTimecode(" 75 ")).toBe(75);
  expect(parseTimecode("00:00:12.5")).toBe(12.5);
  for (const bad of ["", "1:60", "1:02:60", "abc", "-5", "1::2"]) expect(parseTimecode(bad)).toBeNull();
});

it("écrit hh:mm:ss (seconde inférieure)", () => {
  expect(formatTimecode(0)).toBe("00:00:00");
  expect(formatTimecode(3723.9)).toBe("01:02:03");
  expect(formatTimecode(600.6)).toBe("00:10:00");
});

it("compte les minutes commencées comme l'API", () => {
  expect(minutesFor(10)).toBe(1);
  expect(minutesFor(60)).toBe(1);
  expect(minutesFor(60.001)).toBe(2);
  expect(minutesFor(7200.0000001)).toBe(120);
});
```

`web/src/lib/billing.test.ts` :

```ts
import { afterEach, expect, it, vi } from "vitest";
import { BillingError, checkoutDone, euros, isPlan, openPortal, startCheckout } from "./billing";

afterEach(() => vi.unstubAllGlobals());
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

it("Checkout : POST avec la formule, renvoie l'adresse Stripe", async () => {
  const fetchMock = vi.fn().mockResolvedValue(json(200, { url: "https://checkout.stripe.test/cs_1" }));
  vi.stubGlobal("fetch", fetchMock);
  expect(await startCheckout({ plan: "clippeur" })).toBe("https://checkout.stripe.test/cs_1");
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing/checkout", expect.objectContaining({
    method: "POST", body: JSON.stringify({ plan: "clippeur" }) }));
});

it.each([[409, "already_subscribed"], [403, "subscription_required"], [503, "billing_unavailable"]])(
  "%s → BillingError(%s)", async (status, code) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(status, { detail: { code } })));
    await expect(startCheckout({ pack: "100" })).rejects.toEqual(new BillingError(code));
  });

it("erreur sans code : generic ; portail et état d'un Checkout", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("oups", { status: 500 })));
  await expect(openPortal()).rejects.toMatchObject({ code: "generic" });
  const fetchMock = vi.fn().mockResolvedValue(json(200, { done: true }));
  vi.stubGlobal("fetch", fetchMock);
  expect(await checkoutDone("cs_1/x")).toBe(true);
  expect(fetchMock.mock.calls[0][0]).toBe("/backend/billing/checkout-status?session_id=cs_1%2Fx");
});

it("euros et isPlan", () => {
  expect(euros(1899)).toBe(18.99);
  expect(isPlan("pro")).toBe(true);
  expect(isPlan("gratuit")).toBe(false);
});
```

`web/src/lib/videos.test.ts` :

```ts
import { afterEach, expect, it, vi } from "vitest";
import { AddVideoError, addVideo, MAX_UPLOAD, probeUrl, uploadFile } from "./videos";

afterEach(() => vi.unstubAllGlobals());
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

it("aperçu d'un lien ; erreur traduite par son code", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(200, { url: "u", title: "t", channel: null, duration_s: 60,
    thumbnail: null, profile: "default" })));
  expect((await probeUrl("https://x.y")).duration_s).toBe(60);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: { code: "private" } })));
  await expect(probeUrl("https://x.y")).rejects.toMatchObject({ code: "private" });
});

it("envoi en parties : progression, puis fin de l'envoi", async () => {
  const calls: [string, RequestInit | undefined][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    if (url === "/backend/me/uploads") return json(201, { upload_id: "a.mp4", part_size: 4, parts: 3 });
    if (url.includes("/parts/")) return new Response(null, { status: 204 });
    return json(200, { upload_id: "a.mp4", filename: "v.mp4", duration_s: 12 });
  }));
  const progress: number[] = [];
  const file = new File(["0123456789"], "v.mp4", { type: "video/mp4" });
  const done = await uploadFile(file, (f) => progress.push(f));
  expect(done.duration_s).toBe(12);
  expect(calls.map((c) => c[0])).toEqual(["/backend/me/uploads", "/backend/me/uploads/a.mp4/parts/1",
    "/backend/me/uploads/a.mp4/parts/2", "/backend/me/uploads/a.mp4/parts/3", "/backend/me/uploads/a.mp4/complete"]);
  expect((calls[3][1]?.body as Blob).size).toBe(2);                 // dernière partie : le reste
  expect(progress).toEqual([0, 1 / 3, 2 / 3, 1]);
});

it("refus avant l'envoi : format et taille", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  await expect(uploadFile(new File(["x"], "v.avi"), () => {})).rejects.toMatchObject({ code: "bad_format" });
  const huge = new File(["x"], "v.mp4");
  Object.defineProperty(huge, "size", { value: MAX_UPLOAD + 1 });
  await expect(uploadFile(huge, () => {})).rejects.toMatchObject({ code: "too_big" });
  expect(fetchMock).not.toHaveBeenCalled();
});

it("partie en échec réseau : une nouvelle tentative, puis upload_failed", async () => {
  let attempts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/backend/me/uploads") return json(201, { upload_id: "a.mp4", part_size: 10, parts: 1 });
    attempts += 1;
    throw new TypeError("réseau coupé");
  }));
  await expect(uploadFile(new File(["x"], "v.mp4"), () => {})).rejects.toMatchObject({ code: "upload_failed" });
  expect(attempts).toBe(2);
});

it("ajout : 402 garde le besoin et le solde ; 422 sans code → bad_range", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(402, { detail: { code: "insufficient_credits", needed: 10,
    available: 4 } })));
  await expect(addVideo({ url: "u", profile: "default" })).rejects.toEqual(
    new AddVideoError("insufficient_credits", 10, 4));
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: [{ loc: ["body", "start_s"], msg: "x" }] })));
  await expect(addVideo({ url: "u", profile: "default", start_s: -1 })).rejects.toMatchObject({ code: "bad_range" });
});
```

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm web npm test -- src/lib/timecode.test.ts src/lib/billing.test.ts src/lib/videos.test.ts src/i18n`
— attendu : modules absents ; `messages.test.ts` vert si les deux fichiers de messages ont les mêmes clés.

- [ ] **Étape 4 : `web/src/lib/timecode.ts`**

```ts
/** « 1:02:03 », « 02:03 », « 75 » (secondes, décimales permises à la fin) → secondes ; null si invalide
 *  (minutes et secondes doivent rester sous 60 après le premier champ). */
export function parseTimecode(text: string): number | null {
  const t = text.trim();
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null;
  const parts = t.split(":").map(Number);
  if (parts.slice(1).some((p) => p >= 60)) return null;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}

/** Secondes → « hh:mm:ss » (seconde inférieure). */
export function formatTimecode(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60].map((n) => String(n).padStart(2, "0")).join(":");
}

/** Minutes commencées facturées pour une plage (au moins 1), comme `credits.minutes_for` de l'API. */
export function minutesFor(seconds: number): number {
  return Math.max(1, Math.ceil(Math.round(seconds * 1000) / 1000 / 60));
}
```

- [ ] **Étape 5 : `web/src/lib/billing.ts`**

```ts
import { apiFetch, BACKEND } from "./api";

export const PLANS = ["decouverte", "clippeur", "pro"] as const;
export const PACKS = ["100", "500", "1500"] as const;
export type Plan = (typeof PLANS)[number];
export type Pack = (typeof PACKS)[number];
export type EntryKind = "grant_monthly" | "expire_monthly" | "grant_pack" | "reserve" | "refund" | "adjust"
  | "usage_unlimited";
export interface Balance { monthly: number; pack: number; total: number; unlimited: boolean }
export interface Entry {
  id: number; delta: number; pool: "monthly" | "pack" | "none"; kind: EntryKind; video_id: number | null;
  video_title: string | null; note: string | null; created_at: string;
}
export interface CatalogItem { key: string; credits: number; amount_cents: number }
/** Contenu de `GET /billing` ; `catalog` est nul quand Stripe est indisponible. */
export interface BillingInfo {
  plan: Plan | null; status: "active" | "past_due" | "canceled" | null; current_period_end: string | null;
  pending_plan: Plan | null; cancel_at_period_end: boolean; unlimited: boolean;
  balance: { monthly: number; pack: number; total: number };
  entries: Entry[]; page: number; has_more: boolean;
  catalog: { plans: CatalogItem[]; packs: CatalogItem[] } | null;
}

/** Erreur de facturation : `code` de l'API (already_subscribed, subscription_required, no_customer,
 *  billing_unavailable, unknown_session) ou « generic ». */
export class BillingError extends Error {
  constructor(public code: string) { super(code); }
}

async function codeOf(r: Response): Promise<string> {
  try {
    const d = (await r.json())?.detail;
    return typeof d?.code === "string" ? d.code : "generic";
  } catch {
    return "generic";
  }
}

async function getJson<T>(path: string): Promise<T> {
  const r = await apiFetch(`${BACKEND}${path}`);
  if (!r.ok) throw new BillingError(await codeOf(r));
  return r.json();
}

async function postUrl(path: string, body: unknown): Promise<string> {
  const r = await apiFetch(`${BACKEND}${path}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!r.ok) throw new BillingError(await codeOf(r));
  return (await r.json()).url as string;
}

export const fetchBilling = (page = 1) => getJson<BillingInfo>(`/billing?page=${page}`);
export const fetchBalance = () => getJson<Balance>("/billing/balance");
export const startCheckout = (choice: { plan: Plan } | { pack: Pack }) => postUrl("/billing/checkout", choice);
export const openPortal = () => postUrl("/billing/portal", {});

export async function checkoutDone(sessionId: string): Promise<boolean> {
  const d = await getJson<{ done: boolean }>(`/billing/checkout-status?session_id=${encodeURIComponent(sessionId)}`);
  return d.done === true;
}

/** 1899 → 18.99 (à formater selon la langue). */
export const euros = (cents: number) => cents / 100;
export const isPlan = (v: unknown): v is Plan => PLANS.includes(v as Plan);
```

- [ ] **Étape 6 : `web/src/lib/videos.ts`**

```ts
import { apiFetch, BACKEND } from "./api";

export const MAX_UPLOAD = 4 * 1024 ** 3;   // 4 Go, comme l'API
export const VIDEO_EXT = /\.(mp4|mov|mkv|webm)$/i;
export const MIN_RANGE_S = 10;

export interface Probe {
  url: string; title: string | null; channel: string | null; duration_s: number; thumbnail: string | null;
  profile: string;
}
export interface Uploaded { upload_id: string; filename: string; duration_s: number }
export interface Added { id: number; state: string; title: string | null; existing: boolean; credits_reserved: number }
export interface AddBody { url?: string; upload_id?: string; profile: string; start_s?: number; end_s?: number }

/** Erreur d'ajout : `code` de l'API (bad_url, private, unavailable, playlist, no_duration, bad_format, too_big,
 *  unreadable, missing_parts, bad_range, too_many, insufficient_credits…) ou du site (upload_failed, generic). */
export class AddVideoError extends Error {
  constructor(public code: string, public needed = 0, public available = 0) { super(code); }
}

async function fail(r: Response, fallback = "generic"): Promise<never> {
  let d: { code?: string; needed?: number; available?: number } | undefined;
  try {
    const body = await r.json();
    d = body?.detail && typeof body.detail === "object" && !Array.isArray(body.detail) ? body.detail : undefined;
  } catch {
    d = undefined;
  }
  throw new AddVideoError(d?.code ?? fallback, d?.needed ?? 0, d?.available ?? 0);
}

const jsonInit = (body: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

async function call<T>(path: string, init?: RequestInit, fallback?: string): Promise<T> {
  const r = await apiFetch(`${BACKEND}${path}`, init);
  if (!r.ok) await fail(r, fallback);
  return r.json();
}

export const probeUrl = (url: string) => call<Probe>("/me/videos/probe", jsonInit({ url }));
export const fetchProfiles = () => call<string[]>("/me/profiles");
export const addVideo = (body: AddBody) => call<Added>("/me/videos", jsonInit(body), "bad_range");

async function putPart(path: string, chunk: Blob): Promise<Response> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await apiFetch(path, { method: "PUT", body: chunk });
    } catch (e) {
      if (e instanceof Error && e.message === "session expirée") throw e;   // apiFetch renvoie vers la connexion
      if (attempt >= 2) throw new AddVideoError("upload_failed");
    }
  }
}

/** Envoie le fichier en parties (taille donnée par l'API) ; `onProgress` reçoit la part envoyée (0 → 1). */
export async function uploadFile(file: File, onProgress: (fraction: number) => void): Promise<Uploaded> {
  if (!VIDEO_EXT.test(file.name)) throw new AddVideoError("bad_format");
  if (file.size > MAX_UPLOAD) throw new AddVideoError("too_big");
  const up = await call<{ upload_id: string; part_size: number; parts: number }>(
    "/me/uploads", jsonInit({ filename: file.name, size: file.size }));
  onProgress(0);
  for (let n = 1; n <= up.parts; n++) {
    const chunk = file.slice((n - 1) * up.part_size, Math.min(file.size, n * up.part_size));
    const r = await putPart(`${BACKEND}/me/uploads/${up.upload_id}/parts/${n}`, chunk);
    if (!r.ok) await fail(r, "upload_failed");
    onProgress(n / up.parts);
  }
  return call<Uploaded>(`/me/uploads/${up.upload_id}/complete`, { method: "POST" });
}
```

Le test « 422 sans code → bad_range » : la réponse 422 de FastAPI a un `detail` en tableau, `fail` retombe sur
`"bad_range"` pour l'ajout.

- [ ] **Étape 7 : solde côté serveur et clés des formules**

`web/src/lib/session.ts` : `import type { Balance } from "./billing";` et

```ts
/** Solde de crédits du compte connecté (barre latérale) ; null si l'API ne répond pas : le site reste utilisable. */
export async function getBalance(): Promise<Balance | null> {
  try {
    const { status, data } = await fetchApi<Balance>("/billing/balance");
    return status === 200 ? data : null;
  } catch {
    return null;
  }
}
```

Dans le même fichier, le type `Landing` devient
`plans: { key?: "decouverte" | "clippeur" | "pro"; name: string; price_eur: number; credits: number }[];` et
`DEFAULT_LANDING.plans` reçoit `key: "decouverte"`, `key: "clippeur"`, `key: "pro"`.

`config/landing.yaml` : chaque formule reçoit sa clé (celle des prix Stripe `plan_<clé>`) :

```yaml
plans:
  - {key: decouverte, name: Découverte, price_eur: 9, credits: 120}
  - {key: clippeur, name: Clippeur, price_eur: 29, credits: 600}
  - {key: pro, name: Pro, price_eur: 79, credits: 2000}
```

`clipfactory/landing.py` : `Plan` reçoit `key: Literal["decouverte", "clippeur", "pro"] | None = None` (import
`Literal`) et les valeurs par défaut de `Landing.plans` leur clé. `tests/test_landing.py`, ajouter :

```python
def test_shipped_plans_carry_their_stripe_key():
    from pathlib import Path
    cfg = load_landing(Path(__file__).resolve().parents[1] / "config")
    assert [p.key for p in cfg.plans] == ["decouverte", "clippeur", "pro"]
    assert [p.key for p in Landing().plans] == ["decouverte", "clippeur", "pro"]
```

(importer `Landing`, `load_landing` depuis `clipfactory.landing` s'ils ne le sont pas.)

- [ ] **Étape 8 : lancer les tests et les types**

`docker compose run --rm web npm test -- src/lib src/i18n`, `docker compose run --rm web npx tsc --noEmit` et
`docker compose run --rm test pytest -q tests/test_landing.py` — attendu : tout passe.

- [ ] **Étape 9 : commit**

```bash
git add web/messages/fr.json web/messages/en.json web/src/i18n/messages.test.ts web/src/i18n/routing.ts \
  web/src/lib/billing.ts web/src/lib/billing.test.ts web/src/lib/timecode.ts web/src/lib/timecode.test.ts \
  web/src/lib/videos.ts web/src/lib/videos.test.ts web/src/lib/session.ts config/landing.yaml clipfactory/landing.py \
  tests/test_landing.py
git commit -m "feat(web): textes et bibliothèques de facturation et d'ajout de vidéo"
```

---
### Tâche 11 : site — Paramètres → Facturation, formules publiques, page « Merci »

**Dépend de :** tâche 10. **Parallèle avec :** tâches 12 et 13.

**Fichiers :**
- Créer : `web/src/components/app/billing/BillingPanel.tsx`, `web/src/components/app/billing/BillingPanel.test.tsx`,
  `web/src/components/app/billing/OfferCards.tsx`, `web/src/components/app/billing/HistoryTable.tsx`,
  `web/src/components/app/billing/CheckoutWait.tsx`, `web/src/components/app/billing/CheckoutWait.test.tsx`,
  `web/src/components/landing/SubscribeButton.tsx`, `web/src/app/[locale]/app/billing/success/page.tsx`
- Modifier : `web/src/lib/settings.ts`, `web/src/app/[locale]/app/settings/page.tsx`,
  `web/src/components/landing/Pricing.tsx`, `web/src/components/landing/LandingPage.test.tsx`

**Interfaces :**
- Consomme : `@/lib/billing` (tâche 10), `GET /billing` (côté serveur par `apiGet`), messages `billing.*`.
- Produit : onglet `?onglet=billing` (et `&formule=<plan>` pour ouvrir les formules avec celle-ci en avant) ;
  `data-testid="balance-monthly" | "balance-pack" | "balance-total"` (utilisés par l'e2e) ; page
  `/[locale]/app/billing/success?session_id=…`.

- [ ] **Étape 1 : tests (ils échouent)**

`web/src/components/app/billing/BillingPanel.test.tsx` :

```tsx
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import type { BillingInfo } from "@/lib/billing";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const go = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), navigation: { go } }));

import BillingPanel from "./BillingPanel";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

const CATALOG = {
  plans: [{ key: "decouverte", credits: 120, amount_cents: 900 }, { key: "clippeur", credits: 600, amount_cents: 2900 },
          { key: "pro", credits: 2000, amount_cents: 7900 }],
  packs: [{ key: "100", credits: 100, amount_cents: 499 }, { key: "500", credits: 500, amount_cents: 1899 },
          { key: "1500", credits: 1500, amount_cents: 5499 }],
};
const BASE: BillingInfo = {
  plan: null, status: null, current_period_end: null, pending_plan: null, cancel_at_period_end: false,
  unlimited: false, balance: { monthly: 0, pack: 40, total: 40 }, page: 1, has_more: false, catalog: CATALOG,
  entries: [{ id: 1, delta: -3, pool: "pack", kind: "reserve", video_id: 7, video_title: "Ma vidéo", note: null,
              created_at: "2026-10-03T10:00:00+00:00" }],
};
const view = (info: Partial<BillingInfo> = {}, initialPlan: "clippeur" | null = null) => render(
  <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <BillingPanel initial={{ ...BASE, ...info }} initialPlan={initialPlan} />
  </NextIntlClientProvider>);

it("sans formule : soldes, historique, « Choisir une formule » puis Checkout", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://checkout.stripe.test/cs_1" }))));
  view();
  expect(screen.getByText("Aucune formule")).toBeTruthy();
  expect(screen.getByTestId("balance-pack").textContent).toBe("40");
  expect(screen.getByTestId("balance-total").textContent).toBe("40");
  expect(screen.getByRole("cell", { name: /Vidéo ajoutée/ }).textContent).toContain("Ma vidéo");
  expect(screen.queryByRole("button", { name: "Acheter des crédits" })).toBeNull();      // packs : abonnés seulement
  fireEvent.click(screen.getByRole("button", { name: "Choisir une formule" }));
  const card = screen.getByRole("heading", { name: "Clippeur" }).closest("li") as HTMLElement;
  expect(within(card).getByText("29 €")).toBeTruthy();
  fireEvent.click(within(card).getByRole("button", { name: "S'abonner" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://checkout.stripe.test/cs_1"));
});

it("formule demandée depuis la page des tarifs : formules ouvertes", () => {
  view({}, "clippeur");
  expect(screen.getByRole("heading", { name: "Clippeur" })).toBeTruthy();
});

it("abonné : renouvellement, passage prévu, portail et packs", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://billing.stripe.test/p" }))));
  view({ plan: "pro", status: "active", current_period_end: "2026-11-03T10:00:00+00:00", pending_plan: "decouverte" });
  expect(screen.getByText("Pro")).toBeTruthy();
  expect(screen.getByText("Active")).toBeTruthy();
  expect(screen.getByText(/Renouvellement le 3 novembre 2026/)).toBeTruthy();
  expect(screen.getByText(/Passage à Découverte le 3 novembre 2026/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Choisir une formule" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Acheter des crédits" }));
  expect(screen.getByText("500 crédits")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Gérer l'abonnement" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://billing.stripe.test/p"));
});

it("résiliation prévue, paiement en échec, compte sans limite", () => {
  view({ plan: "clippeur", status: "active", current_period_end: "2026-11-03T10:00:00+00:00", cancel_at_period_end: true });
  expect(screen.getByText(/Se termine le 3 novembre 2026/)).toBeTruthy();
  cleanup();
  view({ plan: "clippeur", status: "past_due" });
  expect(screen.getByText(/Le dernier paiement a échoué/)).toBeTruthy();
  cleanup();
  view({ unlimited: true });
  expect(screen.getByText(/Compte sans limite/)).toBeTruthy();
});

it("Stripe indisponible : message à la place des formules ; erreur de Checkout traduite", async () => {
  view({ catalog: null });
  fireEvent.click(screen.getByRole("button", { name: "Choisir une formule" }));
  expect(screen.getByText("Le paiement est indisponible pour le moment. Réessaie plus tard.")).toBeTruthy();
  cleanup();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { code: "already_subscribed" } }), { status: 409 })));
  view();
  fireEvent.click(screen.getByRole("button", { name: "Choisir une formule" }));
  fireEvent.click(within(screen.getByRole("heading", { name: "Pro" }).closest("li") as HTMLElement)
    .getByRole("button", { name: "S'abonner" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Tu as déjà une formule : change-la depuis « Gérer l'abonnement »."));
});

it("historique paginé : page suivante chargée depuis l'API", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...BASE, page: 2, has_more: false,
    entries: [{ ...BASE.entries[0], id: 2, kind: "adjust", delta: 50, video_id: null, video_title: null, note: "geste" }] })));
  vi.stubGlobal("fetch", fetchMock);
  view({ has_more: true });
  fireEvent.click(screen.getByRole("button", { name: "Suivant" }));
  await waitFor(() => expect(screen.getByRole("cell", { name: /Ajustement/ })).toBeTruthy());
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing?page=2", undefined);
});
```

`web/src/components/app/billing/CheckoutWait.test.tsx` :

```tsx
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const billing = vi.hoisted(() => ({ checkoutDone: vi.fn() }));
vi.mock("@/lib/billing", async (orig) => ({ ...(await orig<typeof import("@/lib/billing")>()), checkoutDone: billing.checkoutDone }));
vi.mock("@/i18n/navigation", () => ({ Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));

import CheckoutWait from "./CheckoutWait";

beforeEach(() => vi.useFakeTimers());
afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); });
const view = (sessionId: string | null) => render(
  <NextIntlClientProvider locale="fr" messages={fr}><CheckoutWait sessionId={sessionId} /></NextIntlClientProvider>);

it("attend le webhook puis confirme", async () => {
  billing.checkoutDone.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
  view("cs_1");
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(screen.getByRole("status").textContent).toContain("Nous attendons la confirmation du paiement");
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(screen.getByRole("status").textContent).toContain("Paiement confirmé");
  expect(billing.checkoutDone).toHaveBeenCalledWith("cs_1");
});

it("au bout de 30 s : délai affiché, l'attente continue", async () => {
  billing.checkoutDone.mockResolvedValue(false);
  view("cs_1");
  await act(async () => { await vi.advanceTimersByTimeAsync(29_000); });
  expect(screen.getByRole("status").textContent).not.toContain("plus de temps");
  await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
  expect(screen.getByRole("status").textContent).toContain("plus de temps que prévu");
  const calls = billing.checkoutDone.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
  expect(billing.checkoutDone.mock.calls.length).toBe(calls + 1);
});

it("sans session : introuvable, aucun appel", () => {
  view(null);
  expect(screen.getByRole("status").textContent).toContain("Session de paiement introuvable");
  expect(billing.checkoutDone).not.toHaveBeenCalled();
});
```

`web/src/components/landing/LandingPage.test.tsx` :
1. Remplacer le faux `Link` par une version qui rend aussi les adresses objet :

```tsx
vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...rest }: { href: string | { pathname: string; query?: Record<string, string> };
    children: React.ReactNode }) =>
    <a href={typeof href === "string" ? href : `${href.pathname}${href.query ? `?${new URLSearchParams(href.query)}` : ""}`}
      {...rest}>{children}</a>,
}));
```

2. Dans le test des tarifs, remplacer `expect(within(pricing).getAllByRole("link", { name: "Commencer" })).toHaveLength(3);` par :

```tsx
  const subscribe = within(pricing).getAllByRole("link", { name: "S'abonner" });
  expect(subscribe).toHaveLength(3);
  expect(subscribe[1].getAttribute("href"))
    .toBe("/inscription?suite=%2Ffr%2Fapp%2Fsettings%3Fonglet%3Dbilling%26formule%3Dclippeur");
```

3. Ajouter :

```tsx
it("tarifs, compte connecté : « S'abonner » ouvre Stripe Checkout", async () => {
  const api = await import("@/lib/api");
  const go = vi.spyOn(api.navigation, "go").mockImplementation(() => {});
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://checkout.stripe.test/cs_1" })));
  vi.stubGlobal("fetch", fetchMock);
  view({ signedIn: true });
  const pricing = document.getElementById("pricing") as HTMLElement;
  fireEvent.click(within(pricing).getAllByRole("button", { name: "S'abonner" })[2]);
  await vi.waitFor(() => expect(go).toHaveBeenCalledWith("https://checkout.stripe.test/cs_1"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing/checkout", expect.objectContaining({
    body: JSON.stringify({ plan: "pro" }) }));
  vi.unstubAllGlobals();
});
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm web npm test -- src/components/app/billing src/components/landing` — attendu : composants
absents, tarifs encore en « Commencer ».

- [ ] **Étape 3 : onglet** — `web/src/lib/settings.ts` :
`export const SETTINGS_TABS = ["profile", "security", "appearance", "billing"] as const;`

- [ ] **Étape 4 : `OfferCards.tsx`**

```tsx
"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { type CatalogItem, euros } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Cartes des formules ou des packs (catalogue Stripe) ; `highlight` : carte mise en avant. */
export default function OfferCards({ kind, items, highlight, busy, onPick }: {
  kind: "plans" | "packs"; items: CatalogItem[]; highlight: string | null; busy: string | null;
  onPick: (key: string) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const price = (cents: number) => t("price", {
    price: format.number(euros(cents), { minimumFractionDigits: cents % 100 ? 2 : 0, maximumFractionDigits: 2 }),
  });
  return (
    <ul className="grid gap-3 sm:grid-cols-3">
      {items.map((item) => {
        const name = kind === "plans" ? t(`planNames.${item.key}` as "planNames.pro") : t("packCredits", { count: item.credits });
        return (
          <li key={item.key}>
            <Card data-featured={item.key === highlight || undefined}
              className={cn("h-full gap-3 p-4 shadow-none", item.key === highlight ? "border-accent ring-1 ring-accent" : "bg-canvas")}>
              <h4 className="font-heading text-base font-semibold text-ink">{name}</h4>
              <p className="flex items-baseline gap-1">
                <span className="font-heading text-2xl font-bold text-ink">{price(item.amount_cents)}</span>
                {kind === "plans" && <span className="text-sm text-ink-muted">{t("perMonth")}</span>}
              </p>
              {kind === "plans" && <p className="text-sm text-ink-muted">{t("planCredits", { count: item.credits })}</p>}
              <Button className="mt-auto w-full" variant={item.key === highlight ? "primary" : "outline"}
                disabled={busy !== null} aria-busy={busy === item.key || undefined} onClick={() => onPick(item.key)}>
                {t(kind === "plans" ? "subscribe" : "buy")}
              </Button>
            </Card>
          </li>
        );
      })}
    </ul>
  );
}
```

- [ ] **Étape 5 : `HistoryTable.tsx`**

```tsx
"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Entry } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Historique du registre des crédits, paginé (20 lignes par page, plus récentes d'abord). */
export default function HistoryTable({ entries, page, hasMore, onPage }: {
  entries: Entry[]; page: number; hasMore: boolean; onPage: (page: number) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
  if (entries.length === 0) return <p className="text-sm text-ink-muted">{t("historyEmpty")}</p>;
  return (
    <div className="flex flex-col gap-3">
      <div data-scroll-x className="max-w-full overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("colDate")}</TableHead>
              <TableHead>{t("colLabel")}</TableHead>
              <TableHead className="text-right">{t("colDelta")}</TableHead>
              <TableHead>{t("colPool")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {entries.map((e) => (
              <TableRow key={e.id}>
                <TableCell className="whitespace-nowrap text-ink-muted">
                  {format.dateTime(new Date(e.created_at), { dateStyle: "medium" })}
                </TableCell>
                <TableCell className="min-w-48">
                  <span className="text-ink">{t(`kinds.${e.kind}`)}</span>
                  {(e.video_title || e.note) && (
                    <span className="block text-xs break-words text-ink-muted">{e.video_title ?? e.note}</span>
                  )}
                </TableCell>
                <TableCell className={cn("text-right font-medium tabular-nums", e.delta > 0 ? "text-success-ink" : "text-ink")}>
                  {e.delta > 0 ? `+${e.delta}` : e.delta}
                </TableCell>
                <TableCell className="text-ink-muted">{t(`pools.${e.pool}`)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {(page > 1 || hasMore) && (
        <nav aria-label={t("pageLabel")} className="flex justify-end gap-2">
          <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>{t("prev")}</Button>
          <Button variant="outline" size="sm" disabled={!hasMore} onClick={() => onPage(page + 1)}>{t("next")}</Button>
        </nav>
      )}
    </div>
  );
}
```

- [ ] **Étape 6 : `BillingPanel.tsx`**

```tsx
"use client";
import { useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { navigation } from "@/lib/api";
import { BillingError, type BillingInfo, fetchBilling, openPortal, type Pack, type Plan, startCheckout } from "@/lib/billing";
import HistoryTable from "./HistoryTable";
import OfferCards from "./OfferCards";

/** Paramètres → Facturation : formule, soldes, Checkout (formule ou pack), portail Stripe, historique. */
export default function BillingPanel({ initial, initialPlan }: { initial: BillingInfo; initialPlan: Plan | null }) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const [info, setInfo] = useState(initial);
  const subscribed = info.status === "active" || info.status === "past_due";
  const [shown, setShown] = useState<"plans" | "packs" | null>(initialPlan && !subscribed ? "plans" : null);
  const [busy, setBusy] = useState<string | null>(null);
  const date = (iso: string) => format.dateTime(new Date(iso), { dateStyle: "long" });
  const planName = (p: Plan) => t(`planNames.${p}`);

  async function go(key: string, action: () => Promise<string>) {
    setBusy(key);
    try {
      navigation.go(await action());
    } catch (e) {
      const code = e instanceof BillingError ? e.code : "generic";
      toast.error(t.has(`errors.${code}`) ? t(`errors.${code}` as "errors.generic") : t("errors.generic"));
      setBusy(null);
    }
  }

  async function page(n: number) {
    try {
      setInfo(await fetchBilling(n));
    } catch {
      toast.error(t("errors.generic"));
    }
  }

  const balances = [
    { key: "monthly", label: t("monthly"), hint: t("monthlyHint"), value: info.balance.monthly },
    { key: "pack", label: t("pack"), hint: t("packHint"), value: info.balance.pack },
    { key: "total", label: t("total"), hint: t("totalHint"), value: info.balance.total },
  ];
  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="billing-plan" className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 id="billing-plan" className="text-sm text-ink-muted">{t("plan")}</h3>
          <span className="font-heading text-lg font-semibold text-ink">{info.plan ? planName(info.plan) : t("noPlan")}</span>
          {info.status && <Badge variant={info.status === "active" ? "secondary" : "outline"}>{t(`status.${info.status}`)}</Badge>}
        </div>
        {info.current_period_end && info.status === "active" && (
          <p className="text-sm text-ink-muted">
            {t(info.cancel_at_period_end ? "endsOn" : "renewsOn", { date: date(info.current_period_end) })}
          </p>
        )}
        {info.pending_plan && info.current_period_end && (
          <p className="text-sm text-ink-muted">{t("pendingPlan", { plan: planName(info.pending_plan), date: date(info.current_period_end) })}</p>
        )}
        {info.status === "past_due" && <p className="text-sm text-warning-ink">{t("pastDueHint")}</p>}
        {info.unlimited && <p className="text-sm text-info-ink">{t("unlimited")}</p>}
      </section>

      <dl className="grid gap-3 sm:grid-cols-3">
        {balances.map((b) => (
          <div key={b.key} className="rounded-lg border border-border bg-canvas p-4">
            <dt className="text-sm text-ink-muted">{b.label}</dt>
            <dd data-testid={`balance-${b.key}`} className="mt-1 font-heading text-2xl font-bold tabular-nums text-ink">{b.value}</dd>
            <dd className="mt-1 text-xs text-ink-muted">{b.hint}</dd>
          </div>
        ))}
      </dl>

      <div className="flex flex-wrap gap-2">
        {!subscribed && (
          <Button onClick={() => setShown(shown === "plans" ? null : "plans")} aria-expanded={shown === "plans"}>
            {t("choosePlan")}
          </Button>
        )}
        {info.status === "active" && (
          <Button variant="outline" onClick={() => setShown(shown === "packs" ? null : "packs")} aria-expanded={shown === "packs"}>
            {t("buyCredits")}
          </Button>
        )}
        {info.status !== null && (
          <Button variant="outline" disabled={busy !== null} aria-busy={busy === "portal" || undefined}
            onClick={() => go("portal", openPortal)}>{t("manage")}</Button>
        )}
      </div>

      {shown && (
        <section aria-labelledby="billing-offers" className="flex flex-col gap-3">
          <div>
            <h3 id="billing-offers" className="font-heading text-base font-semibold text-ink">
              {t(shown === "plans" ? "plansTitle" : "packsTitle")}
            </h3>
            <p className="text-sm text-ink-muted">{t(shown === "plans" ? "plansText" : "packsText")}</p>
          </div>
          {info.catalog === null ? (
            <p role="alert" className="text-sm text-danger-ink">{t("errors.billing_unavailable")}</p>
          ) : (
            <OfferCards kind={shown} items={shown === "plans" ? info.catalog.plans : info.catalog.packs}
              highlight={shown === "plans" ? initialPlan ?? "clippeur" : null} busy={busy}
              onPick={(key) => go(key, () => startCheckout(shown === "plans" ? { plan: key as Plan } : { pack: key as Pack }))} />
          )}
        </section>
      )}

      <section aria-labelledby="billing-history" className="flex flex-col gap-3">
        <h3 id="billing-history" className="font-heading text-base font-semibold text-ink">{t("history")}</h3>
        <HistoryTable entries={info.entries} page={info.page} hasMore={info.has_more} onPage={page} />
      </section>
    </div>
  );
}
```

- [ ] **Étape 7 : page des paramètres** — dans `web/src/app/[locale]/app/settings/page.tsx` :
- type `Props` : `searchParams: Promise<{ onglet?: string | string[]; formule?: string | string[] }>` ;
- imports : `import BillingPanel from "@/components/app/billing/BillingPanel";`,
  `import { type BillingInfo, isPlan } from "@/lib/billing";`, `apiGet` depuis `@/lib/session` ;
- dans le composant, après le `Promise.all` existant (remplacer `{ onglet }` par `{ onglet, formule }`) :

```tsx
  const tab = parseTab(onglet);
  // facturation lue seulement quand son onglet est ouvert (le catalogue Stripe n'est pas demandé pour rien)
  const billing = tab === "billing" ? (await apiGet<BillingInfo>("/billing")).data : null;
```

- `SettingsTabs` reçoit `tab={tab}` et, dans `panels`, ajouter
  `billing: billing ? <BillingPanel initial={billing} initialPlan={isPlan(formule) ? formule : null} /> : null,`.

- [ ] **Étape 8 : bouton « S'abonner » des tarifs** — `web/src/components/landing/SubscribeButton.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { navigation } from "@/lib/api";
import { BillingError, isPlan, startCheckout } from "@/lib/billing";

/** Visiteur : inscription puis Facturation avec la formule choisie. Connecté : Stripe Checkout (déjà abonné :
 *  Facturation, d'où l'on change de formule par le portail). */
export default function SubscribeButton({ plan, signedIn, featured }: { plan: string; signedIn: boolean; featured: boolean }) {
  const t = useTranslations("landing.pricing");
  const tb = useTranslations("billing.errors");
  const locale = useLocale();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const variant = featured ? "primary" : "outline";
  const billingPath = `/${locale}/app/settings?onglet=billing`;
  if (!signedIn || !isPlan(plan)) {
    const suite = isPlan(plan) ? `${billingPath}&formule=${plan}` : billingPath;
    return (
      <Button asChild variant={variant} className="mt-8 w-full">
        <Link href={{ pathname: "/inscription", query: { suite } }}>{t("subscribe")}</Link>
      </Button>
    );
  }
  async function subscribe() {
    if (!isPlan(plan)) return;
    setBusy(true);
    setError(null);
    try {
      navigation.go(await startCheckout({ plan }));
    } catch (e) {
      if (e instanceof BillingError && e.code === "already_subscribed") {
        navigation.go(billingPath);
        return;
      }
      setError(e instanceof BillingError && e.code === "billing_unavailable" ? tb("billing_unavailable") : tb("generic"));
      setBusy(false);
    }
  }
  return (
    <div className="mt-8 flex flex-col gap-2">
      <Button variant={variant} className="w-full" onClick={subscribe} disabled={busy} aria-busy={busy || undefined}>
        {t("subscribe")}
      </Button>
      {error && <p role="alert" className="text-sm text-danger-ink">{error}</p>}
    </div>
  );
}
```

Dans `web/src/components/landing/Pricing.tsx`, remplacer le bloc `<Button asChild variant={top ? "primary" : "outline"}
className="mt-8 w-full">…</Button>` par
`<SubscribeButton plan={p.key ?? planKey(p.name)} signedIn={signedIn} featured={top} />` (clé de la formule fournie
par `/landing` depuis la tâche 10 ; `planKey` ne sert plus que de repli) — import `SubscribeButton from
"./SubscribeButton"` ; retirer les imports `Button` et `Link` s'ils ne servent plus. Ne pas toucher aux fichiers de
messages : les clés `landing.pricing.cta`/`open` devenues inutiles sont retirées à la tâche 15. Dans
`LandingPage.test.tsx`, la constante `PLANS` reçoit les clés (`key: "decouverte"`, …).

- [ ] **Étape 9 : page « Merci »** — `web/src/components/app/billing/CheckoutWait.tsx` :

```tsx
"use client";
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { CheckCircle2, Clock, Loader2, SearchX } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { BillingError, checkoutDone } from "@/lib/billing";

const POLL_MS = 2000;
const SLOW_MS = 30_000;

/** Après Stripe Checkout : les crédits ne sont jamais accordés au retour, on attend le webhook (GET
 *  /billing/checkout-status toutes les 2 s) ; au bout de 30 s, le délai est affiché et l'attente continue. */
export default function CheckoutWait({ sessionId }: { sessionId: string | null }) {
  const t = useTranslations("billing.success");
  const [state, setState] = useState<"waiting" | "slow" | "done" | "missing">(sessionId ? "waiting" : "missing");
  useEffect(() => {
    if (!sessionId) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    async function tick() {
      try {
        if (await checkoutDone(sessionId as string)) {
          if (!stopped) setState("done");
          return;
        }
      } catch (e) {
        if (e instanceof BillingError && e.code === "unknown_session") {
          if (!stopped) setState("missing");
          return;
        }
      }
      if (stopped) return;
      if (Date.now() - started >= SLOW_MS) setState("slow");
      timer = setTimeout(tick, POLL_MS);
    }
    void tick();
    return () => { stopped = true; clearTimeout(timer); };
  }, [sessionId]);
  const Icon = { waiting: Loader2, slow: Clock, done: CheckCircle2, missing: SearchX }[state];
  return (
    <div role="status" aria-live="polite" className="flex flex-col items-start gap-4 rounded-lg border border-border bg-surface p-6">
      <p className="flex items-start gap-3 text-ink">
        <Icon aria-hidden="true" className={state === "waiting" ? "mt-0.5 size-5 shrink-0 animate-spin text-accent-ink"
          : state === "done" ? "mt-0.5 size-5 shrink-0 text-success-ink" : "mt-0.5 size-5 shrink-0 text-ink-muted"} />
        <span>{t(state)}</span>
      </p>
      {state !== "waiting" && (
        <Button asChild variant={state === "done" ? "primary" : "outline"}>
          <Link href={{ pathname: "/app/settings", query: { onglet: "billing" } }}>{t("back")}</Link>
        </Button>
      )}
    </div>
  );
}
```

`web/src/app/[locale]/app/billing/success/page.tsx` :

```tsx
import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import CheckoutWait from "@/components/app/billing/CheckoutWait";
import PageHeader from "@/components/app/PageHeader";
import type { Locale } from "@/i18n/routing";
import { sessionUser } from "@/lib/session";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ session_id?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "billing.success" });
  return { title: t("title") };
}

// retour de Stripe Checkout : session vérifiée (sessionUser), crédits confirmés par le webhook (CheckoutWait)
export default async function CheckoutSuccess({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [, t, { session_id }] = await Promise.all([sessionUser(), getTranslations("billing.success"), searchParams]);
  return (
    <div className="mx-auto flex w-full max-w-xl flex-col gap-6">
      <PageHeader title={t("title")} />
      <CheckoutWait sessionId={typeof session_id === "string" && session_id ? session_id : null} />
    </div>
  );
}
```

- [ ] **Étape 10 : lancer les tests et les types**

`docker compose run --rm web npm test` puis `docker compose run --rm web npx tsc --noEmit` — attendu : tout passe
(dont `rules.test.ts` : tokens de couleur seulement, liens par `@/i18n/navigation`).

- [ ] **Étape 11 : commit**

```bash
git add web/src/components/app/billing web/src/components/landing/SubscribeButton.tsx \
  web/src/components/landing/Pricing.tsx web/src/components/landing/LandingPage.test.tsx web/src/lib/settings.ts \
  "web/src/app/[locale]/app/settings/page.tsx" "web/src/app/[locale]/app/billing/success/page.tsx"
git commit -m "feat(web): facturation, abonnement depuis les tarifs et page de confirmation"
```

---

### Tâche 12 : site — solde dans la barre latérale, entrées « Nouvelle vidéo » et facturation

**Dépend de :** tâche 10. **Parallèle avec :** tâches 11 et 13.

**Fichiers :**
- Modifier : `web/src/lib/navigation.ts`, `web/src/lib/navigation.test.ts`,
  `web/src/components/app/AppSidebar.tsx`, `web/src/components/app/AppSidebar.test.tsx`,
  `web/src/components/app/AppShell.tsx`, `web/src/app/[locale]/app/layout.tsx`

**Interfaces :**
- Consomme : `Balance` (`@/lib/billing`), `getBalance()` (`@/lib/session`, tâche 10), messages `billing.sidebar.*`.
- Produit : `NavItem.query?: Record<string, string>` ; entrée `newVideo` → `/app/clips?ajouter=1` (la tâche 13 ouvre
  la fenêtre d'ajout sur ce paramètre) ; entrée `billing` → `/app/settings?onglet=billing` ; `AppShell`/`AppSidebar` prennent
  `balance?: Balance | null`.

- [ ] **Étape 1 : tests (ils échouent)**

`web/src/lib/navigation.test.ts` : remplacer le test des entrées « bientôt » par :

```ts
it("les entrées « bientôt » n'ont pas d'adresse, les autres en ont une", () => {
  for (const i of NAV_ITEMS) expect(i.soon ? i.href === null : i.href !== null).toBe(true);
  expect(NAV_ITEMS.find((i) => i.key === "newVideo")).toMatchObject({ href: "/app/clips", query: { ajouter: "1" } });
  expect(NAV_ITEMS.find((i) => i.key === "billing")).toMatchObject({ href: "/app/settings", query: { onglet: "billing" } });
});

it("une entrée avec paramètre n'est jamais l'entrée active (Mes clips, Paramètres le restent)", () => {
  expect(activeItem("/app/clips")?.key).toBe("clips");
  expect(activeItem("/app/settings")?.key).toBe("settings");
});
```

`web/src/components/app/AppSidebar.test.tsx` :
1. Le faux `Link` rend les adresses objet :
   `Link: ({ href, children, ...rest }: { href: string | { pathname: string; query?: Record<string, string> }; children: React.ReactNode }) => <a href={typeof href === "string" ? href : \`${href.pathname}?${new URLSearchParams(href.query)}\`} {...rest}>{children}</a>,`
2. `renderSidebar` accepte `balance` (défaut `null`) et le passe : `<AppSidebar user={user} balance={balance} />`.
3. Dans « navigation déclarée », remplacer la boucle des boutons par
   `for (const name of [/Campaigns/, /Twitch/]) expect(screen.getByRole("button", { name })).toBeTruthy();` et
   ajouter `expect(screen.getByRole("link", { name: "New video" }).getAttribute("href")).toBe("/app/clips?ajouter=1");`
   et `expect(screen.getByRole("link", { name: "Plan & credits" }).getAttribute("href")).toBe("/app/settings?onglet=billing");`.
4. Ajouter :

```tsx
it("solde toujours visible : lien vers la facturation, « Sans limite » pour un compte bêta", () => {
  renderSidebar({ balance: { monthly: 100, pack: 20, total: 120, unlimited: false } });
  const link = screen.getByRole("link", { name: "Solde : 120 crédits, voir la facturation" });
  expect(link.getAttribute("href")).toBe("/app/settings?onglet=billing");
  expect(link.textContent).toContain("120 crédits");
  cleanup();
  renderSidebar({ balance: { monthly: 0, pack: 0, total: 0, unlimited: true } });
  expect(screen.getByRole("link", { name: "Solde : Sans limite, voir la facturation" })).toBeTruthy();
  cleanup();
  renderSidebar({ balance: null });
  expect(screen.queryByRole("link", { name: /Solde/ })).toBeNull();
});
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm web npm test -- src/lib/navigation.test.ts src/components/app/AppSidebar.test.tsx` —
attendu : échecs (entrées encore « bientôt », pas de solde).

- [ ] **Étape 3 : navigation** — `web/src/lib/navigation.ts` :

```ts
export interface NavItem {
  key: string; href: "/app" | "/app/clips" | "/app/settings" | "/app/help" | null;
  /** paramètres d'adresse (ex. onglet) : l'entrée mène à une vue d'une page, elle n'est jamais l'entrée active */
  query?: Record<string, string>;
  icon: LucideIcon; group: NavGroup; soon?: true;
}
```

Entrées : `{ key: "newVideo", href: "/app/clips", query: { ajouter: "1" }, icon: Upload, group: "main" }` et
`{ key: "billing", href: "/app/settings", query: { onglet: "billing" }, icon: CreditCard, group: "account" }`
(retirer `soon: true`). Dans `activeItem`, filtrer `i.href && !i.query && (…)`.

- [ ] **Étape 4 : solde côté serveur** — `getBalance` existe dans `@/lib/session` (tâche 10).
`web/src/app/[locale]/app/layout.tsx` : après `const user = await requireUser(path, locale);`, ajouter
`const balance = await getBalance();` (import depuis `@/lib/session`) et passer `balance={balance}` à `AppShell`.

`AppShell.tsx` : prop `balance?: Balance | null` (défaut `null`, `import type { Balance } from "@/lib/billing"`),
transmise à `<AppSidebar user={user} balance={balance} />`. Après un ajout de vidéo, `router.refresh()` (tâche 13)
relance la mise en page serveur : le solde affiché suit.

- [ ] **Étape 5 : barre latérale** — `web/src/components/app/AppSidebar.tsx` :
- `LinkItem` : `<Link href={item.query ? { pathname: href, query: item.query } : href} …>`.
- ajouter (imports `Coins` de `lucide-react`, `type Balance` de `@/lib/billing`) :

```tsx
/** Solde de crédits, toujours visible (icône seule quand la barre est repliée), lien vers la facturation. */
function CreditsItem({ balance }: { balance: Balance }) {
  const t = useTranslations("billing.sidebar");
  const { setOpenMobile } = useSidebar();
  const label = balance.unlimited ? t("unlimited") : t("credits", { count: balance.total });
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <SidebarMenuButton asChild tooltip={label} className="text-ink-muted hover:text-ink">
          <Link href={{ pathname: "/app/settings", query: { onglet: "billing" } }} aria-label={t("label", { balance: label })}
            onClick={() => setOpenMobile(false)}>
            <Coins aria-hidden="true" />
            <span className="tabular-nums">{label}</span>
          </Link>
        </SidebarMenuButton>
      </SidebarMenuItem>
    </SidebarMenu>
  );
}
```

- `AppSidebar({ user, balance = null }: { user: Identity; balance?: Balance | null })` ; dans `SidebarFooter`,
  avant `<NavUser user={user} />` : `{balance && <CreditsItem balance={balance} />}`.

- [ ] **Étape 6 : lancer les tests et les types**

`docker compose run --rm web npm test` puis `docker compose run --rm web npx tsc --noEmit` — attendu : tout passe
(adapter `AppShell.test.tsx` / `layout.test.tsx` seulement si leurs faux modules doivent fournir `getBalance`).

- [ ] **Étape 7 : commit**

```bash
git add web/src/lib/navigation.ts web/src/lib/navigation.test.ts \
  web/src/components/app/AppSidebar.tsx web/src/components/app/AppSidebar.test.tsx \
  web/src/components/app/AppShell.tsx "web/src/app/[locale]/app/layout.tsx"
git commit -m "feat(web): solde de crédits dans la barre latérale"
```

---
### Tâche 13 : site — fenêtre « Ajouter une vidéo » (tableau de bord, Mes clips)

**Dépend de :** tâche 10. **Parallèle avec :** tâches 11 et 12.

**Fichiers :**
- Créer : `web/src/components/app/video/AddVideoDialog.tsx`, `web/src/components/app/video/AddVideoDialog.test.tsx`,
  `web/src/components/app/video/AddVideoButton.tsx`
- Modifier : `web/src/app/[locale]/app/page.tsx`, `web/src/app/[locale]/app/page.test.tsx`,
  `web/src/app/[locale]/app/clips/page.tsx`

**Interfaces :**
- Consomme : `@/lib/videos`, `@/lib/timecode`, `fetchBalance`/`Balance` (`@/lib/billing`), messages `addVideo.*`,
  `dashboard.creditsMonthly/creditsPacks` (tâche 10) ; paramètre `?ajouter=1` de Mes clips (tâche 12).
- Produit : `AddVideoButton({ defaultOpen? })`, `AddVideoDialog({ open, onOpenChange })` ;
  `data-testid="balance-after"` (utilisé par l'e2e).

- [ ] **Étape 1 : tests (ils échouent)** — `web/src/components/app/video/AddVideoDialog.test.tsx` :

```tsx
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const router = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("@/i18n/navigation", () => ({
  useRouter: () => router,
  Link: ({ children, href }: { children: React.ReactNode; href: unknown }) => <a href={JSON.stringify(href)}>{children}</a>,
}));
const videos = vi.hoisted(() => ({ probeUrl: vi.fn(), uploadFile: vi.fn(), addVideo: vi.fn(),
  fetchProfiles: vi.fn(async () => ["default", "twitch"]) }));
vi.mock("@/lib/videos", async (orig) => ({ ...(await orig<typeof import("@/lib/videos")>()), ...videos }));
const billing = vi.hoisted(() => ({ fetchBalance: vi.fn() }));
vi.mock("@/lib/billing", async (orig) => ({ ...(await orig<typeof import("@/lib/billing")>()), ...billing }));

import { AddVideoError } from "@/lib/videos";
import AddVideoDialog from "./AddVideoDialog";

afterEach(() => { cleanup(); vi.clearAllMocks(); });
const onOpenChange = vi.fn();
const view = () => render(
  <NextIntlClientProvider locale="fr" messages={fr}><AddVideoDialog open onOpenChange={onOpenChange} /></NextIntlClientProvider>);
const PROBE = { url: "https://www.twitch.tv/videos/1", title: "Rediff", channel: "streamer", duration_s: 600.4,
                thumbnail: null, profile: "twitch" };

it("lien → aperçu (profil deviné) → plage → coût et solde après → ajout", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.addVideo.mockResolvedValue({ id: 9, state: "queued", title: "Rediff", existing: false, credits_reserved: 2 });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://www.twitch.tv/videos/1" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(await screen.findByText("Rediff")).toBeTruthy();
  expect((screen.getByLabelText("Profil") as HTMLSelectElement).value).toBe("twitch");
  expect((screen.getByLabelText("Fin") as HTMLInputElement).value).toBe("00:10:00");
  fireEvent.change(screen.getByLabelText("Début"), { target: { value: "00:01:00" } });
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "00:02:30" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("2 crédits")).toBeTruthy();
  expect(screen.getByTestId("balance-after").textContent).toBe("18");
  fireEvent.click(screen.getByRole("button", { name: "Ajouter la vidéo" }));
  await waitFor(() => expect(videos.addVideo).toHaveBeenCalledWith({
    url: "https://www.twitch.tv/videos/1", profile: "twitch", start_s: 60, end_s: 150 }));
  expect(toast.success).toHaveBeenCalledWith("Vidéo ajoutée : tes clips arriveront d'ici quelques minutes.");
  expect(router.refresh).toHaveBeenCalled();
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("vidéo entière : ni début ni fin envoyés", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.addVideo.mockResolvedValue({ id: 9, state: "queued", title: "Rediff", existing: false, credits_reserved: 11 });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("11 crédits")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Ajouter la vidéo" }));
  await waitFor(() => expect(videos.addVideo).toHaveBeenCalledWith({ url: PROBE.url, profile: "twitch" }));
});

it("solde insuffisant : bouton désactivé, liens vers les formules et les packs", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 0, pack: 3, total: 3, unlimited: false });
  videos.probeUrl.mockResolvedValue(PROBE);
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("Solde insuffisant : il te manque 8 crédits.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Ajouter la vidéo" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByRole("link", { name: "Voir les formules" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Acheter des crédits" })).toBeTruthy();
});

it("compte sans limite : rien de débité, ajout possible", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 0, pack: 0, total: 0, unlimited: true });
  videos.probeUrl.mockResolvedValue(PROBE);
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("Compte sans limite : rien ne sera débité.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Ajouter la vidéo" }) as HTMLButtonElement).disabled).toBe(false);
});

it("plage invalide : message, pas d'étape suivante ; erreur d'aperçu traduite", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockRejectedValueOnce(new AddVideoError("private")).mockResolvedValue(PROBE);
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Cette vidéo est privée : rends-la publique ou envoie le fichier.");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "00:00:05" } });
  expect(screen.getByRole("alert").textContent).toBe("La plage doit commencer avant sa fin et durer au moins 10 secondes.");
  expect((screen.getByRole("button", { name: "Continuer" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "dix" } });
  expect(screen.getByRole("alert").textContent).toBe("Format attendu : hh:mm:ss.");
});

it("fichier : progression de l'envoi puis aperçu", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  let report: (f: number) => void = () => {};
  let finish: (v: unknown) => void = () => {};
  videos.uploadFile.mockImplementation((_file: File, onProgress: (f: number) => void) => {
    report = onProgress;
    return new Promise((resolve) => { finish = resolve; });
  });
  view();
  fireEvent.mouseDown(screen.getByRole("tab", { name: "Fichier" }), { button: 0 });   // Radix active un onglet au mousedown
  const file = new File(["x"], "talk.mp4", { type: "video/mp4" });
  fireEvent.change(screen.getByLabelText("Fichier vidéo"), { target: { files: [file] } });
  await waitFor(() => expect(videos.uploadFile).toHaveBeenCalled());
  report(0.42);
  expect((await screen.findByRole("progressbar")).getAttribute("aria-valuenow")).toBe("42");
  finish({ upload_id: "a.mp4", filename: "talk.mp4", duration_s: 12 });
  expect(await screen.findByText("talk.mp4")).toBeTruthy();
  expect((screen.getByLabelText("Fin") as HTMLInputElement).value).toBe("00:00:12");
});
```

Dans `web/src/app/[locale]/app/page.test.tsx` :
- `apiGet: vi.fn(async (path: string) => ({ status: 200, data: path === "/billing/balance"
  ? { monthly: 120, pack: 30, total: 150, unlimited: false } : [] })),`
- ajouter `vi.mock("@/components/app/video/AddVideoButton", () => ({ default: () => null }));`
- ajouter un test :

```tsx
it("carte Crédits : solde réel (mois et packs)", async () => {
  const tree = JSON.stringify(await render(), (_k, v) => (typeof v === "function" ? undefined : v));
  expect(tree).toContain('"value":"150"');
  expect(tree).toContain('"badge":"creditsMonthly"');
});
```

(le faux `getTranslations` renvoie la clé : le badge vaut `creditsMonthly`.)

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm web npm test -- src/components/app/video "src/app/[locale]/app/page.test.tsx"` — attendu :
composant absent, carte Crédits encore « Illimité ».

- [ ] **Étape 3 : `AddVideoDialog.tsx`**

```tsx
"use client";
import { useEffect, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Link, useRouter } from "@/i18n/navigation";
import { type Balance, fetchBalance } from "@/lib/billing";
import { formatTimecode, minutesFor, parseTimecode } from "@/lib/timecode";
import { AddVideoError, addVideo, fetchProfiles, MIN_RANGE_S, probeUrl, uploadFile } from "@/lib/videos";

type Source =
  | { kind: "url"; url: string; title: string; duration: number; profile: string }
  | { kind: "upload"; uploadId: string; title: string; duration: number; profile: string };
type Step = "source" | "preview" | "confirm";
type Range = { start: number; end: number; minutes: number } | { error: "bad_time" | "bad_range" };

const FIELD = "min-h-10 w-full rounded-md border border-border-strong bg-canvas px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-focus";

/** Ajout d'une vidéo en trois étapes : source (lien ou fichier, barre de progression de l'envoi), aperçu (titre,
 *  durée, plage hh:mm:ss, profil deviné), confirmation (coût, solde après ; bouton désactivé si le solde manque). */
export default function AddVideoDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("addVideo");
  const router = useRouter();
  const [step, setStep] = useState<Step>("source");
  const [mode, setMode] = useState<"url" | "file">("url");
  const [url, setUrl] = useState("");
  const [source, setSource] = useState<Source | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [startText, setStartText] = useState("00:00:00");
  const [endText, setEndText] = useState("");
  const [profile, setProfile] = useState("default");
  const [profiles, setProfiles] = useState<string[]>(["default"]);
  const [balance, setBalance] = useState<Balance | null>(null);

  useEffect(() => {
    if (!open) return;
    fetchProfiles().then(setProfiles).catch(() => setProfiles(["default"]));
    fetchBalance().then(setBalance).catch(() => setBalance(null));   // inconnu : l'API tranchera (402)
  }, [open]);

  const message = (e: unknown) => {
    const code = e instanceof AddVideoError ? e.code : "generic";
    return t.has(`errors.${code}`) ? t(`errors.${code}` as "errors.generic") : t("errors.generic");
  };
  const label = (p: string) => (t.has(`profiles.${p}`) ? t(`profiles.${p}` as "profiles.default") : p);

  function reset() {
    setStep("source"); setSource(null); setUrl(""); setProgress(null); setError(null); setBusy(false);
    setStartText("00:00:00"); setEndText("");
  }
  function change(next: boolean) {
    if (!next && busy) return;            // pas de fermeture pendant un envoi
    if (!next) reset();
    onOpenChange(next);
  }
  function ready(s: Source) {
    setSource(s); setProfile(s.profile); setStartText("00:00:00"); setEndText(formatTimecode(s.duration));
    setError(null); setStep("preview");
  }

  async function checkUrl() {
    setBusy(true); setError(null);
    try {
      const p = await probeUrl(url.trim());
      ready({ kind: "url", url: p.url, title: p.title ?? p.url, duration: p.duration_s, profile: p.profile });
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  async function sendFile(file: File) {
    setBusy(true); setError(null); setProgress(0);
    try {
      const up = await uploadFile(file, setProgress);
      ready({ kind: "upload", uploadId: up.upload_id, title: up.filename, duration: up.duration_s, profile: "default" });
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false); setProgress(null);
    }
  }

  const range = useMemo<Range | null>(() => {
    if (!source) return null;
    const start = parseTimecode(startText), endValue = parseTimecode(endText);
    if (start === null || endValue === null) return { error: "bad_time" };
    // fin affichée à la seconde inférieure : la laisser telle quelle garde la vidéo jusqu'au bout
    const end = endValue >= Math.floor(source.duration) ? source.duration : endValue;
    if (start >= end || end - start < MIN_RANGE_S) return { error: "bad_range" };
    return { start, end, minutes: minutesFor(end - start) };
  }, [source, startText, endText]);
  const valid = range !== null && !("error" in range) ? range : null;
  const missing = valid && balance && !balance.unlimited ? Math.max(0, valid.minutes - balance.total) : 0;

  async function confirm() {
    if (!source || !valid) return;
    setBusy(true); setError(null);
    try {
      const res = await addVideo({
        ...(source.kind === "url" ? { url: source.url } : { upload_id: source.uploadId }), profile,
        ...(valid.start > 0 ? { start_s: valid.start } : {}), ...(valid.end < source.duration ? { end_s: valid.end } : {}),
      });
      toast.success(res.existing ? t("existing") : t("added"));
      reset();
      onOpenChange(false);
      router.refresh();                   // listes et solde de la barre latérale à jour
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }

  const steps: Step[] = ["source", "preview", "confirm"];
  const alert = error ?? (step === "preview" && range && "error" in range ? t(`errors.${range.error}`) : null);
  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("stepOf", { n: steps.indexOf(step) + 1, name: t(`steps.${step}`) })}</DialogDescription>
        </DialogHeader>

        {step === "source" && (
          <Tabs value={mode} onValueChange={(v) => { setMode(v as "url" | "file"); setError(null); }}>
            <TabsList className="w-full">
              <TabsTrigger value="url" className="flex-1" disabled={busy}>{t("link")}</TabsTrigger>
              <TabsTrigger value="file" className="flex-1" disabled={busy}>{t("file")}</TabsTrigger>
            </TabsList>
            <TabsContent value="url" className="mt-4 flex flex-col gap-2">
              <Label htmlFor="add-url">{t("urlLabel")}</Label>
              <Input id="add-url" type="url" inputMode="url" autoComplete="off" placeholder="https://…" value={url}
                onChange={(e) => setUrl(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && url.trim()) void checkUrl(); }} />
              <p className="text-xs text-ink-muted">{busy ? t("checking") : t("urlHint")}</p>
            </TabsContent>
            <TabsContent value="file" className="mt-4 flex flex-col gap-2">
              <Label htmlFor="add-file">{t("fileLabel")}</Label>
              <Input id="add-file" type="file" accept=".mp4,.mov,.mkv,.webm,video/mp4,video/quicktime,video/x-matroska,video/webm"
                disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; if (f) void sendFile(f); }} />
              <p className="text-xs text-ink-muted">{t("fileHint")}</p>
              {progress !== null && (
                <div className="flex flex-col gap-1">
                  <div role="progressbar" aria-label={t("uploadingLabel")} aria-valuemin={0} aria-valuemax={100}
                    aria-valuenow={Math.round(progress * 100)} className="h-2 overflow-hidden rounded-full bg-surface-raised">
                    <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${Math.round(progress * 100)}%` }} />
                  </div>
                  <p className="text-xs text-ink-muted tabular-nums">{t("uploading", { pct: Math.round(progress * 100) })}</p>
                </div>
              )}
            </TabsContent>
          </Tabs>
        )}

        {step === "preview" && source && (
          <div className="flex flex-col gap-4">
            <div className="min-w-0">
              <p className="font-medium break-words text-ink">{source.title}</p>
              <p className="text-sm text-ink-muted">{t("duration", { duration: formatTimecode(source.duration) })}</p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="add-start">{t("start")}</Label>
                <Input id="add-start" inputMode="numeric" value={startText} onChange={(e) => setStartText(e.target.value)} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="add-end">{t("end")}</Label>
                <Input id="add-end" inputMode="numeric" value={endText} onChange={(e) => setEndText(e.target.value)} />
              </div>
            </div>
            <p className="text-xs text-ink-muted">{t("rangeHint")}</p>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="add-profile">{t("profile")}</Label>
              <select id="add-profile" className={FIELD} value={profile} onChange={(e) => setProfile(e.target.value)}>
                {[...new Set([...profiles, profile])].map((p) => <option key={p} value={p}>{label(p)}</option>)}
              </select>
            </div>
          </div>
        )}

        {step === "confirm" && valid && (
          <div className="flex flex-col gap-3">
            <dl className="grid grid-cols-2 gap-3">
              <div className="rounded-lg border border-border bg-canvas p-3">
                <dt className="text-xs text-ink-muted">{t("cost")}</dt>
                <dd className="font-heading text-lg font-semibold text-ink">{t("costValue", { count: valid.minutes })}</dd>
              </div>
              {balance && !balance.unlimited && (
                <div className="rounded-lg border border-border bg-canvas p-3">
                  <dt className="text-xs text-ink-muted">{t("balanceAfter")}</dt>
                  <dd data-testid="balance-after" className="font-heading text-lg font-semibold tabular-nums text-ink">
                    {Math.max(0, balance.total - valid.minutes)}
                  </dd>
                </div>
              )}
            </dl>
            {balance?.unlimited && <p className="text-sm text-info-ink">{t("unlimited")}</p>}
            {missing > 0 && (
              <div className="flex flex-col gap-2">
                <p className="text-sm text-warning-ink">{t("insufficient", { count: missing })}</p>
                <div className="flex flex-wrap gap-2">
                  <Button asChild variant="outline" size="sm">
                    <Link href={{ pathname: "/app/settings", query: { onglet: "billing" } }}>{t("seePlans")}</Link>
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <Link href={{ pathname: "/app/settings", query: { onglet: "billing" } }}>{t("buyCredits")}</Link>
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}

        {alert && <p role="alert" className="text-sm text-danger-ink">{alert}</p>}

        <DialogFooter className="flex-col-reverse gap-2 sm:flex-row">
          {step !== "source" && (
            <Button variant="outline" disabled={busy} onClick={() => { setError(null); setStep(step === "confirm" ? "preview" : "source"); }}>
              {t("back")}
            </Button>
          )}
          {step === "source" && mode === "url" && (
            <Button disabled={busy || !url.trim()} aria-busy={busy || undefined} onClick={() => void checkUrl()}>{t("continue")}</Button>
          )}
          {step === "preview" && (
            <Button disabled={!valid} onClick={() => { setError(null); setStep("confirm"); }}>{t("continue")}</Button>
          )}
          {step === "confirm" && (
            <Button disabled={busy || missing > 0} aria-busy={busy || undefined} onClick={() => void confirm()}>{t("confirm")}</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
```

Le style en ligne `width: …%` de la barre de progression est une dimension, pas une couleur (règles respectées).

- [ ] **Étape 4 : bouton** — `web/src/components/app/video/AddVideoButton.tsx` :

```tsx
"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import AddVideoDialog from "./AddVideoDialog";

/** Bouton « Ajouter une vidéo » et sa fenêtre ; `defaultOpen` : ouverte d'emblée (Mes clips?ajouter=1). */
export default function AddVideoButton({ defaultOpen = false }: { defaultOpen?: boolean }) {
  const t = useTranslations("addVideo");
  const [open, setOpen] = useState(defaultOpen);
  return (
    <>
      <Button onClick={() => setOpen(true)}><Plus aria-hidden="true" />{t("open")}</Button>
      <AddVideoDialog open={open} onOpenChange={setOpen} />
    </>
  );
}
```

- [ ] **Étape 5 : tableau de bord** — `web/src/app/[locale]/app/page.tsx` :
- imports : `AddVideoButton from "@/components/app/video/AddVideoButton"`, `Coins` (lucide-react),
  `type Balance` de `@/lib/billing` ;
- `Promise.all` : ajouter `apiGet<Balance>("/billing/balance")` (→ `{ data: balance }`) ;
- `PageHeader` : `actions={<AddVideoButton />}` ; `EmptyState` : `action={<AddVideoButton />}` ;
- carte Crédits :

```tsx
        {balance && !balance.unlimited ? (
          <StatCard label={t("statCredits")} value={String(balance.total)} icon={Coins}
            badge={t("creditsMonthly", { count: balance.monthly })} footer={t("creditsPacks", { count: balance.pack })} />
        ) : (
          <StatCard label={t("statCredits")} value={t("creditsValue")} icon={InfinityIcon}
            badge={t("creditsBadge")} footer={t("creditsFoot")} />
        )}
```

(`creditsValue`/`creditsBadge`/`creditsFoot` restent pour les comptes sans limite et si le solde est illisible.)

- [ ] **Étape 6 : Mes clips** — `web/src/app/[locale]/app/clips/page.tsx` :
- `searchParams: Promise<{ etat?: string | string[]; ajouter?: string | string[] }>` ; lire `ajouter` avec `etat` ;
- `PageHeader` : `actions={<AddVideoButton defaultOpen={ajouter === "1"} />}` ; `EmptyState` (aucune vidéo) :
  `action={<AddVideoButton />}`.

- [ ] **Étape 7 : lancer les tests et les types**

`docker compose run --rm web npm test` puis `docker compose run --rm web npx tsc --noEmit` — attendu : tout passe.

- [ ] **Étape 8 : commit**

```bash
git add web/src/components/app/video "web/src/app/[locale]/app/page.tsx" "web/src/app/[locale]/app/page.test.tsx" \
  "web/src/app/[locale]/app/clips/page.tsx"
git commit -m "feat(web): ajout de vidéo par lien ou fichier, plage et coût"
```

---
### Tâche 14 : e2e — facturation, ajout de vidéo, parcours Checkout ; matrice et Lighthouse

**Dépend de :** toutes les tâches précédentes (pile de dev relancée : `docker compose up -d --build` puis
`docker compose restart api worker-io worker-gpu`).

**Fichiers :**
- Créer : `web/e2e/fixtures/court.mp4`, `web/e2e/test_billing.py`, `web/e2e/test_add_video.py`,
  `web/e2e/test_checkout.py`
- Modifier : `web/e2e/helpers.py`, `web/e2e/pages.py`, `web/e2e/pytest.ini`, `web/e2e/lighthouse/run.mjs`,
  `compose.yaml`

**Interfaces :**
- Consomme : `POST /admin/credits/{email}`, `GET /admin/credits/{email}`, `DELETE /admin/videos/{id}` (tâche 9),
  `data-testid` `balance-*` (tâche 11) et `balance-after` (tâche 13), service `stripe-cli` (tâche 6).
- Produit : aides `give_credits(email, delta)`, `delete_video(video_id)` ; marqueur pytest `stripe` (parcours réel en
  mode test, lancé seulement avec `E2E_STRIPE=1`).

- [ ] **Étape 1 : vidéo de test** — générer une vidéo de 12 s, légère, versionnée avec les e2e :

```bash
mkdir -p web/e2e/fixtures
docker compose run --rm test ffmpeg -v error -y -f lavfi -i testsrc2=size=320x180:rate=25:duration=12 \
  -f lavfi -i sine=frequency=440:duration=12 -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest web/e2e/fixtures/court.mp4
ls -l web/e2e/fixtures/court.mp4     # quelques centaines de Ko au plus
```

- [ ] **Étape 2 : aides et configuration**

`web/e2e/helpers.py`, ajouter :

```python
def give_credits(email: str, delta: int) -> dict:
    """Ajuste les crédits (pool des packs) d'un compte jetable par l'administration."""
    return api("POST", f"/admin/credits/{urllib.parse.quote(email)}", {"delta": delta, "pool": "pack", "note": "e2e"})


def delete_video(video_id: int) -> None:
    """Supprime une vidéo ajoutée par un test (le pipeline ne la traite pas jusqu'au bout)."""
    try:
        api("DELETE", f"/admin/videos/{video_id}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
```

`web/e2e/pytest.ini`, sous `markers =`, ajouter la ligne
`    stripe: parcours Stripe Checkout réel (mode test, service stripe-cli) ; lancé seulement si E2E_STRIPE=1`.

`compose.yaml`, service `e2e`, `environment` : ajouter `E2E_STRIPE: ${E2E_STRIPE:-0}`.

`web/e2e/pages.py`, ajouter à `PAGES` :

```python
    ("parametres-facturation", "/fr/app/settings?onglet=billing", "/en/app/settings?onglet=billing", "session", None),
    ("merci", "/fr/app/billing/success", "/en/app/billing/success", "session", '[role="status"]'),
```

`web/e2e/lighthouse/run.mjs` :
1. Dans `PAGES`, ajouter `{ locale: "fr", path: "/fr/app/settings?onglet=billing", auth: true },` et
   `{ locale: "en", path: "/en/app/billing/success", auth: true },`.
2. Remplacer la vérification de redirection `if (new URL(lhr.finalDisplayedUrl).pathname !== path) {` par
   `const shown = new URL(lhr.finalDisplayedUrl); if (shown.pathname + shown.search !== path) {` (les adresses avec
   paramètres sont comparées en entier).

- [ ] **Étape 3 : facturation** — `web/e2e/test_billing.py` :

```python
"""Facturation : soldes et historique après un ajustement de l'administration, solde dans la barre latérale,
formules (ou paiement indisponible), achat de crédits réservé aux abonnés ; version anglaise."""
import re

from playwright.sync_api import expect, sync_playwright

from helpers import disposable_account, give_credits, log_in, wait_hydrated


def test_billing_tab_shows_balances_history_and_sidebar():
    with disposable_account() as (email, _), sync_playwright() as p:
        give_credits(email, 50)
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        log_in(page, email, suite="/fr/app/settings?onglet=billing")
        wait_hydrated(page)
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_role("heading", name="Facturation")).to_be_visible()
        expect(panel.get_by_test_id("balance-pack")).to_have_text("50")
        expect(panel.get_by_test_id("balance-total")).to_have_text("50")
        expect(panel.get_by_role("cell", name=re.compile("Ajustement"))).to_be_visible()
        expect(page.get_by_role("link", name="Solde : 50 crédits, voir la facturation")).to_be_visible()
        expect(panel.get_by_role("button", name="Acheter des crédits")).to_have_count(0)   # pas abonné
        panel.get_by_role("button", name="Choisir une formule").click()
        expect(panel.get_by_text(re.compile("Clippeur|Le paiement est indisponible"))).to_be_visible()


def test_billing_in_english_on_mobile():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 360, "height": 800})
        log_in(page, email, suite="/en/app/settings?onglet=billing", locale="en")
        wait_hydrated(page)
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_text("Monthly credits")).to_be_visible()
        expect(panel.get_by_text("No activity yet.")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
```

- [ ] **Étape 4 : ajout de vidéo** — `web/e2e/test_add_video.py` :

```python
"""Ajout de vidéo depuis le site : fichier envoyé en parties, plage, coût, solde après, débit visible dans la barre
latérale et l'historique ; solde insuffisant : ajout impossible, liens vers la facturation. La vidéo créée est
supprimée aussitôt (le pipeline ne la traite pas jusqu'au bout)."""
import re
import urllib.parse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from helpers import api, delete_video, disposable_account, give_credits, log_in, wait_hydrated

FIXTURE = str(Path(__file__).parent / "fixtures" / "court.mp4")


def _send_file(page):
    page.get_by_role("button", name="Ajouter une vidéo").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("tab", name="Fichier").click()
    dialog.get_by_label("Fichier vidéo").set_input_files(FIXTURE)
    expect(dialog.get_by_label("Fin")).to_have_value("00:00:12", timeout=60000)
    return dialog


def test_add_video_by_file_with_range():
    with disposable_account() as (email, _), sync_playwright() as p:
        give_credits(email, 5)
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        log_in(page, email)
        wait_hydrated(page)
        video_id = None
        try:
            dialog = _send_file(page)
            dialog.get_by_label("Début").fill("00:00:01")
            dialog.get_by_role("button", name="Continuer").click()
            expect(dialog.get_by_text("1 crédit", exact=True)).to_be_visible()
            expect(dialog.get_by_test_id("balance-after")).to_have_text("4")
            dialog.get_by_role("button", name="Ajouter la vidéo").click()
            expect(page.get_by_text(re.compile("Vidéo ajoutée"))).to_be_visible()
            expect(page.get_by_role("link", name="Solde : 4 crédits, voir la facturation")).to_be_visible()
            entries = api("GET", f"/admin/credits/{urllib.parse.quote(email)}")["entries"]
            assert (entries[0]["kind"], entries[0]["delta"]) == ("reserve", -1)
            video_id = entries[0]["video_id"]
        finally:
            if video_id:
                delete_video(video_id)


def test_not_enough_credits_blocks_and_links_to_billing():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 390, "height": 844})
        log_in(page, email, suite="/fr/app/clips?ajouter=1")
        wait_hydrated(page)
        dialog = page.get_by_role("dialog")                   # ouverte d'emblée par ?ajouter=1
        dialog.get_by_role("tab", name="Fichier").click()
        dialog.get_by_label("Fichier vidéo").set_input_files(FIXTURE)
        expect(dialog.get_by_label("Fin")).to_have_value("00:00:12", timeout=60000)
        dialog.get_by_role("button", name="Continuer").click()
        expect(dialog.get_by_text("Solde insuffisant : il te manque 1 crédit.")).to_be_visible()
        expect(dialog.get_by_role("button", name="Ajouter la vidéo")).to_be_disabled()
        dialog.get_by_role("link", name="Voir les formules").click()
        page.wait_for_url(re.compile(r"/fr/app/settings\?onglet=billing"))
```

- [ ] **Étape 5 : parcours Checkout réel (facultatif, mode test)** — `web/e2e/test_checkout.py` :

```python
"""Parcours Stripe Checkout jusqu'au webhook (mode test, carte 4242, service stripe-cli) : abonnement Clippeur →
page « Merci » confirmée → 600 crédits du mois ; puis pack de 100 crédits. Lancé seulement avec E2E_STRIPE=1
(clés de test dans .env, `docker compose --profile tools up -d stripe-cli`)."""
import os
import re

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import disposable_account, log_in, wait_hydrated

pytestmark = [pytest.mark.stripe,
              pytest.mark.skipif(os.environ.get("E2E_STRIPE") != "1", reason="E2E_STRIPE=1 requis (Stripe en mode test)")]


def _pay_with_test_card(page):
    page.wait_for_url(re.compile(r"checkout\.stripe\.com"), timeout=30000)
    page.locator("#cardNumber").fill("4242 4242 4242 4242")
    page.locator("#cardExpiry").fill("12 / 34")
    page.locator("#cardCvc").fill("123")
    page.locator("#billingName").fill("Test E2E")
    page.locator('[data-testid="hosted-payment-submit-button"]').click()
    page.wait_for_url(re.compile(r"/fr/app/billing/success\?session_id="), timeout=60000)
    expect(page.get_by_role("status")).to_contain_text("Paiement confirmé", timeout=60000)


def test_subscribe_then_buy_a_pack():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1280, "height": 900})
        log_in(page, email, suite="/fr/app/settings?onglet=billing")
        wait_hydrated(page)
        page.get_by_role("button", name="Choisir une formule").click()
        page.get_by_role("heading", name="Clippeur").locator("xpath=ancestor::li").get_by_role(
            "button", name="S'abonner").click()
        _pay_with_test_card(page)
        page.get_by_role("link", name="Voir ma facturation").click()
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_test_id("balance-monthly")).to_have_text("600")
        panel.get_by_role("button", name="Acheter des crédits").click()
        panel.get_by_text("100 crédits", exact=True).locator("xpath=ancestor::li").get_by_role("button", name="Acheter").click()
        _pay_with_test_card(page)
        page.get_by_role("link", name="Voir ma facturation").click()
        expect(page.get_by_role("tabpanel").get_by_test_id("balance-pack")).to_have_text("100")
```

Les sélecteurs de la page Stripe Checkout (`#cardNumber`, `#cardExpiry`, `#cardCvc`, `#billingName`, bouton
`hosted-payment-submit-button`) peuvent évoluer : s'ils ne correspondent plus lors de l'essai, les relever dans la
page (outils de développement) et les corriger ici. Les abonnements de test créés restent dans le compte Stripe de
test (sans effet réel) ; les annuler depuis le tableau de bord Stripe si besoin.

- [ ] **Étape 6 : lancer les e2e**

`docker compose up -d --build` puis `docker compose restart api worker-io worker-gpu` (code Python et migration
pris en compte), puis :
`E2E_PYTEST_ARGS='-m "not video and not matrix" test_billing.py test_add_video.py test_checkout.py' docker compose --profile tools run --rm e2e`
— attendu : `test_billing` et `test_add_video` passent, `test_checkout` est sauté. Puis la matrice des nouvelles
pages : `E2E_PYTEST_ARGS='-m matrix -k "facturation or merci"' docker compose --profile tools run --rm e2e` —
attendu : aucun débordement, aucune violation axe.

- [ ] **Étape 7 : commit**

```bash
git add web/e2e/fixtures/court.mp4 web/e2e/test_billing.py web/e2e/test_add_video.py web/e2e/test_checkout.py \
  web/e2e/helpers.py web/e2e/pages.py web/e2e/pytest.ini web/e2e/lighthouse/run.mjs compose.yaml
git commit -m "test(e2e): facturation, ajout de vidéo et parcours Stripe Checkout"
```

---

### Tâche 15 : documentation, vérification complète et essai avec l'utilisateur

**Dépend de :** toutes les tâches.

**Fichiers :**
- Modifier : `README.md`, `.env.example`, `config/landing.yaml` (commentaire), `web/messages/fr.json`,
  `web/messages/en.json` (clés devenues inutiles), `docs/superpowers/specs/2026-10-03-credits-stripe-design.md`
  (écarts assumés et constatés)

- [ ] **Étape 1 : `.env.example`** — ajouter à la fin :

```bash

# Paiement Stripe (mode test en local : compte « Clipy TEST », clés sk_test_…). À remplir par toi, jamais commité.
CF_STRIPE_SECRET_KEY=
# Secret de signature des webhooks relayés par le service stripe-cli :
#   docker compose --profile tools run --rm stripe-cli listen --print-secret
CF_STRIPE_WEBHOOK_SECRET=
# Adresse publique du site (retours de Stripe Checkout et du portail client)
CF_SITE_URL=http://localhost:3010
# Coût GPU estimé par heure de tâche GPU (≈ L4 RunPod), pour `clip usage` (remplacé par le coût réel en D2)
CF_GPU_EUR_PER_HOUR=0.64
# Essais de renouvellement seulement : horloge de test Stripe des nouveaux clients (clock_…), vide sinon
CF_STRIPE_TEST_CLOCK=
```

- [ ] **Étape 2 : README** — ajouter une section « Crédits et paiement » (après « Stockage ») :
- formules (Découverte 9 € / 120 crédits, Clippeur 29 € / 600, Pro 79 € / 2 000), packs (100 / 500 / 1 500 crédits à
  4,99 / 18,99 / 54,99 €, réservés aux abonnés, jamais remis à zéro), 1 crédit = 1 minute commencée de la plage,
  crédits du mois remis à zéro au renouvellement, consommés avant ceux des packs ; prix nets, TVA non applicable ;
- mise en route en mode test : clés dans `.env` (`CF_STRIPE_SECRET_KEY`, `CF_STRIPE_WEBHOOK_SECRET` via
  `docker compose --profile tools run --rm stripe-cli listen --print-secret`), `docker compose up -d api worker-io`,
  `docker compose --profile tools up -d stripe-cli`, puis une fois `docker compose exec api clip billing portal-setup` ;
  les prix sont retrouvés par clé de recherche (`plan_*`, `pack_*`) avec la métadonnée `credits` ;
- ajout de vidéo depuis le site (lien ou fichier jusqu'à 4 Go, plage facultative, réservation à l'ajout,
  remboursement si l'ingestion ou la transcription échoue ou si la vidéo est un doublon du même compte ; 3 vidéos en
  traitement au plus ; même lien et même plage → vidéo existante sans débit, autre plage → nouvelle vidéo) ; envois
  non utilisés supprimés après 24 h ; plus de plafond de clips ; résiliation : crédits du mois expirés, packs gardés ;
- administration : `clip credits <email> [--ajuster N --note "…"]`, `clip credits check`,
  `clip unlimited <email> [--off]`, `clip usage <email> [--depuis AAAA-MM-JJ]`, `clip usage --tous` ; tarifs du
  cerveau dans `config/costs.yaml` ;
- tests : Stripe toujours simulé (`tests/stripe_fakes.py`) ; parcours réel facultatif :
  `E2E_STRIPE=1 E2E_PYTEST_ARGS='test_checkout.py' docker compose --profile tools run --rm e2e`.

Dans `config/landing.yaml`, remplacer le commentaire d'en-tête par
`# Page d'accueil : clips montrés en démo (ids, avec rendu) ; formules affichées (les montants facturés et les crédits
accordés viennent des prix Stripe : garder ces valeurs identiques)`.

Messages : retirer `landing.pricing.cta` et `landing.pricing.open` des deux fichiers si plus rien ne les utilise
(`grep -rn "pricing.cta\|t(\"open\")" web/src` ; `messages.test.ts` vérifie que les deux langues restent alignées).

Spec : ajouter une section « Écarts assumés » reprenant celle de ce plan (envoi en parties, `checkout-status`,
`cancel_at_period_end`, coût GPU des seules étapes GPU, routes `/admin`, plage dans la clé de doublon d'un lien,
expiration du mois à la résiliation).

- [ ] **Étape 3 : vérification complète**

`./scripts/test.sh --tout` (Python complet, site, e2e, Lighthouse). Attendu : « Tout est passé. » Puis
`docker compose exec api clip credits check` — attendu : « soldes conformes au registre ».

- [ ] **Étape 4 : commit**

```bash
git add README.md .env.example config/landing.yaml web/messages/fr.json web/messages/en.json \
  docs/superpowers/specs/2026-10-03-credits-stripe-design.md
git commit -m "docs(credits): paiement Stripe, crédits, ajout de vidéo et suivi des coûts"
```

- [ ] **Étape 5 : essai manuel avec l'utilisateur (mode test)**

Prérequis remplis **par l'utilisateur** : `CF_STRIPE_SECRET_KEY` et `CF_STRIPE_WEBHOOK_SECRET` dans `.env` (ne jamais
lire ce fichier) ; `docker compose up -d api worker-io` ; `docker compose --profile tools up -d stripe-cli` ;
`docker compose exec api clip billing portal-setup`. Avec un compte jetable (jamais `elieshariate@outlook.fr`), sur
http://127.0.0.1:3010 :
1. Tarifs → « S'abonner » (Clippeur) → inscription → Facturation → Checkout, carte `4242 4242 4242 4242`, date future,
   CVC quelconque → page « Merci » qui passe à « Paiement confirmé » → 600 crédits du mois, historique « Crédits du
   mois » ; facture Stripe avec le pied « TVA non applicable, art. 293 B du CGI ».
2. « Acheter des crédits » → pack 100 → +100 crédits des packs.
3. « Gérer l'abonnement » (portail) : passage à Pro (immédiat, prorata facturé, +1 400 crédits ; la facture de
   prorata porte `billing_reason = subscription_update`).
4. Ajouter une vidéo courte par lien avec une plage, puis le même lien avec une autre plage (nouvelle vidéo), puis le
   même lien et la même plage (vidéo existante, sans débit), puis par fichier : coût, solde après, débit dans
   l'historique, clips qui apparaissent ; `docker compose exec api clip usage <email>` montre minutes, crédits, clips,
   temps GPU, coût du cerveau et coût total.
5. **Renouvellement, formule inférieure, paiement refusé, résiliation : avec une horloge de test Stripe** (une
   « nouvelle date de facturation immédiate » produirait une facture `subscription_update`, pas un renouvellement).
   - Créer l'horloge (sortie de commande, sans secret) :
     `docker compose --profile tools run --rm stripe-cli test_helpers test_clocks create --frozen-time "$(date +%s)" --name clipy-essai`
     → identifiant `clock_…`. L'**utilisateur** l'ajoute dans `.env` (`CF_STRIPE_TEST_CLOCK=clock_…`), puis
     `docker compose up -d api worker-io` : les **nouveaux** clients Stripe sont rattachés à cette horloge.
   - Nouveau compte jetable → abonnement Découverte (carte 4242) → portail : passage à Clippeur, puis retour à
     Découverte programmé (« Passage à Découverte le … »).
   - Avancer l'horloge juste après la fin de période :
     `docker compose --profile tools run --rm stripe-cli test_helpers test_clocks advance clock_… --frozen-time <fin de période + 3600>`.
     Vérifier la facture de transition : `docker compose --profile tools run --rm stripe-cli invoices list --customer cus_… --limit 3`
     → noter sa `billing_reason`. Attendu côté Clipy : formule Découverte, plus de passage prévu, crédits du mois
     remis à 120 (« Crédits du mois expirés » puis « Crédits du mois »). **Si la `billing_reason` réelle n'est pas dans
     `RENEWALS`** (`clipfactory/billing.py`), l'y ajouter avec un test dans `tests/test_billing.py` avant la PR.
   - Paiement refusé : dans le portail, remplacer la carte par `4000 0000 0000 0341` (acceptée à l'enregistrement,
     refusée au prélèvement), avancer l'horloge d'un mois → statut « Paiement en échec », aucun nouveau crédit.
   - Résiliation : portail → résilier (« Se termine le … »), avancer l'horloge après la fin de période → formule
     « Résiliée », crédits du mois à 0, crédits des packs intacts.
   - À la fin, l'utilisateur retire `CF_STRIPE_TEST_CLOCK` de `.env` puis `docker compose up -d api worker-io`.
Noter tout écart dans `docs/superpowers/specs/2026-10-03-credits-stripe-design.md` (section ajoutée « Écarts
constatés ») et corriger avant la PR vers `develop` (jamais de push sans l'accord de l'utilisateur).
