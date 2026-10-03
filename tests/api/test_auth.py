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
    r = client.post("/auth/signup", json={"email": "  Moi@Ex.FR ", "password": "motdepasse", "username": "Moi_1", "accept_terms": True})
    assert r.status_code == 201 and r.json()["email"] == "moi@ex.fr"
    with sf() as s:
        assert s.query(AppUser).one().username == "moi_1"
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
    assert client.post("/auth/signup", json={"email": "PRIS@ex.fr", "password": "motdepasse", "username": "autre", "accept_terms": True}).status_code == 409
    assert client.post("/auth/signup", json={"email": "pas-un-email", "password": "motdepasse", "username": "pseudo", "accept_terms": True}).status_code == 422
    assert client.post("/auth/signup", json={"email": "a@b.fr", "password": "court", "username": "pseudo", "accept_terms": True}).status_code == 422
    assert client.post("/auth/signup", json={"email": "a@b.fr", "password": "x" * 129, "username": "pseudo", "accept_terms": True}).status_code == 422
    long_email = "a" * 250 + "@b.fr"                            # 255 caractères : au-delà de la limite de 254
    assert client.post("/auth/signup", json={"email": long_email, "password": "motdepasse", "username": "pseudo", "accept_terms": True}).status_code == 422
    assert client.post("/auth/login", json={"email": long_email, "password": "motdepasse"}).status_code == 422
    ok = "a" * 249 + "@b.fr"                                    # 254 : accepté
    assert client.post("/auth/signup", json={"email": ok, "password": "motdepasse", "username": "pseudo", "accept_terms": True}).status_code == 201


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
    r = client.post("/auth/signup", json={"email": "s@ex.fr", "password": "motdepasse", "username": "pseudo", "accept_terms": True})
    assert "Secure" in r.headers["set-cookie"]


def _signup(client, email="a@ex.fr", username="alice", password="motdepasse"):
    return client.post("/auth/signup", json={"email": email, "password": password, "username": username, "accept_terms": True})


def test_signup_username_conflicts_and_case(client, sf):
    assert _signup(client, "a@ex.fr", "Alice").status_code == 201
    r = _signup(client, "b@ex.fr", "ALICE")                      # casse ignorée
    assert r.status_code == 409 and r.json()["detail"] == {"code": "username_taken"}
    r = _signup(client, "a@ex.fr", "autre")
    assert r.status_code == 409 and r.json()["detail"] == {"code": "email_taken"}
    with sf() as s:
        assert s.query(AppUser).count() == 1


@pytest.mark.parametrize("bad", ["ab", "a" * 25, "_abc", "abc_", "a__b", "a-b", "é" * 4, "a b", "abc\n", "alice\n", "\u212aelvin", "caf\u00e9", "ab\u0441", "admin", "ROOT", ""])
def test_signup_invalid_or_reserved_username(client, sf, bad):
    assert _signup(client, "x@ex.fr", bad).status_code == 422
    assert client.post("/auth/signup", json={"email": "x@ex.fr", "password": "motdepasse"}).status_code == 422
    with sf() as s:
        assert s.query(AppUser).count() == 0


def test_username_available(client, sf):
    make_user(sf, "a@ex.fr", username="alice")
    check = lambda u: client.get("/auth/username-available", params={"username": u, "accept_terms": True}).json()
    assert check("bob") == {"available": True, "reason": None}
    assert check("Alice") == {"available": False, "reason": "taken"}
    assert check("a-b") == {"available": False, "reason": "invalid"}
    assert check("ab") == {"available": False, "reason": "invalid"}
    for bad in ("abc\n", "\u212aelvin", "café"):
        assert check(bad) == {"available": False, "reason": "invalid"}, repr(bad)
    assert check("Admin") == {"available": False, "reason": "reserved"}
