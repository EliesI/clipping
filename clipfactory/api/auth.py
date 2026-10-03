"""Inscription, connexion, déconnexion (spec comptes §5, §7)."""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from clipfactory import ratelimit
from clipfactory.accounts import (
    COOKIE, SESSION_DAYS, clear_failures, close_session, hash_password, normalize_email, open_session,
    record_failure, too_many_attempts, valid_email, verify_password,
)
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import AppUser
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

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = normalize_username(v)
        if username_problem(v) is not None:
            raise ValueError("pseudo invalide ou réservé")
        return v


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/",
                        secure=get_settings().secure_cookie)


def _me(user: AppUser) -> dict:
    return {"id": user.id, "email": user.email}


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
    user = AppUser(email=body.email, password_hash=hash_password(body.password), username=body.username)
    s.add(user)
    try:
        s.flush()
    except IntegrityError:      # course avec une autre inscription
        s.rollback()
        taken = s.scalar(select(AppUser.id).where(AppUser.email == body.email)) is not None
        raise HTTPException(409, {"code": "email_taken" if taken else "username_taken"})
    _set_cookie(response, open_session(s, user))
    s.commit()
    return _me(user)


@router.post("/login")
def login(body: Credentials, request: Request, s: SessionDep, response: Response) -> dict:
    ratelimit.enforce(s, "login_ip", ratelimit.client_ip(request))
    if too_many_attempts(s, body.email):
        raise ratelimit.too_many("login_ip")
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
