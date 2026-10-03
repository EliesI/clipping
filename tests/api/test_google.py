"""Connexion avec Google, contre un faux Google (aucun réseau) : vraie signature RSA de l'id_token, vérifiée par
google-auth avec un certificat de test servi à la place des clés publiques de Google."""
import base64
import datetime as dt
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from google.auth import crypt
from google.auth import jwt as google_jwt

from clipfactory import google_oauth
from clipfactory.accounts import verify_password
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, UserSession
from clipfactory.settings import get_settings
from tests.api.conftest import ORIGIN, login, make_user

CLIENT_ID = "test-client.apps.googleusercontent.com"
SECRET = "test-client-secret"
SITE = "http://localhost:3010"


def _key_and_cert(kid: str):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, kid)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=1))
            .sign(key, hashes.SHA256()))
    pem_key = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
    return crypt.RSASigner.from_string(pem_key, key_id=kid), cert.public_bytes(serialization.Encoding.PEM).decode()


SIGNER, CERT = _key_and_cert("cle-google")
OTHER_SIGNER, _ = _key_and_cert("cle-google")      # même kid, autre clé : signature fausse


class FakeGoogle:
    """Point d'échange du code et clés publiques ; `claims` : contenu de l'id_token renvoyé au prochain échange."""

    def __init__(self):
        self.claims: dict = {}
        self.signer = SIGNER
        self.token_status = 200
        self.exchanges: list[dict] = []
        self.cert_fetches = 0

    def post(self, url, data):
        assert url == google_oauth.TOKEN_URL
        self.exchanges.append(dict(data))
        if self.token_status != 200:
            return httpx.Response(self.token_status, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"access_token": "ya29.x", "id_token": self.id_token()})

    def get(self, url):
        assert url.startswith("https://www.googleapis.com/oauth2/")
        self.cert_fetches += 1
        return httpx.Response(200, json={"cle-google": CERT}, headers={"cache-control": "public, max-age=3600"})

    def id_token(self) -> str:
        return google_jwt.encode(self.signer, self.claims).decode()


@pytest.fixture
def google(monkeypatch):
    monkeypatch.setenv("CF_GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("CF_GOOGLE_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("CF_SITE_URL", SITE)
    get_settings.cache_clear()
    fake = FakeGoogle()
    monkeypatch.setattr(google_oauth, "_post", fake.post)
    monkeypatch.setattr(google_oauth, "_get", fake.get)
    google_oauth.certs.clear()
    yield fake
    google_oauth.certs.clear()
    get_settings.cache_clear()


@pytest.fixture
def client(sf, data_dir):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN}, follow_redirects=False)
    app.dependency_overrides.clear()


def start(client, next_path="/fr/app/clips", locale="fr"):
    r = client.get("/auth/google/start", params={"next": next_path, "locale": locale})
    assert r.status_code == 302, r.text
    cookie = r.cookies.get(google_oauth.COOKIE)
    params = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    return r, cookie, params


def claims_for(params, **over):
    now = int(time.time())
    c = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "azp": CLIENT_ID, "sub": "1234567890",
         "email": "Elies.Test@Gmail.com", "email_verified": True, "name": "Élies Hariaté", "nonce": params["nonce"],
         "iat": now, "exp": now + 3600}
    c.update(over)
    return {k: v for k, v in c.items() if v is not None}


def callback(client, cookie, **params):
    # le cookie de l'aller-retour est limité à /backend/auth/google (adresse vue par le navigateur) : envoyé à la main
    headers = {"cookie": f"{google_oauth.COOKIE}={cookie}"} if cookie else {}
    client.cookies.clear()
    return client.get("/auth/google/callback", params=params, headers=headers)


def go(client, google, next_path="/fr/app/clips", locale="fr", **over):
    _, cookie, params = start(client, next_path, locale)
    google.claims = claims_for(params, **over)
    return callback(client, cookie, state=params["state"], code="4/code-de-google")


def error_of(r) -> str | None:
    assert r.status_code == 302
    q = parse_qs(urlsplit(r.headers["location"]).query)
    return q.get("erreur", [None])[0]


