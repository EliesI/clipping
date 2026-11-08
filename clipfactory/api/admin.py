"""Routes d'administration de la ligne de commande : rattacher des vidéos à un compte, supprimer un compte,
corriger la webcam d'une vidéo, crédits, comptes sans limite, coûts, suppression d'une vidéo."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select, update
from sqlalchemy.orm import selectinload

from clipfactory import billing, blobstore, credits, mailer, notifications, usage
from clipfactory.accounts import normalize_email
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.db.models import AppUser, EmailOutbox, Feedback, Video
from clipfactory.storage import is_upload_key, upload_meta_key, video_prefix

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class AssignIn(BaseModel):
    email: str | None
    video_ids: list[int] | None = None

    @model_validator(mode="after")
    def _detach_needs_ids(self) -> "AssignIn":
        if self.email is None and not self.video_ids:
            raise ValueError("détacher demande `video_ids`")
        return self


@router.post("/assign-owner")
def assign_owner(body: AssignIn, s: SessionDep) -> dict:
    owner_id = None
    if body.email is not None:
        user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(body.email)))
        if user is None:
            raise HTTPException(404, f"compte inconnu : {body.email}")
        owner_id = user.id
    q = select(Video).where(Video.id.in_(body.video_ids)) if body.video_ids else \
        select(Video).where(Video.owner_id.is_(None))
    videos = s.scalars(q).all()
    for v in videos:
        v.owner_id = owner_id
    s.commit()
    return {"video_ids": [v.id for v in videos]}


@router.post("/users/{email}/verify", status_code=204)
def verify_user(email: str, s: SessionDep) -> Response:
    """Marque l'adresse d'un compte comme confirmée (tests de bout en bout, comptes de la bêta)."""
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, "compte inconnu")
    notifications.email_confirmed(s, user)
    s.commit()
    return Response(status_code=204)


@router.delete("/users/{email}", status_code=204)
def delete_user(email: str, s: SessionDep) -> Response:
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, "compte inconnu")
    try:
        billing.cancel_for_deletion(s, user.id)
    except (billing.BillingUnavailable, billing.BillingError):
        raise HTTPException(503, "Stripe injoignable : abonnement non résilié, compte gardé")
    s.delete(user)
    s.commit()
    return Response(status_code=204)


@router.get("/feedback")
def list_feedback(s: SessionDep, limit: int = Query(100, ge=1, le=500)) -> list[dict]:
    rows = s.scalars(select(Feedback).options(selectinload(Feedback.user))
                     .order_by(Feedback.created_at.desc(), Feedback.id.desc()).limit(limit))
    return [{"id": f.id, "email": f.user.email, "kind": f.kind, "message": f.message, "page": f.page,
             "created_at": f.created_at.isoformat()} for f in rows]


class CamIn(BaseModel):
    # [x, y, w, h] en pixels source ; [] : pas de webcam (forcé) ; null : pas encore cherchée (nouvelle détection)
    box: list[int] | None

    @model_validator(mode="after")
    def _valid(self) -> "CamIn":
        if self.box is not None and self.box != []:
            if len(self.box) != 4:
                raise ValueError("[x, y, w, h], [] ou null attendu")
            x, y, w, h = self.box
            if x < 0 or y < 0 or w <= 0 or h <= 0:
                raise ValueError("x, y ≥ 0 et w, h > 0 attendus")
        return self


@router.put("/videos/{video_id}/cam")
def set_cam(video_id: int, body: CamIn, s: SessionDep) -> dict:
    """Webcam de la mise en page camsplit corrigée à la main : rectangle, [] (pas de webcam : mise en page auto)
    ou null (oubliée : nouvelle détection à la prochaine analyse). Prise en compte au prochain rendu."""
    video = s.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "vidéo inconnue")
    if body.box and video.width and video.height:
        x, y, w, h = body.box
        if x + w > video.width or y + h > video.height:
            raise HTTPException(422, f"rectangle hors de l'image ({video.width}×{video.height})")
    video.cam_box = body.box
    s.commit()
    return {"video_id": video.id, "cam_box": video.cam_box}


def _user(s, email: str) -> AppUser:
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, f"compte inconnu : {email}")
    return user


def _credits_view(s, user: AppUser) -> dict:
    rows, _ = credits.history(s, user.id, 1)
    balance = {}
    for unit in credits.UNITS:
        monthly, pack = credits.balance(s, user.id, unit)
        balance[str(unit)] = {"monthly": monthly, "pack": pack, "total": monthly + pack}
    return {"email": user.email, "unlimited": user.unlimited, "balance": balance,
            "entries": [{"id": e.id, "delta": e.delta, "unit": e.unit, "pool": e.pool, "kind": e.kind, "video_id": e.video_id,
                         "note": e.note, "created_at": e.created_at.isoformat()} for e in rows]}


class AdjustIn(BaseModel):
    delta: int
    pool: Literal["monthly", "pack"] = "pack"
    unit: Literal["clips", "minutes"] = "clips"
    note: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _not_zero(self) -> "AdjustIn":
        if self.delta == 0:
            raise ValueError("delta ne peut pas être nul")
        return self


@router.get("/credits/{email}")
def get_credits(email: str, s: SessionDep) -> dict:
    return _credits_view(s, _user(s, email))


@router.post("/credits/{email}")
def adjust_credits(email: str, body: AdjustIn, s: SessionDep) -> dict:
    user = _user(s, email)
    try:
        credits.adjust(s, user.id, body.delta, body.pool, body.note.strip(), body.unit)
    except credits.NegativeBalance as e:
        raise HTTPException(409, str(e))
    s.commit()
    return _credits_view(s, user)


@router.get("/credits-check")
def credits_check(s: SessionDep) -> dict:
    mismatches = credits.check(s)
    emails = dict(s.execute(select(AppUser.id, AppUser.email)
                            .where(AppUser.id.in_([m["user_id"] for m in mismatches]))).all()) if mismatches else {}
    return {"ok": not mismatches, "mismatches": [{**m, "email": emails.get(m["user_id"])} for m in mismatches]}


class UnlimitedIn(BaseModel):
    unlimited: bool


@router.put("/users/{email}/unlimited")
def set_unlimited(email: str, body: UnlimitedIn, s: SessionDep) -> dict:
    user = _user(s, email)
    user.unlimited = body.unlimited
    s.commit()
    return {"email": user.email, "unlimited": user.unlimited}


@router.get("/margin")
def get_margin(s: SessionDep, days: int = Query(30, ge=1, le=366)) -> dict:
    return {"days": days, "plans": usage.margin_rows(s, days)}


@router.get("/usage")
def get_usage(s: SessionDep, email: str | None = None, since: date | None = None,
              all_accounts: bool = Query(False, alias="all")) -> dict:
    if all_accounts:
        return {"accounts": usage.account_rows(s, since)}
    if not email:
        raise HTTPException(422, "donner `email` ou `all=true`")
    user = _user(s, email)
    rows = usage.video_rows(s, user.id, since)
    return {"email": user.email, "videos": rows, "totals": usage.totals(rows)}


@router.delete("/videos/{video_id}", status_code=204)
def delete_video(video_id: int, s: SessionDep) -> Response:
    """Supprime une vidéo (clips, tâches), ses fichiers du stockage et son envoi d'origine. Les lignes du registre
    des crédits restent (historique) ; aucun remboursement automatique."""
    video = s.get(Video, video_id)
    if video is None:
        raise HTTPException(404, "vidéo inconnue")
    blobstore.delete_prefix(video_prefix(video.id))
    if is_upload_key(video.source_path):
        blobstore.delete(video.source_path)
        blobstore.delete(upload_meta_key(video.source_path))
    # en SQL (pas s.delete) : la relation Video.clips n'a pas de cascade ORM et mettrait clip.video_id à NULL ;
    # les cascades de la base suppriment clips, moments, tâches ; les doublons perdent leur original
    s.execute(update(Video).where(Video.duplicate_of == video_id).values(duplicate_of=None))
    s.execute(delete(Video).where(Video.id == video_id))
    s.commit()
    return Response(status_code=204)


@router.get("/mails")
def list_mails(s: SessionDep, to: str, limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    """E-mails mis en file pour une adresse (tests de bout en bout) ; jamais en prod, où les liens sont secrets."""
    if mailer._real_send():
        raise HTTPException(404, "indisponible en production")
    rows = s.scalars(select(EmailOutbox).where(EmailOutbox.to_email == normalize_email(to))
                     .order_by(EmailOutbox.id.desc()).limit(limit))
    return [{"id": r.id, "template": r.template, "locale": r.locale, "context": r.context,
             "created_at": r.created_at.isoformat(), "sent_at": r.sent_at.isoformat() if r.sent_at else None}
            for r in rows]
