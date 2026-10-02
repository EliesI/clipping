# Page d'accueil, comptes et backoffice — plan d'implémentation

> **Pour les agents :** sous-compétence requise : superpowers:subagent-driven-development (recommandé) ou
> superpowers:executing-plans pour exécuter ce plan tâche par tâche. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** une page d'accueil publique, l'inscription/connexion, et un backoffice qui montre à chaque compte
ses clips (avec détail et lien vers l'éditeur), toutes les routes de l'API étant protégées.

**Architecture :** l'API FastAPI gère comptes, sessions (cookie `cf_session`) et contrôle de propriété ; la ligne
de commande passe par un jeton d'administration. Next.js sert les pages ; le navigateur parle à l'API via le
relais `/backend/*` existant ; les pages serveur appellent `API_URL` en transmettant le cookie.

**Technologies :** Python 3 / FastAPI / SQLAlchemy 2 / Alembic / argon2-cffi ; Next.js 16.3 (App Router), React
19, TypeScript, Vitest + Testing Library ; Playwright (Python) pour l'e2e ; Docker Compose.

**Spec :** `docs/superpowers/specs/2026-10-02-comptes-backoffice-design.md`

## Contraintes globales

- Tout tourne dans Docker : tests Python `docker compose run --rm test pytest …`, tests web
  `docker compose run --rm web npm test`, e2e `docker compose --profile tools run --rm e2e`.
- Après un changement de dépendance Python : `docker compose build api worker-io worker-gpu test test-gpu`,
  puis `docker compose up -d api worker-io worker-gpu`. Après un changement Python sans dépendance :
  `docker compose restart api worker-gpu worker-io` (pas de rechargement à chaud).
- Après un changement de dépendance npm : `docker compose build web && docker compose up -d -V web`.
- Commits : conventional commits en français, sujet court, **aucune mention de Claude** (ni Co-Authored-By, ni
  lien). Jamais de `git push`.
- Textes visibles en français. Code et commentaires dans le style du dépôt (commentaires français, rares).
- Secrets (`.env`) : ne jamais les afficher ni les committer.
- Cookie : `cf_session`, `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` seulement si `CF_COOKIE_SECURE=true`,
  durée 30 jours ; seul le SHA-256 du jeton est en base.
- Mot de passe : 8 à 128 caractères, argon2id. E-mail : normalisé `strip().lower()`, motif
  `^[^@\s]+@[^@\s]+\.[^@\s]+$`.
- Limite : 10 échecs de connexion par e-mail sur 15 minutes → 429.
- Clip d'un autre compte → **404** ; sans session → **401** ; routes admin sans jeton valide → **403**.
- Origines permises par défaut : `http://localhost:3010,http://127.0.0.1:3010,http://web:3000`.
- Nom du produit par défaut : « ClipFactory ».

### Précisions retenues par rapport à la spec (décisions du plan)

- Le jeton d'administration donne aussi accès aux routes « propriétaire » (l'e2e et les outils peuvent ainsi
  nettoyer un clip) ; l'inverse reste interdit : une session ne donne jamais accès aux routes admin.
- `POST /admin/assign-owner {email: str | null, video_ids: list[int] | null}` : sans `video_ids`, rattache toutes
  les vidéos sans propriétaire ; avec `video_ids`, rattache celles-ci même si elles ont déjà un propriétaire ;
  `email: null` (seulement avec `video_ids`) les détache. `DELETE /admin/users/{email}` supprime un compte (e2e).
  `GET /videos/{id}` (admin) expose `owner_email`.
- État affiché d'un clip (`status`) : `rendering` si une tâche analyze/render/qa du clip est ouverte ; sinon
  `failed` si le clip est `auto_rejected` ou si sa dernière tâche render est en échec ; sinon `ready` si l'état
  est `approved` ou `published` ; sinon `to_review`.

## Points d'attention de la relecture