def test_disabled_without_settings(client, monkeypatch):
    monkeypatch.setenv("CF_GOOGLE_CLIENT_ID", "")
    monkeypatch.setenv("CF_GOOGLE_CLIENT_SECRET", "")
    get_settings.cache_clear()
    try:
        assert client.get("/auth/providers").json() == {"google": False}
        assert client.get("/auth/google/start").status_code == 404
        assert client.get("/auth/google/callback", params={"code": "x", "state": "y"}).status_code == 404
    finally:
        get_settings.cache_clear()


def test_start_redirects_with_state_and_pkce(client, google):
    assert client.get("/auth/providers").json() == {"google": True}
    r, cookie, p = start(client)
    assert r.headers["location"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert p["client_id"] == CLIENT_ID and p["response_type"] == "code" and p["scope"] == "openid email profile"
    assert p["redirect_uri"] == f"{SITE}/backend/auth/google/callback"
    assert p["code_challenge_method"] == "S256" and p["prompt"] == "select_account"
    assert len(p["state"]) >= 43 and len(p["nonce"]) >= 43 and p["state"] != p["nonce"]
    set_cookie = r.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie and "path=/backend/auth/google" in set_cookie
    assert "max-age=600" in set_cookie
    flight = google_oauth.unseal(cookie, SECRET)
    assert flight.state == p["state"] and flight.nonce == p["nonce"] and flight.next == "/fr/app/clips"
    # le verifier n'est jamais dans l'adresse : seul son empreinte S256 y est
    digest = base64.urlsafe_b64encode(hashlib.sha256(flight.verifier.encode()).digest()).rstrip(b"=").decode()
    assert p["code_challenge"] == digest and flight.verifier not in r.headers["location"]


@pytest.mark.parametrize("raw,expected", [
    ("/fr/app/clips?x=1", "/fr/app/clips?x=1"), ("/app", "/fr/app"), ("//evil.com", "/fr/app"),
    ("https://evil.com", "/fr/app"), ("/\\evil.com", "/fr/app"), ("/\t/evil.com", "/fr/app"), (None, "/fr/app"),
])
def test_start_filters_next(client, google, raw, expected):
    r = client.get("/auth/google/start", params={"locale": "fr", **({"next": raw} if raw is not None else {})})
    assert google_oauth.unseal(r.cookies.get(google_oauth.COOKIE), SECRET).next == expected


def test_callback_creates_verified_account_then_terms(client, google, sf):
    r = go(client, google, locale="en", next_path="/en/app/clips")
    assert r.status_code == 302
    # pas encore de CGU acceptées : l'écran des CGU, avec la suite
    assert r.headers["location"] == f"{SITE}/en/accept-terms?suite=%2Fen%2Fapp%2Fclips"
    cookies = r.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("cf_session="))
    assert "httponly" in session.lower() and "samesite=lax" in session.lower()
    assert any(c.startswith(f"{google_oauth.COOKIE}=") and "max-age=0" in c.lower() for c in cookies)
    ex = google.exchanges[0]
    assert ex["code"] == "4/code-de-google" and ex["client_secret"] == SECRET and ex["code_verifier"]
    assert ex["redirect_uri"] == f"{SITE}/backend/auth/google/callback"
    with sf() as s:
        u = s.query(AppUser).one()
        assert (u.email, u.google_sub, u.username, u.display_name, u.locale) == \
            ("elies.test@gmail.com", "1234567890", "elieshariate", "Élies Hariaté", "en")
        assert u.password_hash is None and u.email_verified_at is not None and u.terms_accepted_at is None
    token = session.split(";")[0].split("=", 1)[1]
    client.cookies.set("cf_session", token)
    me = client.get("/me").json()
    assert me["email_verified"] and not me["has_password"] and not me["terms_accepted"]
    # sans CGU acceptées : ni ajout de vidéo ni paiement
    assert client.post("/me/videos", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}).status_code == 403
    assert client.post("/auth/terms", json={"accept_terms": False}).status_code == 422
    assert client.post("/auth/terms", json={"accept_terms": True}).status_code == 204
    with sf() as s:
        u = s.query(AppUser).one()
        assert u.terms_accepted_at is not None and u.terms_version
    assert client.get("/me").json()["terms_accepted"]
    # deuxième connexion : directement la page demandée, même compte
    r = go(client, google, next_path="/fr/app")
    assert r.headers["location"] == f"{SITE}/fr/app"
    with sf() as s:
        assert s.query(AppUser).count() == 1


