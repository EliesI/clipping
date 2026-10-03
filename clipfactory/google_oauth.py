"""Connexion avec Google (OpenID Connect, flux « authorization code » + PKCE S256, côté serveur) : cookie signé de
l'aller-retour, adresse d'autorisation, échange du code et vérification de l'id_token (signature par les clés
publiques de Google, gardées en cache, `iss`, `aud`, `exp`, `nonce`, `email_verified`).

Les messages des exceptions ne contiennent jamais le code, les jetons ni l'id_token : ils peuvent être journalisés."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass
from urllib.parse import urlencode

import httpx
from google.auth import exceptions as google_exceptions
from google.auth import transport
from google.oauth2 import id_token as google_id_token

from clipfactory.accounts import normalize_email, valid_email

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
SCOPE = "openid email profile"
CALLBACK_PATH = "/backend/auth/google/callback"   # adresse de retour vue par le navigateur (relais /backend)
COOKIE = "cf_google"
COOKIE_PATH = "/backend/auth/google"              # le cookie ne part que vers start et callback
FLIGHT_TTL = 600                                  # 10 min pour faire l'aller-retour chez Google
CLOCK_SKEW_S = 10
HTTP_TIMEOUT_S = 10
CERTS_DEFAULT_TTL_S = 3600


class GoogleError(Exception):
    """Aller-retour refusé (échange du code, id_token invalide…). Message sans donnée secrète."""


class GoogleUnverified(GoogleError):
    """Google ne garantit pas l'adresse (email_verified faux) : ni création ni rattachement."""


@dataclass(frozen=True)
class Flight:
    """Données de l'aller-retour, gardées dans le cookie signé entre /start et /callback."""
    state: str
    nonce: str
    verifier: str
    next: str
    locale: str
    issued: int


@dataclass(frozen=True)
class Identity:
    sub: str
    email: str          # normalisée (minuscules)
    name: str | None


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def new_flight(next_path: str, locale: str) -> Flight:
    return Flight(state=secrets.token_urlsafe(32), nonce=secrets.token_urlsafe(32),
                  verifier=secrets.token_urlsafe(64), next=next_path, locale=locale, issued=int(time.time()))


def code_challenge(verifier: str) -> str:
    return _b64(hashlib.sha256(verifier.encode("ascii")).digest())


def _key(secret: str) -> bytes:
    # clé dérivée du secret client : pas de réglage de plus ; une rotation du secret invalide les allers-retours en cours
    return hashlib.sha256(b"clipy-google-flight\0" + secret.encode()).digest()