1. Cookie posé par l'API à travers le relais `/backend` de Next : l'inscription dans un vrai navigateur doit
   aboutir à une page `/app` connectée (vérifié par l'e2e, tâche 8).
2. Redirection ouverte : `?suite=//evil.com` ou `?suite=https://…` ou `?suite=/\evil` doivent ramener à `/app`
   (test Vitest de `safeNext`, tâche 5).
3. Session expirée pendant l'édition : un PUT de l'éditeur reçoit 401 → renvoi vers la connexion, pas une
   boucle de nouvelles tentatives (test Vitest de `apiFetch`, tâche 5).
4. E-mail avec majuscules/espaces : `  Moi@Ex.FR ` à l'inscription puis `moi@ex.fr` à la connexion → même compte
   (test Python, tâche 2).
5. Fichier de rendu supprimé du disque alors que la base a la ligne `render` : détail sans lecteur, miniature
   404, pas d'erreur 500 (tests Python, tâche 4).

---

### Tâche 1 : tables, migration, réglages

**Fichiers :**
- Modifier : `pyproject.toml` (dépendance), `clipfactory/settings.py`, `clipfactory/db/models.py`, `.env.example`
- Créer : `clipfactory/migrations/versions/d4a8e2f1b357_comptes.py`
- Tests : `tests/db/test_migrations.py` (existant, doit rester vert), `tests/test_settings.py`

**Interfaces :**
- Produit : modèles `AppUser`, `UserSession`, `LoginAttempt` ; `Video.owner_id`, `Video.owner` ; réglages
  `admin_token: str`, `cookie_secure: bool`, `allowed_origins: str` et propriété `origins: set[str]`.

- [ ] **Étape 1 : test des réglages (échoue)** — ajouter à `tests/test_settings.py` :

```python
def test_account_settings_defaults(monkeypatch):
    from clipfactory.settings import Settings
    monkeypatch.delenv("CF_ADMIN_TOKEN", raising=False)
    s = Settings(_env_file=None)
    assert s.admin_token == "" and s.cookie_secure is False
    assert s.origins == {"http://localhost:3010", "http://127.0.0.1:3010", "http://web:3000"}


def test_origins_parsing(monkeypatch):
    from clipfactory.settings import Settings
    monkeypatch.setenv("CF_ALLOWED_ORIGINS", " https://a.fr , https://b.fr ,")
    assert Settings(_env_file=None).origins == {"https://a.fr", "https://b.fr"}
```

- [ ] **Étape 2 :** `docker compose run --rm test pytest -q tests/test_settings.py` → échec (attribut absent).

- [ ] **Étape 3 : réglages** — dans `Settings` (après `api_url`) :

```python
    # comptes : jeton de la ligne de commande (vide = routes d'administration fermées), cookie Secure en production,
    # origines autorisées pour les requêtes qui modifient des données avec une session
    admin_token: str = ""
    cookie_secure: bool = False
    allowed_origins: str = "http://localhost:3010,http://127.0.0.1:3010,http://web:3000"
```

et, après `__init__` :

```python
    @property
    def origins(self) -> set[str]:
        return {o.strip() for o in self.allowed_origins.split(",") if o.strip()}
```

- [ ] **Étape 4 : dépendance** — ajouter `"argon2-cffi>=23.1",` dans `dependencies` de `pyproject.toml`, puis
  `docker compose build api worker-io worker-gpu test test-gpu`.

- [ ] **Étape 5 : modèles** — dans `clipfactory/db/models.py`, avant `class Video` :

```python
class AppUser(Base):
    """Compte du site (e-mail normalisé en minuscules)."""
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()


class UserSession(Base):
    """Session ouverte : seul le SHA-256 du jeton du cookie est conservé."""
    __tablename__ = "user_session"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = _now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user: Mapped[AppUser] = relationship()


class LoginAttempt(Base):
    """Échec de connexion, pour limiter les essais de mots de passe par e-mail."""
    __tablename__ = "login_attempt"
    __table_args__ = (Index("ix_login_attempt_email_at", "email", "at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = _now_col()
```

et dans `Video`, après `duplicate_of` :

```python
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="SET NULL"))
```

et après `profile: Mapped[Profile] = relationship()` : `owner: Mapped[AppUser | None] = relationship()`.

- [ ] **Étape 6 : migration** — créer `clipfactory/migrations/versions/d4a8e2f1b357_comptes.py` :

```python
"""comptes

Revision ID: d4a8e2f1b357
Revises: 9b2f6c1d4e70
"""
from alembic import op
import sqlalchemy as sa

revision = 'd4a8e2f1b357'
down_revision = '9b2f6c1d4e70'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'app_user',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('password_hash', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email'),
    )
    op.create_table(
        'user_session',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['app_user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_table(
        'login_attempt',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_login_attempt_email_at', 'login_attempt', ['email', 'at'])
    op.add_column('video', sa.Column('owner_id', sa.Integer(), nullable=True))
    op.create_foreign_key('video_owner_id_fkey', 'video', 'app_user', ['owner_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint('video_owner_id_fkey', 'video', type_='foreignkey')
    op.drop_column('video', 'owner_id')
    op.drop_index('ix_login_attempt_email_at', table_name='login_attempt')
    op.drop_table('login_attempt')
    op.drop_table('user_session')
    op.drop_table('app_user')
```

- [ ] **Étape 7 :** `.env.example`, ajouter à la fin :

```
# Jeton de la ligne de commande `clip` (routes d'administration de l'API) : une longue chaîne aléatoire
CF_ADMIN_TOKEN=
```

- [ ] **Étape 8 :** `docker compose run --rm test pytest -q tests/test_settings.py tests/db` → tout passe
  (`test_migrations_match_models` vérifie que la migration correspond aux modèles ; si `alembic check` signale
  un écart, corriger la migration, pas le test).

- [ ] **Étape 9 :** appliquer la migration à la base de développement :
  `docker compose run --rm api alembic upgrade head`.

- [ ] **Étape 10 : commit** — `git add -A pyproject.toml clipfactory .env.example tests && git commit -m
  "feat(db): comptes, sessions et propriétaire des vidéos"`.

---

### Tâche 2 : comptes et sessions (API)

**Fichiers :**
- Créer : `clipfactory/accounts.py`, `clipfactory/api/deps.py`, `clipfactory/api/auth.py`,
  `tests/api/conftest.py`, `tests/api/test_auth.py`
- Modifier : `clipfactory/api/app.py` (importe `get_session`/`SessionDep` de `deps`, inclut le routeur auth)

**Interfaces :**
- Consomme : modèles de la tâche 1, `get_settings().admin_token/.cookie_secure/.origins`.
- Produit :
  - `clipfactory.accounts` : `normalize_email(str) -> str`, `valid_email(str) -> bool`,
    `hash_password(str) -> str`, `verify_password(hash, pwd) -> bool`, `open_session(s, user) -> str` (jeton en
    clair), `user_for_token(s, token) -> AppUser | None` (supprime une session expirée), `close_session(s, token)`,
    `too_many_attempts(s, email) -> bool`, `record_failure(s, email)`, `clear_failures(s, email)`,
    constantes `SESSION_DAYS = 30`, `MAX_FAILURES = 10`, `FAILURE_WINDOW = timedelta(minutes=15)`,
    `COOKIE = "cf_session"`.
  - `clipfactory.api.deps` : `get_session`, `SessionDep`, `is_admin(request) -> bool`,
    `require_admin(request)` (dépendance FastAPI, 403), `current_user(request, s) -> AppUser` (401 ; 403
    origine), `owned_clip(request, s, clip_id) -> Clip`, `owned_video(request, s, video_id) -> Video`.
  - Routes `POST /auth/signup`, `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`.
  - Fixtures de test (`tests/api/conftest.py`) : `admin_token` (valeur `"test-admin"`), `make_user(sf, email,
    password="motdepasse")`, `login(client, email, password="motdepasse")`, constante `ORIGIN`.

- [ ] **Étape 1 : fixtures communes** — créer `tests/api/conftest.py` :

```python
import pytest

from clipfactory.settings import get_settings

ORIGIN = "http://localhost:3010"


@pytest.fixture
def admin_token(monkeypatch):
    monkeypatch.setenv("CF_ADMIN_TOKEN", "test-admin")
    get_settings.cache_clear()
    yield "test-admin"
    get_settings.cache_clear()


def make_user(sf, email: str, password: str = "motdepasse"):
    from clipfactory.accounts import hash_password
    from clipfactory.db.models import AppUser
    with sf() as s:
        u = AppUser(email=email, password_hash=hash_password(password))
        s.add(u)
        s.commit()
        return u


def login(client, email: str, password: str = "motdepasse"):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r
```

- [ ] **Étape 2 : tests (échouent)** — créer `tests/api/test_auth.py` :

```python
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, LoginAttempt, UserSession
from tests.api.conftest import ORIGIN, login, make_user


@pytest.fixture
def client(sf, data_dir):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def test_signup_opens_session_and_normalizes_email(client, sf):
    r = client.post("/auth/signup", json={"email": "  Moi@Ex.FR ", "password": "motdepasse"})
    assert r.status_code == 201 and r.json()["email"] == "moi@ex.fr"
    cookie = r.headers["set-cookie"]
    assert "cf_session=" in cookie and "httponly" in cookie.lower() and "samesite=lax" in cookie.lower()
    assert "Secure" not in cookie
    assert client.get("/auth/me").json()["email"] == "moi@ex.fr"
    with sf() as s:
        token_hash = s.query(UserSession).one().token_hash
        assert len(token_hash) == 64 and token_hash not in cookie   # seul le hachage est stocké
    client.cookies.clear()
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "motdepasse"}).status_code == 200


def test_signup_errors(client, sf):
    make_user(sf, "pris@ex.fr")
    assert client.post("/auth/signup", json={"email": "PRIS@ex.fr", "password": "motdepasse"}).status_code == 409
    assert client.post("/auth/signup", json={"email": "pas-un-email", "password": "motdepasse"}).status_code == 422
    assert client.post("/auth/signup", json={"email": "a@b.fr", "password": "court"}).status_code == 422
    assert client.post("/auth/signup", json={"email": "a@b.fr", "password": "x" * 129}).status_code == 422


def test_login_failures_same_message(client, sf):
    make_user(sf, "moi@ex.fr")
    bad = client.post("/auth/login", json={"email": "moi@ex.fr", "password": "mauvais!!"})
    unknown = client.post("/auth/login", json={"email": "inconnu@ex.fr", "password": "mauvais!!"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json() == unknown.json()


def test_login_rate_limit_and_reset(client, sf):
    make_user(sf, "moi@ex.fr")
    for _ in range(10):
        assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "mauvais!!"}).status_code == 401
    # au-delà de 10 échecs en 15 min : refusé sans vérifier le mot de passe, même le bon
    assert client.post("/auth/login", json={"email": "Moi@ex.fr", "password": "motdepasse"}).status_code == 429
    with sf() as s:   # échecs anciens : hors fenêtre
        for a in s.query(LoginAttempt):
            a.at = datetime.now(timezone.utc) - timedelta(minutes=16)
        s.commit()
    login(client, "moi@ex.fr")
    with sf() as s:
        assert s.query(LoginAttempt).count() == 0   # une connexion réussie efface les échecs


def test_logout_and_expired_session(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401
    login(client, "moi@ex.fr")
    with sf() as s:
        s.query(UserSession).one().expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        s.commit()
    assert client.get("/auth/me").status_code == 401
    with sf() as s:
        assert s.query(UserSession).count() == 0   # session expirée supprimée


def test_origin_required_for_writes_with_session(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    assert client.post("/auth/logout", headers={"Origin": "https://evil.example"}).status_code == 403
    r = client.post("/auth/logout", headers={"Origin": ""})
    assert r.status_code == 403
    assert client.get("/auth/me", headers={"Origin": "https://evil.example"}).status_code == 200   # lecture : permis


def test_cookie_secure_setting(client, monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_COOKIE_SECURE", "true")
    get_settings.cache_clear()
    r = client.post("/auth/signup", json={"email": "s@ex.fr", "password": "motdepasse"})
    assert "Secure" in r.headers["set-cookie"]
```

- [ ] **Étape 3 :** `docker compose run --rm test pytest -q tests/api/test_auth.py` → échec (module absent).

- [ ] **Étape 4 : `clipfactory/accounts.py`** :

```python
"""Comptes du site : mots de passe (argon2id), sessions (jeton aléatoire dont seul le SHA-256 est en base),
limite des essais de connexion."""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, LoginAttempt, UserSession

COOKIE = "cf_session"
SESSION_DAYS = 30
MAX_FAILURES = 10
FAILURE_WINDOW = timedelta(minutes=15)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_hasher = PasswordHasher()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def valid_email(email: str) -> bool:
    return bool(EMAIL.match(email))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(s: Session, user: AppUser) -> str:
    token = secrets.token_urlsafe(32)
    s.add(UserSession(user_id=user.id, token_hash=_digest(token),
                      expires_at=datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    return token


def user_for_token(s: Session, token: str | None) -> AppUser | None:
    if not token:
        return None
    row = s.scalar(select(UserSession).where(UserSession.token_hash == _digest(token)))
    if row is None:
        return None
    if row.expires_at <= datetime.now(timezone.utc):
        s.delete(row)
        s.commit()
        return None
    return row.user


def close_session(s: Session, token: str | None) -> None:
    if token:
        s.execute(delete(UserSession).where(UserSession.token_hash == _digest(token)))


def too_many_attempts(s: Session, email: str) -> bool:
    since = datetime.now(timezone.utc) - FAILURE_WINDOW
    n = s.scalar(select(func.count()).select_from(LoginAttempt)
                 .where(LoginAttempt.email == email, LoginAttempt.at > since))
    return n >= MAX_FAILURES


def record_failure(s: Session, email: str) -> None:
    s.add(LoginAttempt(email=email))


def clear_failures(s: Session, email: str) -> None:
    s.execute(delete(LoginAttempt).where(LoginAttempt.email == email))
```

- [ ] **Étape 5 : `clipfactory/api/deps.py`** — déplacer ici `get_session` et `SessionDep` depuis `app.py` :

```python
"""Dépendances communes de l'API : session de base, compte connecté, administration, propriété des clips."""
import hmac
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from clipfactory.accounts import COOKIE, user_for_token
from clipfactory.db.models import AppUser, Clip, Video
from clipfactory.settings import get_settings

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def get_session() -> Iterator[Session]:
    from clipfactory.db.session import session_factory
    with session_factory()() as s:
        yield s


SessionDep = Annotated[Session, Depends(get_session)]


def is_admin(request: Request) -> bool:
    token = get_settings().admin_token
    given = request.headers.get("x-admin-token", "")
    return bool(token) and hmac.compare_digest(given.encode(), token.encode())


def require_admin(request: Request) -> None:
    """Routes de la ligne de commande : jeton d'administration exigé (une session ne suffit jamais)."""
    if not is_admin(request):
        raise HTTPException(403, "jeton d'administration requis")


def current_user(request: Request, s: Session) -> AppUser:
    user = user_for_token(s, request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(401, "connexion requise")
    # une requête qui modifie des données doit venir du site lui-même (protection CSRF en plus de SameSite)
    if request.method in UNSAFE and request.headers.get("origin", "") not in get_settings().origins:
        raise HTTPException(403, "origine non autorisée")
    return user


def owned_video(request: Request, s: Session, video_id: int) -> Video:
    """Vidéo du compte connecté ; 404 si elle est à un autre compte (on ne révèle pas qu'elle existe).
    Le jeton d'administration passe partout."""
    admin = is_admin(request)
    user = None if admin else current_user(request, s)
    video = s.get(Video, video_id)
    if video is None or (not admin and video.owner_id != user.id):
        raise HTTPException(404, "vidéo introuvable")
    return video


def owned_clip(request: Request, s: Session, clip_id: int) -> Clip:
    admin = is_admin(request)
    user = None if admin else current_user(request, s)
    clip = s.get(Clip, clip_id)
    if clip is None or (not admin and clip.video.owner_id != user.id):
        raise HTTPException(404, "clip introuvable")
    return clip
```

  Dans `app.py`, remplacer la définition de `get_session` et `SessionDep` par
  `from clipfactory.api.deps import SessionDep, get_session` (garder l'import de `get_session` exporté :
  les tests font `from clipfactory.api.app import get_session` et l'utilisent comme clé de
  `dependency_overrides` ; c'est bien le même objet). Retirer l'import devenu inutile `Iterator`.

- [ ] **Étape 6 : `clipfactory/api/auth.py`** :

```python
"""Inscription, connexion, déconnexion (spec comptes §5, §7)."""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from clipfactory.accounts import (
    COOKIE, SESSION_DAYS, clear_failures, close_session, hash_password, normalize_email, open_session,
    record_failure, too_many_attempts, valid_email, verify_password,
)
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import AppUser
from clipfactory.settings import get_settings

router = APIRouter(prefix="/auth")


class Credentials(BaseModel):
    email: str
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("e-mail invalide")
        return v


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/",
                        secure=get_settings().cookie_secure)


def _me(user: AppUser) -> dict:
    return {"id": user.id, "email": user.email}


@router.post("/signup", status_code=201)
def signup(body: Credentials, s: SessionDep, response: Response) -> dict:
    if s.scalar(select(AppUser).where(AppUser.email == body.email)) is not None:
        raise HTTPException(409, "Cet e-mail est déjà utilisé")
    user = AppUser(email=body.email, password_hash=hash_password(body.password))
    s.add(user)
    s.flush()
    _set_cookie(response, open_session(s, user))
    s.commit()
    return _me(user)


@router.post("/login")
def login(body: Credentials, s: SessionDep, response: Response) -> dict:
    if too_many_attempts(s, body.email):
        raise HTTPException(429, "Trop de tentatives, réessaie dans quelques minutes")
    user = s.scalar(select(AppUser).where(AppUser.email == body.email))
    if user is None or not verify_password(user.password_hash, body.password):
        record_failure(s, body.email)
        s.commit()
        raise HTTPException(401, "E-mail ou mot de passe incorrect")
    clear_failures(s, body.email)
    _set_cookie(response, open_session(s, user))
    s.commit()
    return _me(user)


@router.post("/logout", status_code=204)
def logout(request: Request, s: SessionDep, response: Response) -> None:
    current_user(request, s)
    close_session(s, request.cookies.get(COOKIE))
    s.commit()
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
def me(request: Request, s: SessionDep) -> dict:
    return _me(current_user(request, s))
```

  Remarque : avec `Field(min_length=8)`, un mot de passe court à la **connexion** donne 422 au lieu de 401 ;
  c'est accepté (aucun compte ne peut avoir un tel mot de passe).

  Dans `app.py`, après `app.include_router(make_router(get_session))` : 
  `from clipfactory.api.auth import router as auth_router  # noqa: E402` puis `app.include_router(auth_router)`.

- [ ] **Étape 7 :** `docker compose run --rm test pytest -q tests/api/test_auth.py` → tout passe.

- [ ] **Étape 8 : commit** — `git add clipfactory tests && git commit -m "feat(api): inscription, connexion et
  sessions par cookie"`.

---

### Tâche 3 : protection des routes existantes, administration, ligne de commande

**Fichiers :**
- Modifier : `clipfactory/api/app.py`, `clipfactory/api/editor.py`, `clipfactory/api/schemas.py`,
  `clipfactory/cli.py`, `tests/api/test_api.py`, `tests/api/test_editor_api.py`, `tests/test_cli.py`
- Créer : `clipfactory/api/admin.py`, `tests/api/test_access.py`

**Interfaces :**
- Consomme : `require_admin`, `owned_clip`, `owned_video`, `is_admin` (tâche 2) ; fixtures `admin_token`,
  `make_user`, `login`, `ORIGIN`.
- Produit : `POST /admin/assign-owner`, `DELETE /admin/users/{email}`, `VideoDetail.owner_email: str | None`,
  commande `clip assign-owner EMAIL [--video ID]...` ; la ligne de commande envoie `X-Admin-Token`.

- [ ] **Étape 1 : tests d'accès (échouent)** — créer `tests/api/test_access.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, Moment, Render, Template, Video
from clipfactory.storage import clip_dir, video_dir
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import make_test_video


@pytest.fixture
def client(sf, profile, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


@pytest.fixture
def owned(sf, profile, data_dir):
    """Un clip rendu appartenant à proprio@ex.fr ; autre@ex.fr existe aussi."""
    owner = make_user(sf, "proprio@ex.fr")
    make_user(sf, "autre@ex.fr")
    with sf() as s:
        v = Video(url="https://x.y/v", profile_id=profile.id, owner_id=owner.id)
        s.add(v)
        s.flush()
        # source et transcription : la route de l'éditeur et la source vidéo répondent alors 200 au propriétaire
        make_test_video(video_dir(v.id) / "source.mp4", seconds=8, size="640x360")
        (video_dir(v.id) / "transcript.json").write_text('{"words": []}')
        m = Moment(video_id=v.id, start_s=0, end_s=6, score=8, hook="h", reason="", title_idea="T", flags=[],
                   selected=True, prompt_version="v")
        c = Clip(video_id=v.id, moment=m, start_s=0, end_s=6, state="to_review")
        s.add(c)
        s.flush()
        path = clip_dir(v.id, c.id) / "renders" / "classic.mp4"
        make_test_video(path, seconds=2)
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=c.id, template_id=tpl.id, path=str(path), duration_s=2, size_bytes=path.stat().st_size))
        s.commit()
        return {"clip": c.id, "video": v.id}


OWNER_GETS = ["/clips/{clip}/render", "/clips/{clip}/editor", "/videos/{video}/source",
              "/clips/{clip}/montage/status?since=0"]
ADMIN_ROUTES = [("get", "/videos"), ("get", "/videos/{video}"), ("get", "/clips"), ("get", "/clips/{clip}"),
                ("patch", "/clips/{clip}"), ("post", "/clips/{clip}/rerender"), ("post", "/clips/{clip}/regen-meta"),
                ("get", "/tasks"), ("post", "/tasks/1/retry"), ("post", "/videos")]


@pytest.mark.parametrize("path", OWNER_GETS)
def test_owner_routes(client, owned, path):
    url = path.format(**owned)
    assert client.get(url).status_code == 401                       # sans session
    login(client, "autre@ex.fr")
    assert client.get(url).status_code == 404                       # compte d'un autre : on ne révèle rien
    client.cookies.clear()
    login(client, "proprio@ex.fr")
    assert client.get(url).status_code == 200                       # propriétaire


def test_owner_write_needs_origin(client, owned):
    login(client, "proprio@ex.fr")
    url = f"/clips/{owned['clip']}/montage"
    assert client.put(url, json={"version": 0, "montage": None}, headers={"Origin": "https://evil.example"}).status_code == 403


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_admin_routes_refuse_sessions(client, owned, method, path):
    login(client, "proprio@ex.fr")
    r = getattr(client, method)(path.format(**owned), **({"json": {}} if method in ("post", "patch") else {}))
    assert r.status_code == 403


def test_admin_token_opens_admin_and_owner_routes(client, owned):
    h = {"X-Admin-Token": "test-admin"}
    assert client.get("/clips", headers=h).status_code == 200
    assert client.get(f"/clips/{owned['clip']}/render", headers=h).status_code == 200
    assert client.get("/clips", headers={"X-Admin-Token": "mauvais"}).status_code == 403


def test_empty_admin_token_closes_admin_routes(client, monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_ADMIN_TOKEN", "")
    get_settings.cache_clear()
    assert client.get("/clips", headers={"X-Admin-Token": ""}).status_code == 403


def test_fonts_stay_public(client):
    assert client.get("/fonts?name=DejaVu Sans").status_code == 200


def test_assign_owner(client, sf, profile):
    h = {"X-Admin-Token": "test-admin"}
    make_user(sf, "moi@ex.fr")
    with sf() as s:
        free = [Video(url=f"https://x.y/{i}", profile_id=profile.id) for i in range(2)]
        s.add_all(free)
        s.commit()
        ids = [v.id for v in free]
    r = client.post("/admin/assign-owner", json={"email": "Moi@ex.fr"}, headers=h)
    assert r.status_code == 200 and sorted(r.json()["video_ids"]) == ids
    assert client.get(f"/videos/{ids[0]}", headers=h).json()["owner_email"] == "moi@ex.fr"
    # détacher une vidéo précise, puis la rattacher de nouveau
    assert client.post("/admin/assign-owner", json={"email": None, "video_ids": [ids[0]]}, headers=h).status_code == 200
    assert client.get(f"/videos/{ids[0]}", headers=h).json()["owner_email"] is None
    assert client.post("/admin/assign-owner", json={"email": None}, headers=h).status_code == 422
    assert client.post("/admin/assign-owner", json={"email": "inconnu@ex.fr"}, headers=h).status_code == 404


def test_delete_user(client, sf):
    h = {"X-Admin-Token": "test-admin"}
    make_user(sf, "jetable@ex.fr")
    assert client.delete("/admin/users/jetable@ex.fr", headers=h).status_code == 204
    assert client.delete("/admin/users/jetable@ex.fr", headers=h).status_code == 404
```

- [ ] **Étape 2 :** `docker compose run --rm test pytest -q tests/api/test_access.py` → échecs.

- [ ] **Étape 3 : routes admin de `app.py`** — ajouter `dependencies=[Depends(require_admin)]` aux décorateurs
  de : `POST /videos`, `GET /videos`, `GET /videos/{video_id}`, `GET /clips`, `GET /clips/{clip_id}`,
  `PATCH /clips/{clip_id}`, `POST /clips/{clip_id}/rerender`, `POST /clips/{clip_id}/regen-meta`, `GET /tasks`,
  `POST /tasks/{task_id}/retry`. Exemple :

```python
@app.get("/clips", response_model=list[ClipSummary], dependencies=[Depends(require_admin)])
```

  Importer `from clipfactory.api.deps import SessionDep, get_session, owned_clip, require_admin` et `Request`
  de fastapi.

- [ ] **Étape 4 : routes propriétaire de `app.py`** — `GET /clips/{clip_id}/render` et `GET /clips/{clip_id}/qa.png`
  prennent `request: Request` et remplacent `c = _get(s, Clip, clip_id)` par `c = owned_clip(request, s, clip_id)`.

- [ ] **Étape 5 : `owner_email`** — dans `schemas.py`, `VideoDetail` gagne `owner_email: str | None = None` ;
  dans `video_detail`, passer `owner_email=v.owner.email if v.owner else None`.

- [ ] **Étape 6 : éditeur** — dans `clipfactory/api/editor.py` :
  - importer `from clipfactory.api.deps import owned_clip, owned_video` ;
  - supprimer `clip_or_404` ; chaque route qui l'appelait prend `request: Request` (déjà importé) et appelle
    `owned_clip(request, s, clip_id)` : `editor_data`, `save`, `preview`, `upload` (a déjà `request`),
    `get_asset`, `render_montage`, `status` ;
  - `video_source(video_id, request: Request, s: SessionDep)` appelle d'abord `owned_video(request, s, video_id)` ;
  - `GET /fonts` reste public.

- [ ] **Étape 7 : `clipfactory/api/admin.py`** :

```python
"""Routes d'administration de la ligne de commande : rattacher des vidéos à un compte, supprimer un compte."""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, model_validator
from sqlalchemy import select

from clipfactory.accounts import normalize_email
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.db.models import AppUser, Video

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class AssignIn(BaseModel):
    email: str | None
    video_ids: list[int] | None = None

    @model_validator(mode="after")
    def _detach_needs_ids(self) -> "AssignIn":
        if self.email is None and not self.video_ids:
            raise ValueError("détacher demande `video_ids`")
        return self


@router.post("/assign-owner")
def assign_owner(body: AssignIn, s: SessionDep) -> dict:
    owner_id = None
    if body.email is not None:
        user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(body.email)))
        if user is None:
            raise HTTPException(404, f"compte inconnu : {body.email}")
        owner_id = user.id
    q = select(Video).where(Video.id.in_(body.video_ids)) if body.video_ids else \
        select(Video).where(Video.owner_id.is_(None))
    videos = s.scalars(q).all()
    for v in videos:
        v.owner_id = owner_id
    s.commit()
    return {"video_ids": [v.id for v in videos]}


