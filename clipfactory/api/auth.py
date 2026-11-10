"""Inscription, connexion, déconnexion (spec comptes §5, §7)."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from clipfactory import affiliates, mailer, notifications, pilotage, ratelimit, site_links, traffic
from clipfactory.accounts import (
    COOKIE, SESSION_DAYS, TokenError, clear_failures, close_other_sessions, close_session, consume_token,
    hash_password, issue_token, normalize_email, open_session, record_failure, too_many_attempts, valid_email,
    verify_password,
)
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import AppUser
from clipfactory.legal import load_legal
from clipfactory.settings import get_settings
from clipfactory.usernames import normalize_username, username_problem

router = APIRouter(prefix="/auth")


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = normalize_email(v)
        if not valid_email(v):
            raise ValueError("e-mail invalide")
        return v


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


class TermsIn(BaseModel):
    accept_terms: Literal[True]


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(TokenIn):
    new_password: str = Field(min_length=8, max_length=128)


def set_session_cookie(response: Response, token: str) -> None:
    """Cookie de session (aussi posé au retour de Google, clipfactory/api/google.py)."""
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/",
                        secure=get_settings().secure_cookie)


def _me(user: AppUser) -> dict:
    return {"id": user.id, "email": user.email, "email_verified": user.email_verified_at is not None}


def _send_verification(s, user: AppUser) -> None:
    token = issue_token(s, user, "verify")
    mailer.queue(s, user.email, "verify_email", user.locale, username=user.username,
                 link=site_links.link("verify", user.locale, jeton=token))


@router.get("/providers")
def providers() -> dict:
    """Moyens de connexion proposés en plus de l'e-mail (bouton Google affiché seulement s'il est configuré)."""
    return {"google": get_settings().google_enabled}


@router.post("/terms", status_code=204)
def accept_terms(body: TermsIn, request: Request, s: SessionDep) -> None:
    """Acceptation des CGU/CGV par un compte connecté qui ne les a pas acceptées (compte créé par Google)."""
    user = current_user(request, s)
    user.terms_accepted_at = datetime.now(timezone.utc)
    user.terms_version = load_legal(get_settings().config_dir).version
    s.commit()


@router.get("/username-available")
def username_available(username: str, request: Request, s: SessionDep) -> dict:
    ratelimit.enforce(s, "username_ip", ratelimit.client_ip(request))
    name = normalize_username(username)
    problem = username_problem(name)
    if problem is not None:
        return {"available": False, "reason": problem}
    if s.scalar(select(AppUser.id).where(AppUser.username == name)) is not None:
        return {"available": False, "reason": "taken"}
    return {"available": True, "reason": None}


@router.post("/signup", status_code=201)
def signup(body: SignupIn, request: Request, s: SessionDep, response: Response) -> dict:
    ratelimit.enforce(s, "signup_ip", ratelimit.client_ip(request))
    if s.scalar(select(AppUser).where(AppUser.email == body.email)) is not None:
        raise HTTPException(409, {"code": "email_taken"})
    if s.scalar(select(AppUser.id).where(AppUser.username == body.username)) is not None:
        raise HTTPException(409, {"code": "username_taken"})
    user = AppUser(email=body.email, password_hash=hash_password(body.password), username=body.username,
                   locale=body.locale, terms_accepted_at=datetime.now(timezone.utc),
                   terms_version=load_legal(get_settings().config_dir).version)
    s.add(user)
    try:
        s.flush()
    except IntegrityError:      # course avec une autre inscription
        s.rollback()
        taken = s.scalar(select(AppUser.id).where(AppUser.email == body.email)) is not None
        raise HTTPException(409, {"code": "email_taken" if taken else "username_taken"})
    affiliates.attach_from_cookie(s, user, request.cookies.get(affiliates.COOKIE))
    traffic.attach_source(user, request.cookies.get(traffic.COOKIE))
    pilotage.signup(s, user, "e-mail")
    _send_verification(s, user)
    set_session_cookie(response, open_session(s, user))
    s.commit()
    return _me(user)


@router.post("/login")
def login(body: Credentials, request: Request, s: SessionDep, response: Response) -> dict:
    ratelimit.enforce(s, "login_ip", ratelimit.client_ip(request))
    if too_many_attempts(s, body.email):
        raise ratelimit.too_many("login_ip")
    user = s.scalar(select(AppUser).where(AppUser.email == body.email))
    if user is not None and user.password_hash is None:
        # compte créé par Google, sans mot de passe : « Continuer avec Google » ou « Mot de passe oublié »
        raise HTTPException(401, {"code": "google_account", "message": "Ce compte se connecte avec Google"})
    if user is None or not verify_password(user.password_hash, body.password):
        record_failure(s, body.email)
        s.commit()
        raise HTTPException(401, "E-mail ou mot de passe incorrect")
    clear_failures(s, body.email)
    set_session_cookie(response, open_session(s, user))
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


@router.post("/verify")
def verify_email(body: TokenIn, request: Request, s: SessionDep) -> dict:
    ratelimit.enforce(s, "verify_ip", ratelimit.client_ip(request))
    try:
        user = consume_token(s, body.token, "verify")
    except TokenError as e:
        raise HTTPException(400, {"code": e.code})
    notifications.email_confirmed(s, user)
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
    notifications.email_confirmed(s, user)       # le lien est arrivé
    close_other_sessions(s, user, None)          # toutes les sessions, y compris celle de ce navigateur
    clear_failures(s, user.email)
    s.commit()
    response.delete_cookie(COOKIE, path="/")
