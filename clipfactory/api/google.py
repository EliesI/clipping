"""Connexion avec Google : GET /auth/google/start puis GET /auth/google/callback (voir clipfactory/google_oauth.py).

Le navigateur y arrive par une navigation complète : toute issue est une redirection vers le site (connexion avec un
code d'erreur `?erreur=…`, écran des CGU, page demandée), jamais une page d'erreur de l'API. Routes absentes (404) si
CF_GOOGLE_CLIENT_ID / CF_GOOGLE_CLIENT_SECRET sont vides."""
import hmac
import logging
import re
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clipfactory import affiliates, google_oauth, notifications, pilotage, ratelimit, traffic
from clipfactory.accounts import close_other_sessions, open_session
from clipfactory.api.auth import set_session_cookie
from clipfactory.api.deps import SessionDep
from clipfactory.db.models import AppUser
from clipfactory.settings import Settings, get_settings
from clipfactory.usernames import DISPLAY_NAME_MAX, clean_display_name, suggest_username, usable_base

router = APIRouter(prefix="/auth/google")
log = logging.getLogger(__name__)

LOCALES = ("fr", "en")
LOGIN_PATH = {"fr": "/fr/connexion", "en": "/en/login"}
TERMS_PATH = {"fr": "/fr/accepter-conditions", "en": "/en/accept-terms"}
_UNSAFE = re.compile(r"[\x00-\x20\x7f\\]")


class LinkConflict(Exception):
    """L'adresse appartient à un compte déjà relié à un autre compte Google."""


def safe_next(raw: str | None, locale: str) -> str:
    """Chemin interne de retour (mêmes règles que safeNext du site) ; l'accueil du backoffice sinon."""
    fallback = f"/{locale}/app"
    if not isinstance(raw, str) or len(raw) > 2000 or not raw.startswith("/") or raw.startswith("//") \
            or _UNSAFE.search(raw):
        return fallback
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return fallback
    first = raw.split("/")[1].split("?")[0].split("#")[0]
    return raw if first in LOCALES else f"/{locale}{raw}"


def _settings() -> Settings:
    st = get_settings()
    if not st.google_enabled:
        raise HTTPException(404, "Not Found")
    return st


def _redirect_uri(st: Settings) -> str:
    return st.site_url.rstrip("/") + google_oauth.CALLBACK_PATH


def _to_site(st: Settings, path: str) -> RedirectResponse:
    r = RedirectResponse(st.site_url.rstrip("/") + path, status_code=302)
    r.headers["Cache-Control"] = "no-store"
    r.delete_cookie(google_oauth.COOKIE, path=google_oauth.COOKIE_PATH, httponly=True, samesite="lax",
                    secure=st.secure_cookie)
    return r


def _fail(st: Settings, locale: str, code: str, next_path: str) -> RedirectResponse:
    return _to_site(st, f"{LOGIN_PATH[locale]}?erreur={code}&suite={quote(next_path, safe='')}")


def _throttled(s: Session, bucket: str, request: Request) -> bool:
    ip = ratelimit.client_ip(request)
    if ratelimit.over(s, bucket, ip):
        return True
    ratelimit.record(s, bucket, ip)
    s.commit()
    return False


@router.get("/start")
def start(request: Request, s: SessionDep, next_path: str | None = Query(None, alias="next"),
          locale: str = "fr") -> RedirectResponse:
    st = _settings()
    loc = locale if locale in LOCALES else "fr"
    nxt = safe_next(next_path, loc)
    if _throttled(s, "google_start_ip", request):
        return _fail(st, loc, "rate_limited", nxt)
    flight = google_oauth.new_flight(nxt, loc)
    r = RedirectResponse(google_oauth.authorization_url(st.google_client_id, _redirect_uri(st), flight), 302)
    r.headers["Cache-Control"] = "no-store"
    r.set_cookie(google_oauth.COOKIE, google_oauth.seal(flight, st.google_client_secret),
                 max_age=google_oauth.FLIGHT_TTL, httponly=True, samesite="lax", path=google_oauth.COOKIE_PATH,
                 secure=st.secure_cookie)
    return r