def test_username_suffix_and_fallback(client, google, sf):
    make_user(sf, "autre@ex.fr", username="elieshariate")
    go(client, google)
    go(client, google, sub="999", email="xi@ex.fr", name="习近")      # nom sans lettres latines : partie locale
    with sf() as s:
        names = {u.email: u.username for u in s.query(AppUser)}
    assert names["elies.test@gmail.com"] == "elieshariate2"
    assert names["xi@ex.fr"] == "user_xi"


def test_links_existing_password_account(client, google, sf):
    make_user(sf, "elies.test@gmail.com", username="moi")
    r = go(client, google)
    assert r.headers["location"] == f"{SITE}/fr/app/clips"
    with sf() as s:
        u = s.query(AppUser).one()
        assert u.google_sub == "1234567890" and u.username == "moi" and verify_password(u.password_hash, "motdepasse")
    client.cookies.clear()
    login(client, "elies.test@gmail.com")      # le mot de passe marche toujours


def test_linking_unverified_account_drops_its_password(client, google, sf):
    # inscription jamais confirmée : le mot de passe a pu être posé par un tiers qui ne détient pas l'adresse
    make_user(sf, "elies.test@gmail.com", username="moi", verified=False)
    client.post("/auth/login", json={"email": "elies.test@gmail.com", "password": "motdepasse"})
    with sf() as s:
        assert s.query(UserSession).count() == 1
    go(client, google)
    with sf() as s:
        u = s.query(AppUser).one()
        assert u.email_verified_at is not None and u.google_sub == "1234567890" and u.password_hash is None
        assert s.query(UserSession).count() == 1     # la session d'avant est fermée, seule celle de Google reste


def test_refuses_unverified_google_email(client, google, sf):
    make_user(sf, "elies.test@gmail.com", username="moi")
    r = go(client, google, email_verified=False)
    assert error_of(r) == "google_unverified"
    assert r.headers["location"].startswith(f"{SITE}/fr/connexion?")
    assert go(client, google, email_verified=None).headers["location"].count("google_unverified") == 1
    with sf() as s:
        assert s.query(AppUser).one().google_sub is None
        assert s.query(UserSession).count() == 0


def test_sub_already_linked(client, google, sf):
    # identifiant déjà relié : ce compte-là, même si Google donne une autre adresse
    make_user(sf, "ancien@ex.fr", password=None, username="ancien", google_sub="1234567890")
    make_user(sf, "elies.test@gmail.com", username="autre")
    r = go(client, google)
    assert r.headers["location"] == f"{SITE}/fr/app/clips"
    assert client.get("/me").json()["email"] == "ancien@ex.fr"
    # adresse d'un compte relié à un AUTRE compte Google : refus
    r = go(client, google, sub="555", email="ancien@ex.fr")
    assert error_of(r) == "google_conflict"
    with sf() as s:
        assert s.query(AppUser).filter_by(email="ancien@ex.fr").one().google_sub == "1234567890"


@pytest.mark.parametrize("over", [
    {"nonce": "autre-nonce"}, {"nonce": None}, {"aud": "autre-client"}, {"iss": "https://evil.example"},
    {"exp": int(time.time()) - 600, "iat": int(time.time()) - 4000}, {"sub": None}, {"email": None},
])
def test_rejects_invalid_id_token(client, google, sf, over):
    r = go(client, google, **over)
    assert error_of(r) == "google_failed"
    with sf() as s:
        assert s.query(AppUser).count() == 0 and s.query(UserSession).count() == 0


def test_rejects_bad_signature(client, google, sf):
    google.signer = OTHER_SIGNER
    assert error_of(go(client, google)) == "google_failed"
    with sf() as s:
        assert s.query(AppUser).count() == 0


def test_state_checks(client, google, sf):
    _, cookie, params = start(client)
    google.claims = claims_for(params)
    assert error_of(callback(client, cookie, state="autre", code="c")) == "google_state"
    assert error_of(callback(client, None, state=params["state"], code="c")) == "google_state"
    forged = cookie[:-2] + ("AA" if not cookie.endswith("AA") else "BB")
    assert error_of(callback(client, forged, state=params["state"], code="c")) == "google_state"
    # cookie signé avec une autre clé, ou trop vieux
    other = google_oauth.seal(google_oauth.unseal(cookie, SECRET), "autre-secret")
    assert error_of(callback(client, other, state=params["state"], code="c")) == "google_state"
    old = google_oauth.new_flight("/fr/app", "fr")
    old = google_oauth.Flight(**{**old.__dict__, "state": params["state"], "issued": int(time.time()) - 601})
    assert error_of(callback(client, google_oauth.seal(old, SECRET), state=params["state"], code="c")) == "google_state"
    assert google.exchanges == []        # le code n'est jamais échangé sans state valable
    with sf() as s:
        assert s.query(AppUser).count() == 0


