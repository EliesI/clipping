import pytest

from clipfactory.settings import get_settings

ORIGIN = "http://localhost:3010"


@pytest.fixture(autouse=True)
def youtube_public(monkeypatch):
    """Les tests de l'ajout utilisent des liens YouTube comme liens ordinaires : YouTube ouvert aux clients (le refus
    par défaut est testé à part, test_customer_youtube_link_refused_and_owner_notified)."""
    monkeypatch.setenv("CF_YOUTUBE_PUBLIC", "1")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def admin_token(monkeypatch):
    monkeypatch.setenv("CF_ADMIN_TOKEN", "test-admin")
    get_settings.cache_clear()
    yield "test-admin"
    get_settings.cache_clear()


def make_user(sf, email: str, password: str | None = "motdepasse", username: str | None = None, verified: bool = True,
              terms: bool = True, google_sub: str | None = None):
    from datetime import datetime, timezone
    from clipfactory.accounts import hash_password
    from clipfactory.db.models import AppUser
    from clipfactory.usernames import suggest_username
    with sf() as s:
        if username is None:
            username = suggest_username(email.split("@")[0],
                                        lambda n: s.query(AppUser).filter_by(username=n).first() is not None)
        now = datetime.now(timezone.utc)
        u = AppUser(email=email, password_hash=hash_password(password) if password is not None else None,
                    username=username, email_verified_at=now if verified else None, google_sub=google_sub,
                    terms_accepted_at=now if terms else None, terms_version="2026-01-01" if terms else None)
        s.add(u)
        s.commit()
        return u


def login(client, email: str, password: str = "motdepasse"):
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r


def follow_signed(r, content: bytes | None = None, attachment: str | None = None):
    """Réponse 307 vers un lien signé du stockage : vérifie que le lien s'ouvre (et son contenu, son nom)."""
    import httpx
    assert r.status_code == 307, r.text
    location = r.headers["location"]
    assert location.startswith(get_settings().s3_public_endpoint)
    got = httpx.get(location)
    assert got.status_code == 200, got.text
    if content is not None:
        assert got.content == content
    if attachment is not None:
        assert got.headers["content-disposition"] == f'attachment; filename="{attachment}"'
    return got