@router.delete("/users/{email}", status_code=204)
def delete_user(email: str, s: SessionDep) -> Response:
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, "compte inconnu")
    s.delete(user)
    s.commit()
    return Response(status_code=204)
```

  Inclure dans `app.py` comme le routeur auth.

- [ ] **Étape 8 : ligne de commande** — dans `cli.py`, `client()` envoie le jeton :

```python
def client() -> httpx.Client:
    settings = get_settings()
    return httpx.Client(base_url=settings.api_url, timeout=30, headers={"X-Admin-Token": settings.admin_token})
```

  et une commande :

```python
@app.command("assign-owner")
def assign_owner(email: str, video: list[int] = typer.Option(None, help="vidéos précises (sinon toutes celles "
                                                                          "sans propriétaire)")) -> None:
    """Rattache des vidéos (et leurs clips) au compte du site EMAIL."""
    res = _call("POST", "/admin/assign-owner", json={"email": email, "video_ids": video or None})
    typer.echo(f"{len(res['video_ids'])} vidéo(s) rattachée(s) à {email}")
```

  Test dans `tests/test_cli.py` (le faux serveur du fixture `api` répond 202 par défaut : ajouter avant le
  `return` final du `handler` un cas `if request.url.path == "/admin/assign-owner": return httpx.Response(200,
  json={"video_ids": [1, 2]})`, et enregistrer l'en-tête) :

```python
def test_assign_owner(api):
    result = runner.invoke(cli.app, ["assign-owner", "moi@ex.fr"])
    assert result.exit_code == 0 and "2 vidéo(s) rattachée(s) à moi@ex.fr" in result.output
    assert api[-1] == ("POST", "/admin/assign-owner", {"email": "moi@ex.fr", "video_ids": None})


