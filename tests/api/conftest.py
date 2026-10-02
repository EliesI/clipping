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