def test_access_denied_and_failed_exchange(client, google, sf):
    _, cookie, params = start(client, next_path="/fr/app/settings")
    r = callback(client, cookie, error="access_denied", state=params["state"])
    assert error_of(r) == "google_denied"
    assert r.headers["location"] == f"{SITE}/fr/connexion?erreur=google_denied&suite=%2Ffr%2Fapp%2Fsettings"
    google.token_status = 400
    assert error_of(go(client, google)) == "google_failed"
    google.token_status = 200
    _, cookie, params = start(client)
    assert error_of(callback(client, cookie, state=params["state"])) == "google_failed"     # pas de code
    with sf() as s:
        assert s.query(AppUser).count() == 0


def test_certs_are_cached(client, google):
    go(client, google)
    go(client, google)
    assert google.cert_fetches == 1


def test_logs_never_contain_secrets(client, google, caplog):
    caplog.set_level("INFO")
    go(client, google)
    go(client, google, nonce="mauvais")
    token = google.id_token()
    text = caplog.text
    assert "4/code-de-google" not in text and SECRET not in text
    assert token.split(".")[1] not in text and "ya29" not in text


def test_google_account_password_login_and_set_password(client, google, sf):
    go(client, google)
    client.post("/auth/terms", json={"accept_terms": True})
    client.cookies.clear()
    r = client.post("/auth/login", json={"email": "elies.test@gmail.com", "password": "nimportequoi"})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "google_account"
    go(client, google)
    # suppression du compte : un mot de passe d'abord
    assert client.request("DELETE", "/me", json={"password": "x"}).json()["detail"]["code"] == "no_password"
    # « Définir un mot de passe » : sans l'ancien
    assert client.post("/auth/password", json={"new_password": "nouveaumdp"}).status_code == 204
    assert client.get("/me").json()["has_password"]
    client.cookies.clear()
    login(client, "elies.test@gmail.com", "nouveaumdp")
    # désormais l'ancien est exigé
    assert client.post("/auth/password", json={"new_password": "encoreunautre"}).status_code == 400
    assert client.post("/auth/password", json={"current_password": "nouveaumdp",
                                               "new_password": "encoreunautre"}).status_code == 204


def test_google_account_forgot_password(client, google, sf):
    from clipfactory.accounts import issue_token
    go(client, google)
    with sf() as s:
        token = issue_token(s, s.query(AppUser).one(), "reset")
        s.commit()
    client.cookies.clear()
    assert client.post("/auth/password/reset", json={"token": token, "new_password": "mdpchoisi"}).status_code == 204
    login(client, "elies.test@gmail.com", "mdpchoisi")


def test_terms_requires_session(client):
    client.cookies.clear()
    assert client.post("/auth/terms", json={"accept_terms": True}).status_code == 401


def test_flight_cookie_roundtrip():
    f = google_oauth.new_flight("/fr/app", "fr")
    sealed = google_oauth.seal(f, SECRET)
    assert google_oauth.unseal(sealed, SECRET) == f
    assert google_oauth.unseal(sealed, "autre") is None
    body, sig = sealed.split(".")
    tampered = base64.urlsafe_b64encode(json.dumps({**f.__dict__, "next": "//evil.com"}).encode()).rstrip(b"=")
    assert google_oauth.unseal(f"{tampered.decode()}.{sig}", SECRET) is None
    assert google_oauth.unseal("pas-un-cookie", SECRET) is None


def test_new_google_account_gets_the_welcome_email_once(client, google, sf):
    from clipfactory.db.models import EmailOutbox
    go(client, google)
    with sf() as s:
        assert [r.template for r in s.query(EmailOutbox)] == ["welcome"]
        assert "ajouter=1" in s.query(EmailOutbox).one().context["link"]