def test_client_sends_admin_token(monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_ADMIN_TOKEN", "secret")
    get_settings.cache_clear()
    try:
        assert cli.client().headers["X-Admin-Token"] == "secret"
    finally:
        get_settings.cache_clear()
```

  (Le fixture `api` remplace `cli.client` ; `test_client_sends_admin_token` ne l'utilise pas.)

- [ ] **Étape 9 : adapter les tests existants** —
  - `tests/api/test_api.py` : le fixture `client` prend `admin_token` et crée
    `TestClient(app, headers={"X-Admin-Token": admin_token})`. Les routes propriétaire (`/render`, `/qa.png`)
    passent grâce au jeton.
  - `tests/api/test_editor_api.py` : idem.
  - Lancer `docker compose run --rm test pytest -q tests/api tests/test_cli.py` → tout passe.

- [ ] **Étape 10 :** suite complète `docker compose run --rm test pytest -q` → tout passe. Puis
  `docker compose restart api worker-gpu worker-io`.

- [ ] **Étape 11 : jeton de développement** — si `CF_ADMIN_TOKEN` est absent ou vide dans `.env`, l'ajouter
  **sans afficher la valeur** :
  `grep -q '^CF_ADMIN_TOKEN=.\+' .env || { sed -i '/^CF_ADMIN_TOKEN=/d' .env; echo "CF_ADMIN_TOKEN=$(openssl rand -hex 32)" >> .env; }`
  puis `docker compose up -d api worker-io` (l'API relit `.env`) et vérifier `docker compose exec api clip status`
  → la liste s'affiche (pas d'erreur 403).

- [ ] **Étape 12 : commit** — `git add clipfactory tests && git commit -m "feat(api): routes réservées au
  propriétaire ou à l'administration"`.

---

### Tâche 4 : API du backoffice et de la page d'accueil

**Fichiers :**
- Créer : `clipfactory/api/me.py`, `clipfactory/landing.py`, `config/landing.yaml`, `tests/api/test_me.py`,
  `tests/test_landing.py`
- Modifier : `clipfactory/api/app.py` (inclure les routeurs)

**Interfaces :**
- Consomme : `current_user`, `owned_clip` (tâche 2), `clip_dir` (`clipfactory.storage`), `get_montage`.
- Produit :
  - `clipfactory.api.me.current_render(s, clip) -> tuple[str, Render | None]` (nom du modèle — celui du montage
    s'il existe, sinon celui du profil — et la ligne de rendu si son fichier existe) ;
    `clip_status(s, clip) -> str` (`rendering|failed|ready|to_review`).
  - `GET /me/videos` → `list[{id, title, channel, duration_s, created_at, clips: list[CardClip]}]` où
    `CardClip = {id, title, duration, status, edited, has_render}` ;
  - `GET /me/clips/{id}` → `{id, video: {id, title}, title, duration, status, edited, has_render,
    render_url: str | None, qa_score, hook, metadata: {platform: {title, description, hashtags}}}` ;
    `render_url` = `"/clips/{id}/render?template={nom}"` (chemin API, sans `/backend`) ;
  - `GET /clips/{id}/thumb.jpg` ;
  - `clipfactory.landing.load_landing(config_dir: Path) -> Landing` (`product_name: str`, `demo_clips: list[int]`,
    `plans: list[Plan{name, price_eur, credits}]`) ;
  - `GET /landing` → `{product_name, plans, demo: [{id, title, duration}]}` ; `GET /landing/clips/{id}/video`.

- [ ] **Étape 1 : tests (échouent)** — `tests/test_landing.py` :

```python
from clipfactory.landing import load_landing


def test_defaults_when_missing(tmp_path):
    l = load_landing(tmp_path)
    assert l.product_name == "ClipFactory" and l.demo_clips == [] and len(l.plans) == 3


def test_invalid_file_falls_back(tmp_path, caplog):
    (tmp_path / "landing.yaml").write_text("demo_clips: pas-une-liste\n")
    assert load_landing(tmp_path).demo_clips == []
    assert "landing.yaml" in caplog.text


def test_reads_file(tmp_path):
    (tmp_path / "landing.yaml").write_text(
        "product_name: Clipz\ndemo_clips: [3, 4]\nplans:\n  - {name: Solo, price_eur: 5, credits: 60}\n")
    l = load_landing(tmp_path)
    assert (l.product_name, l.demo_clips, l.plans[0].credits) == ("Clipz", [3, 4], 60)
```

  et `tests/api/test_me.py` :

```python
import os

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, ClipMetadata, Moment, Render, Task, Template, Video
from clipfactory.storage import clip_dir
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import make_test_video


@pytest.fixture
def client(sf, profile, data_dir, monkeypatch, tmp_path):
    from clipfactory.settings import get_settings
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("CF_CONFIG_DIR", str(cfg))
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def seed(sf, profile, owner_id, *, rendered=True, title="Vidéo A"):
    with sf() as s:
        v = Video(url=f"https://x.y/{title}", title=title, channel="Chaîne", duration_s=600,
                  profile_id=profile.id, owner_id=owner_id)
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=10, end_s=40, score=8, hook="L'accroche", reason="", title_idea="Idée",
                   flags=[], selected=True, prompt_version="v")
        c = Clip(video_id=v.id, moment=m, start_s=10, end_s=40, state="to_review", qa_score=8.5)
        s.add(c)
        s.flush()
        s.add(ClipMetadata(clip_id=c.id, platform="tiktok", title="Titre TikTok", description="desc",
                           hashtags=["#a"]))
        if rendered:
            path = clip_dir(v.id, c.id) / "renders" / "classic.mp4"
            make_test_video(path, seconds=2)
            tpl = s.query(Template).filter_by(name="classic").one()
            s.add(Render(clip_id=c.id, template_id=tpl.id, path=str(path), duration_s=30,
                         size_bytes=path.stat().st_size))
        s.commit()
        return v.id, c.id


def test_me_videos_lists_only_own(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    other = make_user(sf, "autre@ex.fr")
    seed(sf, profile, me.id, title="A")
    seed(sf, profile, other.id, title="B")
    second = seed(sf, profile, me.id, title="C", rendered=False)
    assert client.get("/me/videos").status_code == 401
    login(client, "moi@ex.fr")
    data = client.get("/me/videos").json()
    assert [v["title"] for v in data] == ["C", "A"]            # plus récente d'abord
    card = data[1]["clips"][0]
    assert card == {"id": card["id"], "title": "Titre TikTok", "duration": 30.0, "status": "to_review",
                    "edited": False, "has_render": True}
    assert data[0]["clips"][0]["has_render"] is False and data[0]["clips"][0]["id"] == second[1]


def test_clip_status_values(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    _, cid = seed(sf, profile, me.id)
    login(client, "moi@ex.fr")
    status = lambda: client.get(f"/me/clips/{cid}").json()["status"]
    with sf() as s:
        s.add(Task(kind="render", state="running", clip_id=cid, payload={}))
        s.commit()
    assert status() == "rendering"
    with sf() as s:
        s.query(Task).one().state = "failed"
        s.commit()
    assert status() == "failed"
    with sf() as s:
        s.query(Task).delete()
        s.get(Clip, cid).state = "approved"
        s.commit()
    assert status() == "ready"


def test_me_clip_detail(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    make_user(sf, "autre@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    login(client, "autre@ex.fr")
    assert client.get(f"/me/clips/{cid}").status_code == 404
    client.cookies.clear()
    login(client, "moi@ex.fr")
    d = client.get(f"/me/clips/{cid}").json()
    assert d["render_url"] == f"/clips/{cid}/render?template=classic" and d["hook"] == "L'accroche"
    assert d["metadata"]["tiktok"] == {"title": "Titre TikTok", "description": "desc", "hashtags": ["#a"]}
    assert d["video"] == {"id": vid, "title": "Vidéo A"} and d["qa_score"] == 8.5


def test_render_file_missing_on_disk(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    os.remove(clip_dir(vid, cid) / "renders" / "classic.mp4")
    login(client, "moi@ex.fr")
    d = client.get(f"/me/clips/{cid}").json()
    assert d["has_render"] is False and d["render_url"] is None
    assert client.get(f"/clips/{cid}/thumb.jpg").status_code == 404


def test_thumbnail_created_and_cached(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    login(client, "moi@ex.fr")
    r = client.get(f"/clips/{cid}/thumb.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    thumb = clip_dir(vid, cid) / "thumb.jpg"
    mtime = thumb.stat().st_mtime_ns
    assert client.get(f"/clips/{cid}/thumb.jpg").status_code == 200
    assert thumb.stat().st_mtime_ns == mtime                    # en cache
    render = clip_dir(vid, cid) / "renders" / "classic.mp4"
    os.utime(render, ns=(mtime + 10**9, mtime + 10**9))          # rendu plus récent → miniature refaite
    client.get(f"/clips/{cid}/thumb.jpg")
    assert thumb.stat().st_mtime_ns > mtime


def test_landing_public_and_restricted(client, sf, profile, tmp_path):
    from clipfactory.settings import get_settings
    me = make_user(sf, "moi@ex.fr")
    _, shown = seed(sf, profile, me.id, title="A")
    _, hidden = seed(sf, profile, me.id, title="B")
    (get_settings().config_dir / "landing.yaml").write_text(f"demo_clips: [{shown}, 9999]\n")
    data = client.get("/landing").json()
    assert data["product_name"] == "ClipFactory" and len(data["plans"]) == 3
    assert data["demo"] == [{"id": shown, "title": "Titre TikTok", "duration": 30.0}]   # 9999 absent : ignoré
    assert client.get(f"/landing/clips/{shown}/video").status_code == 200
    assert client.get(f"/landing/clips/{hidden}/video").status_code == 404
```

- [ ] **Étape 2 :** `docker compose run --rm test pytest -q tests/test_landing.py tests/api/test_me.py` → échecs.

- [ ] **Étape 3 : `clipfactory/landing.py`** :

```python
"""Contenu réglable de la page d'accueil (config/landing.yaml) : nom du produit, clips de démo, formules."""
import logging
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)


class Plan(BaseModel):
    name: str
    price_eur: float
    credits: int


class Landing(BaseModel):
    product_name: str = "ClipFactory"
    demo_clips: list[int] = []
    plans: list[Plan] = [Plan(name="Découverte", price_eur=9, credits=120),
                         Plan(name="Clippeur", price_eur=29, credits=600),
                         Plan(name="Pro", price_eur=79, credits=2000)]


def load_landing(config_dir: Path) -> Landing:
    path = config_dir / "landing.yaml"
    if not path.exists():
        return Landing()
    try:
        return Landing.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("landing.yaml invalide, valeurs par défaut : %s", e)
        return Landing()
```

  Si le test `caplog` ne voit pas le message (logger non propagé), ajouter `caplog.set_level("WARNING")` dans
  le test — ne pas changer la façon de journaliser.

- [ ] **Étape 4 : `config/landing.yaml`** (les clips 12, 13 et 16 sont des clips réels rendus de la base de
  développement ; à ajuster par l'utilisateur) :

```yaml
# Page d'accueil : nom affiché, clips montrés en démo (ids, avec rendu), formules indicatives (bêta, sans paiement)
product_name: ClipFactory
demo_clips: [12, 13, 16]
plans:
  - {name: Découverte, price_eur: 9, credits: 120}
  - {name: Clippeur, price_eur: 29, credits: 600}
  - {name: Pro, price_eur: 79, credits: 2000}
```

- [ ] **Étape 5 : `clipfactory/api/me.py`** :

```python
"""Données du backoffice (clips du compte connecté), miniatures et page d'accueil publique."""
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.api.deps import SessionDep, current_user, owned_clip
from clipfactory.db.models import Clip, ClipEdit, OPEN_TASK_STATES, Render, Task, Template, Video
from clipfactory.landing import load_landing
from clipfactory.montage.store import get_montage
from clipfactory.settings import get_settings
from clipfactory.storage import clip_dir

router = APIRouter()


def current_render(s: Session, clip: Clip) -> tuple[str, Render | None]:
    """Modèle du rendu affiché (celui du montage s'il existe, sinon celui du profil) et sa ligne, si le fichier existe."""
    montage, _ = get_montage(s, clip.id)
    name = montage.style.template if montage else clip.video.profile.template.name
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == clip.id, Template.name == name))
    return name, row if row is not None and Path(row.path).exists() else None


def clip_status(s: Session, clip: Clip) -> str:
    tasks = s.scalars(select(Task).where(Task.clip_id == clip.id).order_by(Task.id)).all()
    if any(t.kind in ("analyze", "render", "qa") and t.state in OPEN_TASK_STATES for t in tasks):
        return "rendering"
    last_render = next((t for t in reversed(tasks) if t.kind == "render"), None)
    if clip.state == "auto_rejected" or (last_render is not None and last_render.state == "failed"):
        return "failed"
    return "ready" if clip.state in ("approved", "published") else "to_review"


def _title(clip: Clip) -> str:
    tiktok = next((m for m in clip.metadata_rows if m.platform == "tiktok" and m.title), None)
    return tiktok.title if tiktok else clip.moment.title_idea


def _edited(s: Session, clip: Clip) -> bool:
    row = s.scalar(select(ClipEdit).where(ClipEdit.clip_id == clip.id))
    return row is not None and row.data is not None


def _card(s: Session, clip: Clip) -> dict:
    _, row = current_render(s, clip)
    return {"id": clip.id, "title": _title(clip), "duration": round(clip.end_s - clip.start_s, 2),
            "status": clip_status(s, clip), "edited": _edited(s, clip), "has_render": row is not None}


@router.get("/me/videos")
def my_videos(request: Request, s: SessionDep) -> list[dict]:
    user = current_user(request, s)
    videos = s.scalars(select(Video).where(Video.owner_id == user.id).order_by(Video.created_at.desc(), Video.id.desc()))
    return [{"id": v.id, "title": v.title, "channel": v.channel, "duration_s": v.duration_s,
             "created_at": v.created_at.isoformat(), "clips": [_card(s, c) for c in v.clips]} for v in videos]


@router.get("/me/clips/{clip_id}")
def my_clip(clip_id: int, request: Request, s: SessionDep) -> dict:
    current_user(request, s)            # le jeton admin ne sert pas ici : page du compte connecté
    clip = owned_clip(request, s, clip_id)
    name, row = current_render(s, clip)
    return {**_card(s, clip), "video": {"id": clip.video.id, "title": clip.video.title},
            "render_url": f"/clips/{clip.id}/render?template={name}" if row else None,
            "qa_score": clip.qa_score, "hook": clip.moment.hook,
            "metadata": {m.platform: {"title": m.title, "description": m.description, "hashtags": m.hashtags}
                         for m in clip.metadata_rows}}


@router.get("/clips/{clip_id}/thumb.jpg")
def thumbnail(clip_id: int, request: Request, s: SessionDep) -> FileResponse:
    clip = owned_clip(request, s, clip_id)
    _, row = current_render(s, clip)
    if row is None:
        raise HTTPException(404, "pas encore de rendu")
    thumb = clip_dir(clip.video_id, clip.id) / "thumb.jpg"
    if not thumb.exists() or thumb.stat().st_mtime_ns < Path(row.path).stat().st_mtime_ns:
        tmp = thumb.with_suffix(".tmp.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1", "-i", row.path, "-frames:v", "1",
                        "-vf", "scale=480:-2", str(tmp)], check=True, capture_output=True)
        if not tmp.exists():   # rendu de moins d'une seconde : première image
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", row.path, "-frames:v", "1",
                            "-vf", "scale=480:-2", str(tmp)], check=True, capture_output=True)
        tmp.replace(thumb)
    return FileResponse(thumb, media_type="image/jpeg")


def _demo(s: Session) -> list[tuple[Clip, Render]]:
    out = []
    for cid in load_landing(get_settings().config_dir).demo_clips:
        clip = s.get(Clip, cid)
        if clip is None:
            continue
        _, row = current_render(s, clip)
        if row is not None:
            out.append((clip, row))
    return out


@router.get("/landing")
def landing(s: SessionDep) -> dict:
    cfg = load_landing(get_settings().config_dir)
    return {"product_name": cfg.product_name, "plans": [p.model_dump() for p in cfg.plans],
            "demo": [{"id": c.id, "title": _title(c), "duration": round(c.end_s - c.start_s, 2)} for c, _ in _demo(s)]}


@router.get("/landing/clips/{clip_id}/video")
def landing_video(clip_id: int, s: SessionDep) -> FileResponse:
    row = next((r for c, r in _demo(s) if c.id == clip_id), None)
    if row is None:
        raise HTTPException(404, "clip introuvable")
    return FileResponse(row.path, media_type="video/mp4")
```

  Inclure dans `app.py` : `from clipfactory.api.me import router as me_router  # noqa: E402` et
  `app.include_router(me_router)`.

  Remarque : `my_clip` appelle `current_user` avant `owned_clip` pour que la page du backoffice exige une vraie
  session (401 sans), même si le jeton admin est présent.

- [ ] **Étape 6 :** `docker compose run --rm test pytest -q tests/test_landing.py tests/api/test_me.py` → tout passe,
  puis suite complète `docker compose run --rm test pytest -q` → tout passe.

- [ ] **Étape 7 :** `docker compose restart api` puis vérifier en réel :
  `curl -s http://127.0.0.1:8000/landing | python3 -m json.tool` → `demo` liste les clips de démo qui ont un rendu.

- [ ] **Étape 8 : commit** — `git add clipfactory config/landing.yaml tests && git commit -m "feat(api): clips du
  compte, miniatures et contenu de la page d'accueil"`.

---

### Tâche 5 : session côté Next.js, inscription et connexion, éditeur protégé

**Fichiers :**
- Créer : `web/src/lib/session.ts`, `web/src/lib/nav.ts`, `web/src/lib/nav.test.ts`,
  `web/src/components/AuthForm.tsx`, `web/src/components/AuthForm.test.tsx`, `web/src/app/connexion/page.tsx`,
  `web/src/app/inscription/page.tsx`, `web/src/app/auth.css`
- Modifier : `web/vitest.config.ts`, `web/src/lib/api.ts`, `web/src/lib/api.test.ts`,
  `web/src/app/clips/[id]/edit/page.tsx`, `web/src/app/layout.tsx`

**Interfaces :**
- Consomme : routes `/auth/*` (tâche 2), `GET /landing` (tâche 4).
- Produit :
  - `web/src/lib/nav.ts` : `safeNext(s: string | null | undefined): string`, `loginUrl(path: string): string`.
  - `web/src/lib/session.ts` (serveur seulement) : `interface User {id: number; email: string}`,
    `class ServiceUnavailable extends Error`, `apiGet<T>(path): Promise<{status: number; data: T | null}>`,
    `getUser(): Promise<User | null>`, `requireUser(path: string): Promise<User>`,
    `getLanding(): Promise<Landing>` avec `interface Landing {product_name: string; plans: {name: string;
    price_eur: number; credits: number}[]; demo: {id: number; title: string; duration: number}[]}` et des valeurs
    par défaut si l'API ne répond pas.
  - `web/src/lib/api.ts` : `apiFetch(input: string, init?: RequestInit): Promise<Response>` (401 → renvoi vers la
    connexion), utilisé par toutes les fonctions qui appellent `/backend` ; `navigation.go(url)`.
  - `<AuthForm mode="signup" | "login" suite={string} onDone?={(url: string) => void} />`.

- [ ] **Étape 1 : Vitest accepte les tests `.tsx`** — `web/vitest.config.ts` :

```ts
export default defineConfig({
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  esbuild: { jsx: "automatic" },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
```

- [ ] **Étape 2 : tests (échouent)** — `web/src/lib/nav.test.ts` :

```ts
import { describe, expect, it } from "vitest";
import { loginUrl, safeNext } from "./nav";

describe("safeNext", () => {
  it("garde un chemin interne", () => expect(safeNext("/app/clips/3")).toBe("/app/clips/3"));
  it.each([null, undefined, "", "//evil.com", "https://evil.com", "/\\evil.com", "javascript:alert(1)", "app"])(
    "refuse %s", (v) => expect(safeNext(v as string | null | undefined)).toBe("/app"));
});

it("loginUrl encode le chemin de retour", () => {
  expect(loginUrl("/clips/3/edit")).toBe("/connexion?suite=%2Fclips%2F3%2Fedit");
});
```

  `web/src/components/AuthForm.test.tsx` :

```tsx
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import AuthForm from "./AuthForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function fill(email: string, password: string) {
  fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button"));
}

describe("AuthForm", () => {
  it("refuse un mot de passe court sans appeler l'API", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthForm mode="signup" suite="/app" />);
    fill("a@b.fr", "court");
    expect(screen.getByRole("alert").textContent).toBe("Mot de passe trop court (8 caractères minimum)");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([[409, "Cet e-mail est déjà utilisé"], [401, "E-mail ou mot de passe incorrect"],
           [429, "Trop de tentatives, réessaie dans quelques minutes"]])(
    "affiche le message de l'erreur %i", async (status, message) => {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status })));
      render(<AuthForm mode="login" suite="/app" />);
      fill("a@b.fr", "motdepasse");
      await waitFor(() => expect(screen.getByRole("alert").textContent).toBe(message));
    });

  it("appelle l'API puis navigue vers la suite", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    render(<AuthForm mode="signup" suite="/app/clips/2" onDone={onDone} />);
    fill(" Moi@Ex.fr ", "motdepasse");
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("/app/clips/2"));
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/signup", expect.objectContaining({
      method: "POST", body: JSON.stringify({ email: "moi@ex.fr", password: "motdepasse" }) }));
  });
});
```

  Ajouter à `web/src/lib/api.test.ts` :

```ts
import { apiFetch, navigation } from "./api";

describe("apiFetch", () => {
  it("renvoie vers la connexion sur 401", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 401 })));
    window.history.pushState({}, "", "/clips/3/edit");
    const go = vi.spyOn(navigation, "go").mockImplementation(() => {});
    await expect(apiFetch("/backend/clips/3/editor")).rejects.toThrow("session expirée");
    expect(go).toHaveBeenCalledWith("/connexion?suite=%2Fclips%2F3%2Fedit");
    go.mockRestore();
    vi.unstubAllGlobals();
  });
});
```

  (Adapter les imports `describe/it/expect/vi` à ceux déjà présents en tête du fichier.)

- [ ] **Étape 3 :** `docker compose run --rm web npm test` → les nouveaux tests échouent.

- [ ] **Étape 4 : `web/src/lib/nav.ts`** :

```ts
/** Chemin de retour après connexion : seulement un chemin interne (« /… » mais ni « // » ni « /\ »). */
export function safeNext(s: string | null | undefined): string {
  return s && s.startsWith("/") && !s.startsWith("//") && !s.startsWith("/\\") ? s : "/app";
}

export function loginUrl(path: string): string {
  return `/connexion?suite=${encodeURIComponent(path)}`;
}
```

- [ ] **Étape 5 : `apiFetch`** — dans `web/src/lib/api.ts`, après `BACKEND` :

```ts
/** Navigation hors de la page (objet séparé : remplaçable dans les tests, jsdom ne permet pas de changer location). */
export const navigation = { go: (url: string) => location.assign(url) };

/** fetch vers l'API ; session expirée (401) : retour à la connexion, puis à cette page. */
export async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const r = await fetch(input, init);
  if (r.status === 401) {
    navigation.go(loginUrl(location.pathname));
    throw new Error("session expirée");
  }
  return r;
}
```

  importer `loginUrl` de `./nav`, puis remplacer **tous** les `await fetch(` de `api.ts` par `await apiFetch(`.
  Vérifier ensuite `grep -rn "fetch(" web/src --include=*.ts --include=*.tsx | grep -v test` : seuls
  `apiFetch` et les nouveaux fichiers de cette tâche (formulaires, session serveur) appellent `fetch` directement.
  L'enregistrement automatique (`useAutosave`) traite une erreur levée comme « erreur passagère » ; comme la page
  quitte aussitôt, il n'y a pas de boucle.

- [ ] **Étape 6 : `web/src/lib/session.ts`** :

```ts
// Côté serveur seulement : lit la session en appelant l'API avec le cookie de la requête.
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { loginUrl } from "./nav";

const API = process.env.API_URL ?? "http://localhost:8000";

export interface User { id: number; email: string; }
export interface Landing {
  product_name: string;
  plans: { name: string; price_eur: number; credits: number }[];
  demo: { id: number; title: string; duration: number }[];
}
export class ServiceUnavailable extends Error {}

const DEFAULT_LANDING: Landing = {
  product_name: "ClipFactory", demo: [],
  plans: [{ name: "Découverte", price_eur: 9, credits: 120 }, { name: "Clippeur", price_eur: 29, credits: 600 },
          { name: "Pro", price_eur: 79, credits: 2000 }],
};

export async function apiGet<T>(path: string): Promise<{ status: number; data: T | null }> {
  const cookie = (await cookies()).toString();
  let r: Response;
  try {
    r = await fetch(`${API}${path}`, { headers: { cookie }, cache: "no-store" });
  } catch {
    throw new ServiceUnavailable("API injoignable");
  }
  if (r.status >= 500) throw new ServiceUnavailable(`API en erreur (${r.status})`);
  return { status: r.status, data: r.ok ? ((await r.json()) as T) : null };
}

export async function getUser(): Promise<User | null> {
  const { status, data } = await apiGet<User>("/auth/me");
  return status === 200 ? data : null;
}

export async function requireUser(path: string): Promise<User> {
  const user = await getUser();
  if (!user) redirect(loginUrl(path));
  return user;
}

/** Contenu de la page d'accueil ; valeurs par défaut si l'API ne répond pas (la vitrine reste affichée). */
export async function getLanding(): Promise<Landing> {
  try {
    const { data } = await apiGet<Landing>("/landing");
    return data ?? DEFAULT_LANDING;
  } catch {
    return DEFAULT_LANDING;
  }
}
```

- [ ] **Étape 7 : `web/src/components/AuthForm.tsx`** :

```tsx
"use client";
import { useState } from "react";
import Link from "next/link";
import { BACKEND } from "@/lib/api";

const MESSAGES: Record<number, string> = {
  409: "Cet e-mail est déjà utilisé",
  401: "E-mail ou mot de passe incorrect",
  429: "Trop de tentatives, réessaie dans quelques minutes",
};
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export default function AuthForm({ mode, suite, onDone = (url) => location.assign(url) }: {
  mode: "signup" | "login"; suite: string; onDone?: (url: string) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const clean = email.trim().toLowerCase();
    if (!EMAIL.test(clean)) return setError("E-mail invalide");
    if (password.length < 8) return setError("Mot de passe trop court (8 caractères minimum)");
    if (password.length > 128) return setError("Mot de passe trop long (128 caractères maximum)");
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`${BACKEND}/auth/${signup ? "signup" : "login"}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: clean, password }),
      });
      if (r.ok) return onDone(suite);
      setError(MESSAGES[r.status] ?? "Erreur, réessaie dans un instant");
    } catch {
      setError("Service injoignable, réessaie dans un instant");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="auth-card" onSubmit={submit} noValidate>
      <h1>{signup ? "Créer un compte" : "Connexion"}</h1>
      <label>E-mail<input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Mot de passe<input type="password" autoComplete={signup ? "new-password" : "current-password"}
        value={password} onChange={(e) => setPassword(e.target.value)} /></label>
      {error && <p role="alert" className="auth-error">{error}</p>}
      <button type="submit" disabled={busy}>{signup ? "Créer mon compte" : "Se connecter"}</button>
      <p className="auth-switch">
        {signup ? <>Déjà un compte ? <Link href={`/connexion?suite=${encodeURIComponent(suite)}`}>Se connecter</Link></>
                : <>Pas encore de compte ? <Link href={`/inscription?suite=${encodeURIComponent(suite)}`}>Créer un compte</Link></>}
      </p>
    </form>
  );
}
```

  Note : le test « mot de passe court » lit `role="alert"` : `getByLabelText("E-mail")` fonctionne car le
  `<label>` enveloppe l'`<input>` (le texte du label est « E-mail »).

- [ ] **Étape 8 : pages** — `web/src/app/connexion/page.tsx` :

```tsx
import { redirect } from "next/navigation";
import AuthForm from "@/components/AuthForm";
import { getUser } from "@/lib/session";
import { safeNext } from "@/lib/nav";
import "@/app/auth.css";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ suite?: string }> }) {
  const suite = safeNext((await searchParams).suite);
  if (await getUser()) redirect(suite);
  return <main className="auth-page"><AuthForm mode="login" suite={suite} /></main>;
}
```

  `web/src/app/inscription/page.tsx` : identique avec `SignupPage` et `mode="signup"`.

  `web/src/app/auth.css` :

```css
.auth-page { min-height: 100dvh; display: grid; place-items: center; padding: 16px; background: #0b0b0f; color: #f5f5f7; }
.auth-card { width: 100%; max-width: 380px; display: grid; gap: 14px; padding: 28px; border-radius: 16px;
  background: #15151c; border: 1px solid #26262f; }
.auth-card h1 { margin: 0 0 4px; font-size: 1.5rem; }
.auth-card label { display: grid; gap: 6px; font-size: .9rem; color: #c7c7d1; }
.auth-card input { padding: 11px 12px; border-radius: 10px; border: 1px solid #33333d; background: #0f0f14; color: inherit; font-size: 1rem; }
.auth-card button { padding: 12px; border: 0; border-radius: 10px; background: #ff2d55; color: #fff; font-weight: 700; font-size: 1rem; cursor: pointer; }
.auth-card button:disabled { opacity: .6; cursor: progress; }
.auth-error { margin: 0; color: #ff6b81; font-size: .9rem; }
.auth-switch { margin: 0; font-size: .9rem; color: #9a9aa6; }
.auth-switch a { color: #fff; }
```

- [ ] **Étape 9 : éditeur protégé** — `web/src/app/clips/[id]/edit/page.tsx` :

```tsx
import Editor from "@/components/Editor";
import { requireUser } from "@/lib/session";
import "@/app/editor.css";

export default async function EditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  await requireUser(`/clips/${id}/edit`);
  return <Editor clipId={Number(id)} />;
}
```

  `web/src/app/layout.tsx` : `metadata` devient `{ title: "ClipFactory", description: "Tes vidéos longues en
  clips verticaux prêts à poster" }`.

- [ ] **Étape 10 :** `docker compose run --rm web npm test` → tout passe. Puis `docker compose run --rm web npx tsc
  --noEmit` → aucune erreur.

- [ ] **Étape 11 : vérification réelle** — `docker compose up -d web`, puis
  `curl -s -o /dev/null -w "%{http_code} %{redirect_url}\n" http://127.0.0.1:3010/clips/13/edit` → `307` vers
  `/connexion?suite=%2Fclips%2F13%2Fedit` ; `curl -s http://127.0.0.1:3010/connexion | grep -c "Se connecter"` ≥ 1.

- [ ] **Étape 12 : commit** — `git add web && git commit -m "feat(web): inscription, connexion et éditeur réservé
  au propriétaire"`.

---

### Tâche 6 : backoffice (grille et détail)

**Fichiers :**
- Créer : `web/src/app/app/layout.tsx`, `web/src/app/app/page.tsx`, `web/src/app/app/error.tsx`,
  `web/src/app/app/clips/[id]/page.tsx`, `web/src/app/app/backoffice.css`, `web/src/components/ClipCard.tsx`,
  `web/src/components/ClipCard.test.tsx`, `web/src/components/CopyButton.tsx`,
  `web/src/components/CopyButton.test.tsx`, `web/src/components/LogoutButton.tsx`, `web/src/lib/backoffice.ts`
- Tests : les deux `.test.tsx` ci-dessus.

**Interfaces :**
- Consomme : `requireUser`, `apiGet`, `getLanding` (tâche 5) ; `GET /me/videos`, `GET /me/clips/{id}`,
  `/clips/{id}/thumb.jpg`, `/clips/{id}/render` (tâches 3–4) ; `BACKEND`.
- Produit (`web/src/lib/backoffice.ts`) :

```ts
export type ClipStatus = "rendering" | "failed" | "ready" | "to_review";
export interface CardClip { id: number; title: string; duration: number; status: ClipStatus; edited: boolean; has_render: boolean; }
export interface MeVideo { id: number; title: string | null; channel: string | null; duration_s: number | null; created_at: string; clips: CardClip[]; }
export interface MeClip extends CardClip {
  video: { id: number; title: string | null };
  render_url: string | null; qa_score: number | null; hook: string;
  metadata: Record<string, { title: string | null; description: string; hashtags: string[] }>;
}
export const STATUS_LABEL: Record<ClipStatus, string> = {
  rendering: "Rendu en cours", failed: "Échec", ready: "Prêt", to_review: "À revoir",
};
export const PLATFORM_LABEL: Record<string, string> = { tiktok: "TikTok", youtube: "Shorts", instagram: "Reels" };
/** 75 → « 1:15 » ; 3725 → « 1:02:05 ». */
export function formatDuration(s: number | null): string {
  if (s == null) return "";
  const t = Math.round(s), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(sec).padStart(2, "0")}`;
}
```

- [ ] **Étape 1 : tests (échouent)** — `web/src/components/ClipCard.test.tsx` :

```tsx
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import ClipCard from "./ClipCard";
import { formatDuration } from "@/lib/backoffice";

afterEach(cleanup);
const clip = { id: 4, title: "Le pari", duration: 75, status: "ready" as const, edited: true, has_render: true };

it("affiche titre, durée, état, badge et lien vers le détail", () => {
  render(<ClipCard clip={clip} />);
  expect(screen.getByRole("link").getAttribute("href")).toBe("/app/clips/4");
  expect(screen.getByText("Le pari")).toBeTruthy();
  expect(screen.getByText("1:15")).toBeTruthy();
  expect(screen.getByText("Prêt")).toBeTruthy();
  expect(screen.getByText("retouché")).toBeTruthy();
  expect(screen.getByTestId("thumb").getAttribute("style")).toContain("/backend/clips/4/thumb.jpg");
});

it("sans rendu : pas de miniature ni de badge", () => {
  render(<ClipCard clip={{ ...clip, has_render: false, edited: false }} />);
  expect(screen.getByTestId("thumb").getAttribute("style") ?? "").not.toContain("thumb.jpg");
  expect(screen.queryByText("retouché")).toBeNull();
});

it("formatDuration", () => {
  expect([formatDuration(75), formatDuration(3725), formatDuration(9), formatDuration(null)])
    .toEqual(["1:15", "1:02:05", "0:09", ""]);
});
```

  `web/src/components/CopyButton.test.tsx` :

```tsx
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import CopyButton from "./CopyButton";

afterEach(() => { cleanup(); vi.useRealTimers(); });

it("copie le texte et affiche « Copié » un moment", async () => {
  vi.useFakeTimers();
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  render(<CopyButton text="#a #b" />);
  await act(async () => { fireEvent.click(screen.getByRole("button")); });
  expect(writeText).toHaveBeenCalledWith("#a #b");
  expect(screen.getByRole("button").textContent).toBe("Copié");
  act(() => { vi.advanceTimersByTime(1600); });
  expect(screen.getByRole("button").textContent).toBe("Copier");
});
```

- [ ] **Étape 2 :** `docker compose run --rm web npm test` → échecs (composants absents).

- [ ] **Étape 3 : `web/src/lib/backoffice.ts`** — contenu ci-dessus (bloc « Produit »).

- [ ] **Étape 4 : `web/src/components/ClipCard.tsx`** :

```tsx
import Link from "next/link";
import { BACKEND } from "@/lib/api";
import { type CardClip, STATUS_LABEL, formatDuration } from "@/lib/backoffice";

export default function ClipCard({ clip }: { clip: CardClip }) {
  const style = clip.has_render ? { backgroundImage: `url(${BACKEND}/clips/${clip.id}/thumb.jpg)` } : undefined;
  return (
    <Link href={`/app/clips/${clip.id}`} className="clip-card">
      <div className="clip-thumb" data-testid="thumb" style={style}>
        {clip.edited && <span className="badge">retouché</span>}
        <span className="clip-duration">{formatDuration(clip.duration)}</span>
      </div>
      <div className="clip-info">
        <span className="clip-title">{clip.title}</span>
        <span className={`clip-status status-${clip.status}`}>{STATUS_LABEL[clip.status]}</span>
      </div>
    </Link>
  );
}
```

- [ ] **Étape 5 : `web/src/components/CopyButton.tsx`** :

```tsx
"use client";
import { useEffect, useState } from "react";

export default function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(t);
  }, [copied]);
  return (
    <button type="button" className="copy-btn" onClick={async () => {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    }}>{copied ? "Copié" : "Copier"}</button>
  );
}
```

- [ ] **Étape 6 : `web/src/components/LogoutButton.tsx`** :

```tsx
"use client";
import { BACKEND } from "@/lib/api";

export default function LogoutButton() {
  return (
    <button type="button" className="logout" onClick={async () => {
      await fetch(`${BACKEND}/auth/logout`, { method: "POST" }).catch(() => undefined);
      location.assign("/");
    }}>Se déconnecter</button>
  );
}
```

- [ ] **Étape 7 : mise en page** — `web/src/app/app/layout.tsx` :

```tsx
import Link from "next/link";
import LogoutButton from "@/components/LogoutButton";
import { getLanding, requireUser } from "@/lib/session";
import "./backoffice.css";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const [user, landing] = await Promise.all([requireUser("/app"), getLanding()]);
  return (
    <div className="bo">
      <header className="bo-bar">
        <Link href="/app" className="bo-logo">{landing.product_name}</Link>
        <nav><Link href="/app">Mes clips</Link></nav>
        <span className="bo-user">{user.email}</span>
        <LogoutButton />
      </header>
      <main className="bo-main">{children}</main>
    </div>
  );
}
```

  `web/src/app/app/error.tsx` :

```tsx
"use client";
export default function BackofficeError({ reset }: { reset: () => void }) {
  return (
    <div className="bo-empty">
      <p>Service indisponible, réessaie dans un instant.</p>
      <button type="button" onClick={reset}>Réessayer</button>
    </div>
  );
}
```

- [ ] **Étape 8 : grille** — `web/src/app/app/page.tsx` :

```tsx
import ClipCard from "@/components/ClipCard";
import { apiGet, requireUser } from "@/lib/session";
import { type MeVideo, formatDuration } from "@/lib/backoffice";

export default async function MyClips() {
  await requireUser("/app");
  const { data } = await apiGet<MeVideo[]>("/me/videos");
  const videos = data ?? [];
  if (!videos.length) return <div className="bo-empty"><p>Aucun clip pour l&apos;instant — l&apos;import arrive bientôt.</p></div>;
  return (
    <>
      <h1>Mes clips</h1>
      {videos.map((v) => (
        <section key={v.id} className="bo-video">
          <header>
            <h2>{v.title ?? `Vidéo ${v.id}`}</h2>
            <p>{[v.channel, formatDuration(v.duration_s), `${v.clips.length} clip${v.clips.length > 1 ? "s" : ""}`]
                .filter(Boolean).join(" · ")}</p>
          </header>
          <div className="clip-grid">{v.clips.map((c) => <ClipCard key={c.id} clip={c} />)}</div>
        </section>
      ))}
    </>
  );
}
```

- [ ] **Étape 9 : détail** — `web/src/app/app/clips/[id]/page.tsx` :

```tsx
import Link from "next/link";
import { notFound } from "next/navigation";
import CopyButton from "@/components/CopyButton";
import { BACKEND } from "@/lib/api";
import { apiGet, requireUser } from "@/lib/session";
import { type MeClip, PLATFORM_LABEL, STATUS_LABEL, formatDuration } from "@/lib/backoffice";

export default async function ClipPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  await requireUser(`/app/clips/${id}`);
  const { status, data: clip } = await apiGet<MeClip>(`/me/clips/${id}`);
  if (status === 404 || !clip) notFound();
  const src = clip.render_url ? `${BACKEND}${clip.render_url}` : null;
  return (
    <>
      <p className="bo-back"><Link href="/app">← Mes clips</Link></p>
      <div className="clip-detail">
        <div className="clip-player">
          {src ? (
            <>
              <video src={src} controls playsInline preload="metadata" />
              <a className="btn" href={src} download>Télécharger le MP4</a>
            </>
          ) : <div className="no-render">Pas encore de rendu</div>}
        </div>
        <div className="clip-side">
          <h1>{clip.title}</h1>
          <p className="muted">{[clip.video.title, formatDuration(clip.duration), STATUS_LABEL[clip.status]]
              .filter(Boolean).join(" · ")}</p>
          <Link className="btn primary" href={`/clips/${clip.id}/edit`}>Modifier dans l&apos;éditeur</Link>
          {Object.entries(clip.metadata).map(([platform, m]) => (
            <section key={platform} className="meta">
              <h2>{PLATFORM_LABEL[platform] ?? platform}</h2>
              {m.title && <div className="meta-row"><p>{m.title}</p><CopyButton text={m.title} /></div>}
              <div className="meta-row"><p>{m.description}</p><CopyButton text={m.description} /></div>
              {m.hashtags.length > 0 && (
                <div className="meta-row"><p>{m.hashtags.join(" ")}</p><CopyButton text={m.hashtags.join(" ")} /></div>
              )}
            </section>
          ))}
          <section className="meta">
            <h2>Contrôle qualité</h2>
            <p>{clip.qa_score != null ? `Note : ${clip.qa_score.toFixed(1)} / 10` : "Pas encore noté"}</p>
            {clip.hook && <p className="muted">Accroche : {clip.hook}</p>}
          </section>
        </div>
      </div>
    </>
  );
}
```

- [ ] **Étape 10 : styles** — `web/src/app/app/backoffice.css` :

```css
.bo { min-height: 100dvh; background: #0b0b0f; color: #f5f5f7; }
.bo a { color: inherit; }
.bo-bar { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 16px; padding: 12px 16px;
  background: #0b0b0fe6; backdrop-filter: blur(8px); border-bottom: 1px solid #22222b; }
.bo-logo { font-weight: 800; text-decoration: none; letter-spacing: -.02em; }
.bo-bar nav { flex: 1; }
.bo-bar nav a { text-decoration: none; color: #c7c7d1; }
.bo-user { color: #9a9aa6; font-size: .85rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 30vw; }
.logout { background: none; border: 1px solid #33333d; color: inherit; border-radius: 8px; padding: 6px 10px; cursor: pointer; }
.bo-main { max-width: 1200px; margin: 0 auto; padding: 24px 16px 64px; }
.bo-main h1 { font-size: 1.6rem; margin: 0 0 20px; }
.bo-empty { display: grid; place-items: center; gap: 12px; min-height: 40vh; color: #9a9aa6; text-align: center; }
.bo-video { margin-bottom: 36px; }
.bo-video h2 { margin: 0; font-size: 1.1rem; }
.bo-video header p { margin: 4px 0 14px; color: #9a9aa6; font-size: .85rem; }
.clip-grid { display: grid; gap: 14px; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
.clip-card { display: grid; gap: 8px; text-decoration: none; }
.clip-thumb { position: relative; aspect-ratio: 9 / 16; border-radius: 12px; background: #1b1b23 center / cover no-repeat;
  border: 1px solid #26262f; transition: transform .15s; }
.clip-card:hover .clip-thumb { transform: translateY(-2px); border-color: #ff2d55; }
.badge { position: absolute; top: 8px; left: 8px; padding: 2px 8px; border-radius: 999px; background: #ff2d55; font-size: .7rem; font-weight: 700; }
.clip-duration { position: absolute; bottom: 8px; right: 8px; padding: 2px 6px; border-radius: 6px; background: #000a; font-size: .75rem; }
.clip-info { display: grid; gap: 2px; }
.clip-title { font-size: .9rem; font-weight: 600; line-height: 1.25; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.clip-status { font-size: .75rem; color: #9a9aa6; }
.status-ready { color: #34d399; } .status-failed { color: #ff6b81; } .status-rendering { color: #fbbf24; }
.bo-back { margin: 0 0 16px; } .bo-back a { color: #9a9aa6; text-decoration: none; }
.clip-detail { display: grid; gap: 28px; grid-template-columns: minmax(0, 360px) minmax(0, 1fr); align-items: start; }
.clip-player { display: grid; gap: 12px; }
.clip-player video, .no-render { width: 100%; aspect-ratio: 9 / 16; border-radius: 14px; background: #000; }
.no-render { display: grid; place-items: center; color: #9a9aa6; border: 1px dashed #33333d; background: #111117; }
.clip-side { display: grid; gap: 16px; }
.clip-side h1 { margin: 0; font-size: 1.4rem; }
.muted { color: #9a9aa6; margin: 0; }
.btn { display: inline-block; text-align: center; padding: 11px 16px; border-radius: 10px; border: 1px solid #33333d; text-decoration: none; font-weight: 600; }
.btn.primary { background: #ff2d55; border-color: #ff2d55; color: #fff; justify-self: start; }
.meta { padding: 14px; border-radius: 12px; background: #15151c; border: 1px solid #26262f; display: grid; gap: 10px; }
.meta h2 { margin: 0; font-size: .95rem; }
.meta p { margin: 0; white-space: pre-wrap; word-break: break-word; }
.meta-row { display: flex; gap: 10px; align-items: flex-start; justify-content: space-between; }
.copy-btn { flex: none; background: #22222b; border: 0; color: inherit; border-radius: 8px; padding: 6px 10px; cursor: pointer; font-size: .8rem; }
@media (max-width: 720px) {
  .clip-detail { grid-template-columns: 1fr; }
  .bo-user { display: none; }
}
```

- [ ] **Étape 11 :** `docker compose run --rm web npm test` → tout passe ; `docker compose run --rm web npx tsc --noEmit`
  → aucune erreur.

- [ ] **Étape 12 : vérification réelle** — créer un compte de vérification par l'API, lui rattacher la vidéo du
  clip 13, ouvrir les pages avec son cookie, puis tout remettre :

```bash
J=$CLAUDE_JOB_DIR/tmp/cookies.txt; O="Origin: http://localhost:3010"
OWNER=$(docker compose exec -T api sh -c 'curl -s -H "X-Admin-Token: $CF_ADMIN_TOKEN" http://localhost:8000/clips/13' | python3 -c 'import sys,json;print(json.load(sys.stdin)["video_id"])')
curl -s -c $J -H "$O" -H 'Content-Type: application/json' -d '{"email":"verif@exemple.test","password":"motdepasse"}' http://127.0.0.1:3010/backend/auth/signup
docker compose exec -T api sh -c "curl -s -H \"X-Admin-Token: \$CF_ADMIN_TOKEN\" http://localhost:8000/videos/$OWNER" | python3 -c 'import sys,json;print("propriétaire avant :", json.load(sys.stdin)["owner_email"])'
docker compose exec -T api sh -c "curl -s -H \"X-Admin-Token: \$CF_ADMIN_TOKEN\" -H 'Content-Type: application/json' -d '{\"email\":\"verif@exemple.test\",\"video_ids\":[$OWNER]}' http://localhost:8000/admin/assign-owner"
curl -s -b $J http://127.0.0.1:3010/app | grep -o 'clip-card' | wc -l          # ≥ 1
curl -s -b $J http://127.0.0.1:3010/app/clips/13 | grep -c "Modifier dans"      # 1
curl -s -b $J -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3010/backend/clips/13/thumb.jpg   # 200
```

  Puis remettre la vidéo à son propriétaire d'avant (`{"email": <propriétaire avant ou null>, "video_ids": [...]}`)
  et supprimer le compte (`DELETE /admin/users/verif@exemple.test`). Ouvrir aussi les pages dans le navigateur
  Playwright (image Docker `e2e`, `wait_until="load"`) pour une capture de `/app` et du détail à 390 px et 1440 px
  de large, et vérifier l'absence de défilement horizontal à 390 px.

- [ ] **Étape 13 : commit** — `git add web && git commit -m "feat(web): backoffice avec grille des clips et
  page de détail"`.

---

### Tâche 7 : page d'accueil

**Fichiers :**
- Modifier : `web/src/app/page.tsx` (remplacé), supprimer `web/src/app/page.module.css` s'il n'est plus importé
- Créer : `web/src/app/landing.css`, `web/src/components/DemoClip.tsx`, `web/src/components/DemoClip.test.tsx`

**Interfaces :**
- Consomme : `getLanding`, `getUser` (tâche 5) ; `GET /landing/clips/{id}/video` (tâche 4) ; `BACKEND`.

- [ ] **Étape 1 : test (échoue)** — `web/src/components/DemoClip.test.tsx` :

```tsx
import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import DemoClip from "./DemoClip";

afterEach(cleanup);

it("lecture muette en boucle, son au clic", () => {
  render(<DemoClip id={12} title="Le pari" />);
  const video = screen.getByLabelText("Le pari") as HTMLVideoElement;
  expect(video.getAttribute("src")).toBe("/backend/landing/clips/12/video");
  expect(video.muted).toBe(true);
  expect(video.loop && video.autoplay && video.playsInline).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Activer le son" }));
  expect(video.muted).toBe(false);
  expect(screen.getByRole("button", { name: "Couper le son" })).toBeTruthy();
});
```

- [ ] **Étape 2 :** `docker compose run --rm web npm test` → échec.

- [ ] **Étape 3 : `web/src/components/DemoClip.tsx`** :

```tsx
"use client";
import { useState } from "react";
import { BACKEND } from "@/lib/api";

export default function DemoClip({ id, title }: { id: number; title: string }) {
  const [muted, setMuted] = useState(true);
  return (
    <figure className="demo-clip">
      <video aria-label={title} src={`${BACKEND}/landing/clips/${id}/video`} muted={muted} autoPlay loop playsInline
        preload="metadata" />
      <button type="button" className="demo-sound" onClick={() => setMuted((m) => !m)}>
        {muted ? "Activer le son" : "Couper le son"}
      </button>
    </figure>
  );
}
```

  (React ne reflète pas toujours `muted` dans l'attribut ; le test lit la propriété `video.muted`. Si le
  test échoue sur `muted` après le clic, ajouter un `ref` et un `useEffect(() => { ref.current!.muted = muted },
  [muted])`.)

- [ ] **Étape 4 : `web/src/app/page.tsx`** (remplace la page actuelle de saisie d'un numéro de clip) :

```tsx
import Link from "next/link";
import DemoClip from "@/components/DemoClip";
import { getLanding, getUser } from "@/lib/session";
import "./landing.css";

const STEPS = [
  ["Colle un lien", "YouTube, rediff Twitch, ou importe ton fichier."],
  ["L'IA découpe", "Elle choisit les meilleurs moments, cadre l'orateur et anime les sous-titres."],
  ["Retouche et poste", "Ajuste dans l'éditeur si tu veux, télécharge, publie."],
];
const FEATURES = [
  ["Cadrage sur l'orateur", "Le visage reste au centre du 9:16, le B-roll est montré en entier."],
  ["Sous-titres animés", "Mot à mot, accroche en cascade, styles prêts à l'emploi."],
  ["Éditeur avec timeline", "Bornes, cadrage, police, musique, B-roll : tout se modifie à la main."],
  ["Règles de campagne", "Durée, format, mentions obligatoires respectés automatiquement.", "bientôt"],
];

export default async function Home() {
  const [landing, user] = await Promise.all([getLanding(), getUser().catch(() => null)]);
  const name = landing.product_name;
  return (
    <div className="lp">
      <header className="lp-bar">
        <span className="lp-logo">{name}</span>
        {user ? <Link href="/app">Mes clips</Link> : <Link href="/connexion">Connexion</Link>}
      </header>

      <section className="lp-hero">
        <h1>Tes vidéos longues → des clips prêts à poster, <em>en quasi illimité</em>.</h1>
        <p>TikTok, Shorts, Reels : {name} trouve les meilleurs moments, cadre, sous-titre et te laisse retoucher.</p>
        <div className="lp-cta">
          {user ? <Link className="lp-btn primary" href="/app">Ouvrir mes clips</Link>
                : <Link className="lp-btn primary" href="/inscription">Créer un compte</Link>}
          {landing.demo.length > 0 && <a className="lp-btn" href="#demo">Voir la démo</a>}
        </div>
      </section>

      {landing.demo.length > 0 && (
        <section id="demo" className="lp-demo">
          {landing.demo.slice(0, 3).map((c) => <DemoClip key={c.id} id={c.id} title={c.title} />)}
        </section>
      )}

      <section className="lp-section">
        <h2>Comment ça marche</h2>
        <ol className="lp-steps">
          {STEPS.map(([t, d], i) => <li key={t}><span>{i + 1}</span><h3>{t}</h3><p>{d}</p></li>)}
        </ol>
      </section>

      <section className="lp-section">
        <h2>Ce qui change tout</h2>
        <div className="lp-features">
          {FEATURES.map(([t, d, soon]) => (
            <div key={t} className="lp-feature"><h3>{t}{soon && <small>{soon}</small>}</h3><p>{d}</p></div>
          ))}
        </div>
      </section>

      <section className="lp-section">
        <h2>Tarifs <small>bêta</small></h2>
        <p className="lp-note">1 crédit = 1 minute de vidéo source. Les retouches dans l&apos;éditeur sont gratuites.</p>
        <div className="lp-plans">
          {landing.plans.map((p) => (
            <div key={p.name} className="lp-plan">
              <h3>{p.name}</h3>
              <p className="lp-price">{p.price_eur} €<span>/mois</span></p>
              <p>{p.credits} crédits</p>
              <Link className="lp-btn" href="/inscription">Commencer</Link>
            </div>
          ))}
        </div>
      </section>

      <footer className="lp-footer">{name} · {new Date().getFullYear()}</footer>
    </div>
  );
}
```

- [ ] **Étape 5 : `web/src/app/landing.css`** :

```css
.lp { min-height: 100dvh; background: radial-gradient(1200px 600px at 80% -10%, #ff2d5533, transparent), #0b0b0f;
  color: #f5f5f7; overflow-x: hidden; }
.lp a { color: inherit; }
.lp-bar { display: flex; justify-content: space-between; align-items: center; max-width: 1100px; margin: 0 auto; padding: 18px 16px; }
.lp-logo { font-weight: 800; letter-spacing: -.02em; font-size: 1.1rem; }
.lp-bar a { text-decoration: none; color: #c7c7d1; }
.lp-hero { max-width: 900px; margin: 0 auto; padding: 56px 16px 32px; text-align: center; }
.lp-hero h1 { font-size: clamp(2rem, 6vw, 3.6rem); line-height: 1.05; letter-spacing: -.03em; margin: 0 0 18px; }
.lp-hero em { font-style: normal; color: #ff2d55; }
.lp-hero p { color: #b5b5c0; font-size: 1.1rem; margin: 0 auto 28px; max-width: 620px; }
.lp-cta { display: flex; gap: 12px; justify-content: center; flex-wrap: wrap; }
.lp-btn { display: inline-block; padding: 13px 20px; border-radius: 12px; border: 1px solid #33333d; text-decoration: none; font-weight: 700; }
.lp-btn.primary { background: #ff2d55; border-color: #ff2d55; color: #fff; }
.lp-demo { display: flex; gap: 16px; justify-content: center; padding: 16px; overflow-x: auto; scroll-snap-type: x mandatory; }
.demo-clip { position: relative; margin: 0; flex: 0 0 min(260px, 70vw); scroll-snap-align: center; }
.demo-clip video { width: 100%; aspect-ratio: 9 / 16; border-radius: 18px; background: #000; display: block; box-shadow: 0 20px 60px #0008; }
.demo-sound { position: absolute; bottom: 10px; left: 50%; transform: translateX(-50%); border: 0; border-radius: 999px;
  padding: 6px 12px; background: #000b; color: #fff; font-size: .8rem; cursor: pointer; }
.lp-section { max-width: 1100px; margin: 0 auto; padding: 56px 16px 0; }
.lp-section h2 { font-size: 1.8rem; letter-spacing: -.02em; margin: 0 0 20px; }
.lp-section h2 small, .lp-feature small { margin-left: 8px; font-size: .7rem; padding: 2px 8px; border-radius: 999px;
  background: #ff2d5522; color: #ff6b81; vertical-align: middle; }
.lp-steps { list-style: none; padding: 0; margin: 0; display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
.lp-steps li, .lp-feature, .lp-plan { padding: 20px; border-radius: 16px; background: #15151c; border: 1px solid #26262f; }
.lp-steps span { display: inline-grid; place-items: center; width: 32px; height: 32px; border-radius: 50%; background: #ff2d55; font-weight: 800; }
.lp-steps h3, .lp-feature h3, .lp-plan h3 { margin: 12px 0 6px; font-size: 1.05rem; }
.lp-steps p, .lp-feature p { margin: 0; color: #b5b5c0; }
.lp-features { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
.lp-note { color: #b5b5c0; margin: -8px 0 20px; }
.lp-plans { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }
.lp-plan { display: grid; gap: 6px; }
.lp-plan p { margin: 0; color: #b5b5c0; }
.lp-price { font-size: 2rem; font-weight: 800; color: #f5f5f7 !important; }
.lp-price span { font-size: .9rem; font-weight: 400; color: #9a9aa6; }
.lp-plan .lp-btn { margin-top: 10px; text-align: center; }
.lp-footer { max-width: 1100px; margin: 0 auto; padding: 56px 16px 32px; color: #6b6b76; font-size: .85rem; }
```

- [ ] **Étape 6 :** supprimer `web/src/app/page.module.css` si `grep -rn "page.module.css" web/src` ne trouve plus
  rien. `docker compose run --rm web npm test` → tout passe ; `npx tsc --noEmit` → aucune erreur.

- [ ] **Étape 7 : vérification réelle** — `curl -s http://127.0.0.1:3010/ | grep -c "Créer un compte"` ≥ 1 ;
  capture Playwright (image `e2e`) de `/` à 390 px et 1440 px : la démo montre les clips, pas de défilement
  horizontal de la page à 390 px (`document.documentElement.scrollWidth <= innerWidth`).

- [ ] **Étape 8 : commit** — `git add -A web && git commit -m "feat(web): page d'accueil avec démo et tarifs
  indicatifs"`.

---

### Tâche 8 : e2e, configuration Docker, README

**Fichiers :**
- Créer : `web/e2e/test_accounts.py`, `web/e2e/helpers.py`
- Modifier : `web/e2e/test_editor.py`, `compose.yaml` (service `e2e`), `README.md`

**Interfaces :**
- Consomme : toutes les routes ; `POST /admin/assign-owner`, `DELETE /admin/users/{email}`,
  `GET /videos/{id}` (`owner_email`) ; jeton `CF_ADMIN_TOKEN`.

- [ ] **Étape 1 : compose** — service `e2e` : ajouter `E2E_ADMIN_TOKEN: ${CF_ADMIN_TOKEN:-}` dans `environment`
  (compose lit `.env` pour l'interpolation) et remplacer la commande par
  `sh -c "pip install -q --break-system-packages playwright==1.49.0 pytest && pytest -q"` (lance tous les tests
  du dossier).

- [ ] **Étape 2 : `web/e2e/helpers.py`** :

```python
"""Outils communs des tests de bout en bout : appels admin à l'API, compte jetable rattaché au clip testé."""
import json
import os
import urllib.request
import uuid
from contextlib import contextmanager

BASE = os.environ.get("E2E_BASE_URL", "http://web:3000")
API = os.environ.get("E2E_API_URL", "http://api:8000")
CLIP = int(os.environ["E2E_CLIP_ID"])
TOKEN = os.environ["E2E_ADMIN_TOKEN"]
PASSWORD = "motdepasse-e2e"


def api(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Admin-Token": TOKEN})
    with urllib.request.urlopen(req) as r:
        return json.load(r) if r.status != 204 else None


@contextmanager
def account_owning_clip():
    """Crée un compte jetable, lui rattache la vidéo du clip testé ; à la fin, rend la vidéo à son propriétaire
    d'avant et supprime le compte. Donne l'e-mail du compte."""
    email = f"e2e-{uuid.uuid4().hex[:8]}@exemple.test"
    video_id = api("GET", f"/clips/{CLIP}")["video_id"]
    previous = api("GET", f"/videos/{video_id}")["owner_email"]
    signup = urllib.request.Request(f"{API}/auth/signup", method="POST",
                                    data=json.dumps({"email": email, "password": PASSWORD}).encode(),
                                    headers={"Content-Type": "application/json"})
    urllib.request.urlopen(signup).close()
    api("POST", "/admin/assign-owner", {"email": email, "video_ids": [video_id]})
    try:
        yield email
    finally:
        api("POST", "/admin/assign-owner", {"email": previous, "video_ids": [video_id]})
        api("DELETE", f"/admin/users/{email}")


def log_in(page, email: str, suite: str = "/app") -> None:
    page.goto(f"{BASE}/connexion?suite={suite}", wait_until="load")
    page.get_by_label("E-mail").fill(email)
    page.get_by_label("Mot de passe").fill(PASSWORD)
    page.get_by_role("button", name="Se connecter").click()
    page.wait_for_url(f"{BASE}{suite}", timeout=20000)
```

- [ ] **Étape 3 : `web/e2e/test_accounts.py`** :

```python
"""Parcours des comptes : inscription → backoffice vide ; connexion → grille → détail → éditeur ; déconnexion."""
import uuid

from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, PASSWORD, account_owning_clip, api, log_in


def test_signup_gives_empty_backoffice():
    email = f"e2e-{uuid.uuid4().hex[:8]}@exemple.test"
    try:
        with sync_playwright() as p:
            page = p.chromium.launch().new_page()
            page.goto(f"{BASE}/", wait_until="load")
            page.get_by_role("link", name="Créer un compte").first.click()
            page.get_by_label("E-mail").fill(email)
            page.get_by_label("Mot de passe").fill(PASSWORD)
            page.get_by_role("button", name="Créer mon compte").click()
            page.wait_for_url(f"{BASE}/app", timeout=20000)    # cookie posé à travers le relais /backend
            expect(page.get_by_text("Aucun clip pour l'instant")).to_be_visible()
            expect(page.get_by_text(email)).to_be_visible()
    finally:
        api("DELETE", f"/admin/users/{email}")


def test_owner_flow_and_logout():
    with account_owning_clip() as email, sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{BASE}/clips/{CLIP}/edit", wait_until="load")
        page.wait_for_url(f"{BASE}/connexion?suite=%2Fclips%2F{CLIP}%2Fedit")
        log_in(page, email)
        page.locator(f"a[href='/app/clips/{CLIP}']").click()
        expect(page.get_by_role("link", name="Modifier dans l'éditeur")).to_be_visible(timeout=20000)
        page.get_by_role("link", name="Modifier dans l'éditeur").click()
        expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)
        page.goto(f"{BASE}/app", wait_until="load")
        page.get_by_role("button", name="Se déconnecter").click()
        page.wait_for_url(f"{BASE}/", timeout=20000)
        page.goto(f"{BASE}/clips/{CLIP}/edit", wait_until="load")
        expect(page).to_have_url(f"{BASE}/connexion?suite=%2Fclips%2F{CLIP}%2Fedit")
```

- [ ] **Étape 4 : `web/e2e/test_editor.py`** — utiliser `helpers` :
  - supprimer ses définitions locales de `BASE`, `API`, `CLIP`, `_api` et importer
    `from helpers import BASE, CLIP, account_owning_clip, api, log_in` ;
  - remplacer chaque `_api(` par `api(` (les appels passent maintenant avec le jeton admin) ;
  - dans `test_edit_save_reload_render`, envelopper le corps :
    `with account_owning_clip() as email:` puis, juste après `page = browser.new_page(...)` et l'abonnement
    `pageerror`, appeler `log_in(page, email, f"/clips/{CLIP}/edit")` au lieu du `page.goto(.../edit)` ;
  - le `finally` existant (`_remettre_a_l_automatique()`) reste à l'extérieur, inchangé à part `api(`.
  - Le lien « Télécharger » vérifié par `page.request.get(...)` utilise le contexte du navigateur connecté : il
    doit toujours répondre 200.

- [ ] **Étape 5 :** `docker compose --profile tools run --rm e2e` → 3 tests passent (≈ quelques minutes à cause
  du rendu de l'éditeur). Vérifier ensuite qu'aucun compte `e2e-` ne reste :
  `docker compose exec -T db psql -U clip -d clip -c "select count(*) from app_user where email like 'e2e-%'"` → 0.

- [ ] **Étape 6 : README** — dans la section « Éditeur de montage », remplacer l'ouverture directe par :

```markdown
## Site (page d'accueil, comptes, backoffice)

```bash
docker compose up -d web      # puis ouvrir http://localhost:3010
```

1. Renseigner `CF_ADMIN_TOKEN` dans `.env` (longue chaîne aléatoire, ex. `openssl rand -hex 32`) : la commande
   `clip` s'en sert pour parler à l'API.
2. Créer son compte sur http://localhost:3010/inscription.
3. Récupérer les clips existants : `clip assign-owner <email>` (toutes les vidéos sans propriétaire ;
   `--video ID` pour une vidéo précise).
4. Le backoffice (http://localhost:3010/app) liste tes clips par vidéo ; chaque clip a sa page (lecture,
   téléchargement, textes à copier) et un bouton vers l'éditeur (`/clips/<id>/edit`).

La page d'accueil se règle dans `config/landing.yaml` (nom du produit, clips de démo, formules indicatives).
```

  et mettre à jour la ligne de lancement de l'e2e : `E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e`
  (lance les tests des comptes et de l'éditeur ; nécessite `CF_ADMIN_TOKEN`).

- [ ] **Étape 7 :** rattacher les clips existants au compte de l'utilisateur **n'est pas fait par l'agent** (il
  n'a pas son e-mail ni son mot de passe) : le rapport final rappelle la marche à suivre (README étape 2–3).

- [ ] **Étape 8 :** suites complètes : `docker compose run --rm test pytest -q`, `docker compose run --rm web npm
  test`, `docker compose --profile tools run --rm e2e` → tout passe.

- [ ] **Étape 9 : commit** — `git add web/e2e compose.yaml README.md && git commit -m "test(web): parcours des
  comptes de bout en bout ; README du site"`.
