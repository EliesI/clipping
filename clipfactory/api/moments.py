"""Écran de choix : moments proposés par la recherche (pré-analyse) d'une vidéo longue, puis création d'une vidéo
enfant par passage choisi (moment ± marge, un clip attendu, 6 crédits ; logique dans `moments_choice`)."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from clipfactory import pricing
from clipfactory.api.deps import SessionDep, owned_video, verified_user
from clipfactory.db.models import Moment
from clipfactory.moments_choice import MAX_PASSAGES, ChoiceError, choose

router = APIRouter()


def game_view(game: dict | None) -> dict | None:
    """Lecture des kills d'une vidéo gaming pour l'écran de choix : jeu (nom affiché) et statut."""
    if not game:
        return None
    from clipfactory.moments.kills import load_games
    from clipfactory.settings import get_settings
    known = load_games(get_settings().config_dir).get(game.get("game") or "")
    return {"status": game.get("status"), "name": known.name if known else game.get("category")}


@router.get("/me/videos/{video_id}/moments")
def list_moments(video_id: int, request: Request, s: SessionDep) -> dict:
    video = owned_video(request, s, video_id)
    rows = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True))
                     .order_by(Moment.start_s, Moment.id)).all()
    return {"id": video.id, "state": video.state, "title": video.title, "url": video.url,
            "duration_s": video.duration_s, "range_start_s": video.range_start_s, "range_end_s": video.range_end_s,
            "clip_credits": pricing.CLIP_CREDITS, "kind": video.kind, "game": game_view(video.game),
            "moments": [{"id": m.id, "start_s": m.start_s, "end_s": m.end_s, "score": round(m.score, 1),
                         "potential": round(m.score * 10), "badges": (m.criteria or {}).get("badges", []),
                         "sensitive": "sensitive" in (m.flags or []),
                         "title": m.title_idea, "reason": m.reason, "sources": m.sources,
                         "prechecked": m.prechecked} for m in rows]}


class Span(BaseModel):
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)


class ChooseIn(BaseModel):
    moment_ids: list[int] = Field(default_factory=list, max_length=MAX_PASSAGES)
    extra: list[Span] = Field(default_factory=list, max_length=MAX_PASSAGES)


@router.post("/me/videos/{video_id}/moments", status_code=201)
def choose_moments(video_id: int, body: ChooseIn, request: Request, s: SessionDep) -> dict:
    user = verified_user(request, s)
    video = owned_video(request, s, video_id)
    try:
        kids = choose(s, video, user, body.moment_ids, [(e.start_s, e.end_s) for e in body.extra])
    except ChoiceError as e:
        raise HTTPException(e.status, e.detail) from None
    s.commit()
    return {"created": len(kids)}
