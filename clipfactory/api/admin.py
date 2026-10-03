"""Routes d'administration de la ligne de commande : rattacher des vidéos à un compte, supprimer un compte,
corriger la webcam d'une vidéo."""
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, model_validator
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from clipfactory.accounts import normalize_email
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.db.models import AppUser, Feedback, Video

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


@router.delete("/users/{email}", status_code=204)
def delete_user(email: str, s: SessionDep) -> Response:
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, "compte inconnu")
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
