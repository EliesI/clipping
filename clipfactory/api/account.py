"""Compte connecté : profil (langue), changement de mot de passe, retours d'utilisateurs."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from clipfactory.accounts import (
    COOKIE, clear_failures, close_other_sessions, hash_password, record_failure, too_many_attempts, verify_password,
)
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import AppUser, Feedback

router = APIRouter()


def _me(u: AppUser) -> dict:
    return {"id": u.id, "email": u.email, "locale": u.locale}


class MePatch(BaseModel):
    locale: Literal["fr", "en"]


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class FeedbackIn(BaseModel):
    kind: Literal["bug", "idea"]
    message: str = Field(min_length=10, max_length=2000)
    page: str = Field(max_length=500)


@router.get("/me")
def get_me(request: Request, s: SessionDep) -> dict:
    return _me(current_user(request, s))


@router.patch("/me")
def patch_me(body: MePatch, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    user.locale = body.locale
    s.commit()
    return _me(user)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordIn, request: Request, s: SessionDep) -> None:
    user = current_user(request, s)
    if too_many_attempts(s, user.email):
        raise HTTPException(429, "Trop de tentatives, réessaie dans quelques minutes")
    if not verify_password(user.password_hash, body.current_password):
        record_failure(s, user.email)
        s.commit()
        # 400 et non 401 : le site renvoie vers la connexion sur tout 401
        raise HTTPException(400, "Mot de passe actuel incorrect")
    clear_failures(s, user.email)
    user.password_hash = hash_password(body.new_password)
    close_other_sessions(s, user, request.cookies.get(COOKIE))
    s.commit()


@router.post("/feedback", status_code=201)
def send_feedback(body: FeedbackIn, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    row = Feedback(user_id=user.id, kind=body.kind, message=body.message.strip(), page=body.page)
    s.add(row)
    s.commit()
    return {"id": row.id}