def seal(flight: Flight, secret: str) -> str:
    body = _b64(json.dumps(asdict(flight), separators=(",", ":")).encode())
    sig = _b64(hmac.new(_key(secret), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


_SEALED = re.compile(r"^[A-Za-z0-9_-]{1,3000}\.[A-Za-z0-9_-]{43}$")


def unseal(value: str | None, secret: str, now: float | None = None) -> Flight | None:
    """Données du cookie si la signature est bonne et qu'il a moins de 10 min ; None sinon."""
    if not value or not _SEALED.fullmatch(value):
        return None
    body, sig = value.split(".")
    expected = _b64(hmac.new(_key(secret), body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_unb64(body))
        flight = Flight(**data)
    except (ValueError, TypeError):
        return None
    if not all(isinstance(getattr(flight, f), str) for f in ("state", "nonce", "verifier", "next", "locale")) \
            or not isinstance(flight.issued, int):
        return None
    age = (time.time() if now is None else now) - flight.issued
    if not 0 <= age <= FLIGHT_TTL:
        return None
    return flight


def authorization_url(client_id: str, redirect_uri: str, flight: Flight) -> str:
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE,
        "state": flight.state, "nonce": flight.nonce, "code_challenge": code_challenge(flight.verifier),
        "code_challenge_method": "S256", "prompt": "select_account",
    })


def _post(url: str, data: dict) -> httpx.Response:
    return httpx.post(url, data=data, headers={"Accept": "application/json"}, timeout=HTTP_TIMEOUT_S)


def _get(url: str) -> httpx.Response:
    return httpx.get(url, timeout=HTTP_TIMEOUT_S)


def exchange_code(code: str, verifier: str, client_id: str, client_secret: str, redirect_uri: str) -> str:
    """id_token renvoyé par Google contre le code (et le verifier PKCE)."""
    try:
        r = _post(TOKEN_URL, {"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                              "client_id": client_id, "client_secret": client_secret, "redirect_uri": redirect_uri})
    except httpx.HTTPError as e:
        raise GoogleError(f"échange du code : réseau ({type(e).__name__})") from None
    if r.status_code != 200:
        raise GoogleError(f"échange du code refusé (HTTP {r.status_code})")
    try:
        token = r.json().get("id_token")
    except ValueError:
        token = None
    if not isinstance(token, str) or not token:
        raise GoogleError("échange du code : pas d'id_token")
    return token


class _Response(transport.Response):
    def __init__(self, status: int, headers: dict, data: bytes):
        self._status, self._headers, self._data = status, headers, data

    @property
    def status(self) -> int:
        return self._status

    @property
    def headers(self) -> dict:
        return self._headers

    @property
    def data(self) -> bytes:
        return self._data


def _max_age(cache_control: str | None) -> int:
    m = re.search(r"max-age=(\d+)", cache_control or "")
    return min(int(m.group(1)), 86400) if m else CERTS_DEFAULT_TTL_S


class CachedCerts(transport.Request):
    """Transport de google-auth limité à la lecture des clés publiques de Google, gardées en mémoire le temps indiqué
    par leur Cache-Control (Google publie les nouvelles clés bien avant de s'en servir)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, _Response]] = {}

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **kwargs):
        if method != "GET":
            raise google_exceptions.TransportError("seule la lecture des clés est prévue")
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(url)
            if hit and hit[0] > now:
                return hit[1]
        try:
            r = _get(url)
        except httpx.HTTPError as e:
            raise google_exceptions.TransportError(f"clés de Google injoignables ({type(e).__name__})") from None
        resp = _Response(r.status_code, dict(r.headers), r.content)
        if r.status_code == 200:
            with self._lock:
                self._cache[url] = (now + _max_age(r.headers.get("cache-control")), resp)
        return resp


certs = CachedCerts()


def verify_id_token(token: str, nonce: str, client_id: str) -> Identity:
    try:
        claims = google_id_token.verify_oauth2_token(token, certs, audience=client_id,
                                                     clock_skew_in_seconds=CLOCK_SKEW_S)
    except (ValueError, google_exceptions.GoogleAuthError) as e:
        # le message de google-auth peut citer des morceaux du jeton : seul le type est gardé
        raise GoogleError(f"id_token refusé ({type(e).__name__})") from None
    # contrôles redoublés : ne pas dépendre du seul comportement de la bibliothèque
    if claims.get("iss") not in ISSUERS:
        raise GoogleError("id_token : émetteur inattendu")
    aud = claims.get("aud")
    if aud != client_id and not (isinstance(aud, list) and client_id in aud):
        raise GoogleError("id_token : audience inattendue")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < time.time() - CLOCK_SKEW_S:
        raise GoogleError("id_token : expiré")
    got_nonce = claims.get("nonce")
    if not isinstance(got_nonce, str) or not hmac.compare_digest(got_nonce.encode(), nonce.encode()):
        raise GoogleError("id_token : nonce invalide")
    sub = claims.get("sub")
    if not isinstance(sub, str) or not 0 < len(sub) <= 255:
        raise GoogleError("id_token : sub invalide")
    email = claims.get("email")
    email = normalize_email(email) if isinstance(email, str) else ""
    if len(email) > 254 or not valid_email(email):
        raise GoogleError("id_token : adresse absente ou invalide")
    if claims.get("email_verified") not in (True, "true"):
        raise GoogleUnverified("adresse non vérifiée par Google")
    name = claims.get("name")
    name = (name.strip() or None) if isinstance(name, str) else None
    return Identity(sub=sub, email=email, name=name)
