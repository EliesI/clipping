"""Compte connecté : profil (langue), changement de mot de passe, retours d'utilisateurs."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import object_session

from clipfactory import billing, blobstore, ratelimit
from clipfactory.account_deletion import busy, delete_account
from clipfactory.accounts import COOKIE, close_other_sessions, hash_password, verify_password
from clipfactory.api.deps import SessionDep, current_user
from clipfactory.db.models import Affiliate, AppUser, Feedback
from clipfactory.usernames import clean_display_name, normalize_username, username_problem

router = APIRouter()


def _me(u: AppUser) -> dict:
    s = object_session(u)
    return {"affiliate": s is not None and s.scalar(select(Affiliate.id).where(Affiliate.user_id == u.id)) is not None,
            "id": u.id, "email": u.email, "locale": u.locale, "username": u.username, "display_name": u.display_name,
            "email_verified": u.email_verified_at is not None, "notify_clips_ready": u.notify_clips_ready,
            "has_password": u.password_hash is not None, "terms_accepted": u.terms_accepted_at is not None}


class MePatch(BaseModel):
    locale: Literal["fr", "en"] | None = None
    username: str | None = Field(default=None, max_length=64)
    display_name: str | None = Field(default=None, max_length=200)
    notify_clips_ready: bool | None = None

    @field_validator("username")
    @classmethod
    def _username(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = normalize_username(v)
        if username_problem(v) is not None:
            raise ValueError("pseudo invalide ou réservé")
        return v

    @field_validator("display_name")
    @classmethod
    def _display_name(cls, v: str | None) -> str | None:
        return clean_display_name(v)

    @model_validator(mode="after")
    def _no_null_locale_or_username(self):
        # locale/username absents = inchangés ; null explicite refusé (seul display_name peut être effacé)
        for f in ("locale", "username", "notify_clips_ready"):
            if f in self.model_fields_set and getattr(self, f) is None:
                raise ValueError(f"{f} ne peut pas être vide")
        return self


class PasswordIn(BaseModel):
    current_password: str | None = Field(default=None, max_length=128)   # inutile si le compte n'en a pas (Google)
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
    sent = body.model_fields_set
    if body.locale is not None:
        user.locale = body.locale
    if body.username is not None and body.username != user.username:
        if s.scalar(select(AppUser.id).where(AppUser.username == body.username, AppUser.id != user.id)) is not None:
            raise HTTPException(409, {"code": "username_taken"})
        user.username = body.username
    if "display_name" in sent:
        user.display_name = body.display_name
    if body.notify_clips_ready is not None:
        user.notify_clips_ready = body.notify_clips_ready
    try:
        s.commit()
    except IntegrityError:      # course avec un autre compte
        s.rollback()
        raise HTTPException(409, {"code": "username_taken"})
    return _me(user)


@router.post("/auth/password", status_code=204)
def change_password(body: PasswordIn, request: Request, s: SessionDep) -> None:
    user = current_user(request, s)
    key = f"u{user.id}"
    if ratelimit.over(s, "password_change_user", key):
        raise ratelimit.too_many("password_change_user")
    # compte créé par Google, sans mot de passe : « Définir un mot de passe », sans l'ancien
    if user.password_hash is not None and not verify_password(user.password_hash, body.current_password or ""):
        ratelimit.record(s, "password_change_user", key)
        s.commit()
        # 400 et non 401 : le site renvoie vers la connexion sur tout 401
        raise HTTPException(400, "Mot de passe actuel incorrect")
    ratelimit.clear(s, "password_change_user", key)
    user.password_hash = hash_password(body.new_password)
    close_other_sessions(s, user, request.cookies.get(COOKIE))
    s.commit()


@router.post("/feedback", status_code=201)
def send_feedback(body: FeedbackIn, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    ratelimit.enforce(s, "feedback_user", f"u{user.id}")
    row = Feedback(user_id=user.id, kind=body.kind, message=body.message.strip(), page=body.page)
    s.add(row)
    s.commit()
    return {"id": row.id}


class DeleteIn(BaseModel):
    password: str = Field(max_length=128)


@router.delete("/me", status_code=204)
def delete_me(body: DeleteIn, request: Request, s: SessionDep, response: Response) -> None:
    """Suppression définitive du compte, confirmée par le mot de passe."""
    user = current_user(request, s)
    key = f"u{user.id}"
    if ratelimit.over(s, "account_delete_user", key):
        raise ratelimit.too_many("account_delete_user")
    if user.password_hash is None:      # compte Google sans mot de passe : en définir un d'abord (paramètres)
        raise HTTPException(400, {"code": "no_password", "message": "Définis d'abord un mot de passe"})
    if not verify_password(user.password_hash, body.password):
        ratelimit.record(s, "account_delete_user", key)
        s.commit()
        raise HTTPException(400, "Mot de passe incorrect")
    if busy(s, user.id):
        raise HTTPException(409, {"code": "videos_processing"})
    try:
        delete_account(s, user)
    except billing.BillingUnavailable:
        s.rollback()
        raise HTTPException(503, {"code": "billing_unavailable"})
    except blobstore.StorageUnavailable:
        s.rollback()
        raise HTTPException(503, "Stockage indisponible, réessaie dans un instant")
    s.commit()
    response.delete_cookie(COOKIE, path="/")
