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
    email: str = Field(max_length=254)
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