def _find_or_create(s: Session, ident: google_oauth.Identity, locale: str, ref: str | None = None,
                    src: str | None = None) -> AppUser:
    """Compte de cet identifiant Google ; sinon compte de la même adresse, relié ; sinon nouveau compte."""
    user = s.scalar(select(AppUser).where(AppUser.google_sub == ident.sub).with_for_update())
    if user is not None:
        return user
    user = s.scalar(select(AppUser).where(AppUser.email == ident.email).with_for_update())
    if user is not None:
        if user.google_sub is not None:
            raise LinkConflict()
        if user.email_verified_at is None:
            # inscription jamais confirmée : son mot de passe a pu être choisi par quelqu'un qui ne détient pas
            # l'adresse (pré-détournement du compte). Google prouve la détention : ce mot de passe et les sessions
            # ouvertes avec lui ne valent plus (« Mot de passe oublié » permet d'en définir un)
            user.password_hash = None
            close_other_sessions(s, user, None)
            notifications.email_confirmed(s, user)
        user.google_sub = ident.sub
        log.info("connexion Google : compte %s relié", user.id)
        return user
    # « Elies Hariate » → elieshariate (espaces retirés), sinon la partie locale de l'adresse
    name = "".join((ident.name or "").split())
    base = name if usable_base(name) else ident.email.split("@")[0]
    username = suggest_username(base, lambda n: s.scalar(select(AppUser.id).where(AppUser.username == n)) is not None)
    try:
        display_name = clean_display_name((ident.name or "")[:DISPLAY_NAME_MAX])
    except ValueError:
        display_name = None
    user = AppUser(email=ident.email, password_hash=None, google_sub=ident.sub, username=username,
                   display_name=display_name, locale=locale)
    traffic.attach_source(user, src)
    s.add(user)
    s.flush()
    notifications.email_confirmed(s, user)
    affiliates.attach_from_cookie(s, user, ref)
    pilotage.signup(s, user, "Google")
    log.info("connexion Google : compte %s créé", user.id)
    return user


@router.get("/callback")
def callback(request: Request, s: SessionDep, state: str | None = None, code: str | None = None,
             error: str | None = None) -> RedirectResponse:
    st = _settings()
    flight = google_oauth.unseal(request.cookies.get(google_oauth.COOKIE), st.google_client_secret)
    loc = flight.locale if flight and flight.locale in LOCALES else "fr"
    nxt = safe_next(flight.next if flight else None, loc)
    if _throttled(s, "google_callback_ip", request):
        return _fail(st, loc, "rate_limited", nxt)
    if error is not None:
        # refus ou annulation chez Google (access_denied…) : rien d'autre à faire
        log.info("connexion Google annulée (%s)", error if error.replace("_", "").isalnum() and len(error) < 40
                 else "autre")
        return _fail(st, loc, "google_denied", nxt)
    if flight is None or not state or not hmac.compare_digest(state.encode(), flight.state.encode()):
        log.info("connexion Google : state absent, expiré ou différent")
        return _fail(st, loc, "google_state", nxt)
    if not code or len(code) > 2048:
        return _fail(st, loc, "google_failed", nxt)
    try:
        token = google_oauth.exchange_code(code, flight.verifier, st.google_client_id, st.google_client_secret,
                                           _redirect_uri(st))
        ident = google_oauth.verify_id_token(token, flight.nonce, st.google_client_id)
    except google_oauth.GoogleUnverified:
        log.info("connexion Google refusée : adresse non vérifiée par Google")
        return _fail(st, loc, "google_unverified", nxt)
    except google_oauth.GoogleError as e:
        log.warning("connexion Google refusée : %s", e)
        return _fail(st, loc, "google_failed", nxt)
    for attempt in range(2):
        try:
            user = _find_or_create(s, ident, loc, request.cookies.get(affiliates.COOKIE),
                                   request.cookies.get(traffic.COOKIE))
            session_token = open_session(s, user)
            s.commit()
            break
        except LinkConflict:
            s.rollback()
            log.info("connexion Google refusée : adresse déjà reliée à un autre compte Google")
            return _fail(st, loc, "google_conflict", nxt)
        except IntegrityError:      # course avec un autre retour de Google pour la même adresse ou le même pseudo
            s.rollback()
            if attempt:
                log.warning("connexion Google : conflit en base répété")
                return _fail(st, loc, "google_failed", nxt)
    target = nxt if user.terms_accepted_at is not None else f"{TERMS_PATH[loc]}?suite={quote(nxt, safe='')}"
    r = _to_site(st, target)
    set_session_cookie(r, session_token)
    return r
