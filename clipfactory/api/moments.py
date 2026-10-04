"""Écran de choix : moments proposés par la recherche (pré-analyse) d'une vidéo longue, puis création d'une vidéo
enfant par passage choisi (moment ± marge, un clip attendu, 6 crédits)."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from clipfactory import credits, pricing
from clipfactory.api.deps import SessionDep, owned_video, verified_user
from clipfactory.api.videos import ingest_kind
from clipfactory.db.models import Moment, Video, VideoState
from clipfactory.queue import enqueue

router = APIRouter()
PASSAGE_PAD_S = 45
MIN_PASSAGE_S, MAX_PASSAGE_S = 10, 90
MAX_PASSAGES = 100


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


@router.get("/me/videos/{video_id}/moments")
def list_moments(video_id: int, request: Request, s: SessionDep) -> dict:
    video = owned_video(request, s, video_id)
    rows = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True))
                     .order_by(Moment.start_s)).all()
    return {"id": video.id, "state": video.state, "title": video.title, "url": video.url,
            "duration_s": video.duration_s, "range_start_s": video.range_start_s, "range_end_s": video.range_end_s,
            "clip_credits": pricing.CLIP_CREDITS,
            "moments": [{"id": m.id, "start_s": m.start_s, "end_s": m.end_s, "score": round(m.score, 1),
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
    owned_video(request, s, video_id)
    credits.lock_balance(s, user.id)                 # verrou du compte : deux validations passent l'une après l'autre
    # populate_existing : la vidéo déjà chargée par owned_video est relue après le verrou (deux clics simultanés)
    video = s.scalar(select(Video).where(Video.id == video_id).with_for_update()
                     .execution_options(populate_existing=True))
    if video.state != VideoState.CHOOSING:
        raise HTTPException(409, {"code": "not_choosing"})
    picked = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True),
                                            Moment.id.in_(body.moment_ids))).all()
    spans = [(m.start_s, m.end_s) for m in picked]
    lo = video.range_start_s or 0.0
    hi = video.range_end_s or video.duration_s or float("inf")
    for e in body.extra:                             # passage à la main : dans la partie analysée
        if not MIN_PASSAGE_S <= e.end_s - e.start_s <= MAX_PASSAGE_S or e.start_s < lo or e.end_s > hi:
            raise HTTPException(422, {"code": "bad_range"})
        spans.append((e.start_s, e.end_s))
    spans = sorted(set(spans))
    if not spans:
        raise HTTPException(422, {"code": "nothing_chosen"})
    if hi == float("inf"):
        hi = max(b for _, b in spans) + PASSAGE_PAD_S
    kids = []
    for a, b in sorted(spans):
        start, end = max(lo, a - PASSAGE_PAD_S), min(hi, b + PASSAGE_PAD_S)
        kid = Video(url=video.url, source_path=video.source_path, title=f"{video.title or 'Vidéo'} · {hms(a)}",
                    channel=video.channel, owner_id=video.owner_id, profile_id=video.profile_id, parent_id=video.id,
                    passage=True, range_start_s=start, range_end_s=end, focus_start_s=a, focus_end_s=b,
                    credits_reserved=pricing.CLIP_CREDITS)
        s.add(kid)
        kids.append(kid)
    s.flush()
    try:
        for kid in kids:
            credits.reserve(s, user, kid, pricing.CLIP_CREDITS)
    except credits.InsufficientCredits:
        s.rollback()
        bal = sum(credits.balance(s, user.id))
        raise HTTPException(402, {"code": "insufficient_credits", "needed": pricing.CLIP_CREDITS * len(spans),
                                  "available": bal}) from None
    for kid in kids:
        enqueue(s, ingest_kind(kid.url), video_id=kid.id)
    video.state = VideoState.DONE
    s.commit()
    return {"created": len(kids)}
