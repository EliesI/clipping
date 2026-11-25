"""Choix des moments d'une recherche (écran de choix, banc d'essai) : une vidéo enfant par passage choisi (moment
± marge, un clip attendu, 1 clip débité), ingestion en file, vidéo parente terminée. Rien n'est validé : l'appelant
valide."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import credits, feedback, pricing
from clipfactory.api.videos import ingest_kind
from clipfactory.db.models import AppUser, Moment, Video, VideoState
from clipfactory.queue import enqueue

PASSAGE_PAD_S = 45
MIN_PASSAGE_S, MAX_PASSAGE_S = 10, 90
MAX_PASSAGES = 100


class ChoiceError(Exception):
    """Choix refusé : statut HTTP et code renvoyés au site (`extra` : détails, ex. crédits manquants)."""

    def __init__(self, status: int, code: str, **extra):
        super().__init__(code)
        self.status, self.code, self.extra = status, code, extra

    @property
    def detail(self) -> dict:
        return {"code": self.code, **self.extra}


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def choose(s: Session, video: Video, user: AppUser, moment_ids: list[int],
           extra: list[tuple[float, float]] = ()) -> list[Video]:
    """Crée les passages des moments `moment_ids` (proposés pour `video`) et des plages `extra` choisies à la main.
    Crédits insuffisants : la transaction est annulée (`s.rollback()`) avant l'erreur 402."""
    credits.lock_balance(s, user.id)                 # verrou du compte : deux validations passent l'une après l'autre
    # populate_existing : la vidéo déjà chargée par l'appelant est relue après le verrou (deux clics simultanés)
    video = s.scalar(select(Video).where(Video.id == video.id).with_for_update()
                     .execution_options(populate_existing=True))
    if video.state != VideoState.CHOOSING:
        raise ChoiceError(409, "not_choosing")
    picked = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True),
                                            Moment.id.in_(moment_ids))).all()
    spans = [(m.start_s, m.end_s) for m in picked]
    lo = video.range_start_s or 0.0
    hi = video.range_end_s or video.duration_s or float("inf")
    for a, b in extra:                               # passage à la main : dans la partie analysée
        if not MIN_PASSAGE_S <= b - a <= MAX_PASSAGE_S or a < lo or b > hi:
            raise ChoiceError(422, "bad_range")
        spans.append((a, b))
    spans = sorted(set(spans))
    if not spans:
        raise ChoiceError(422, "nothing_chosen")
    if hi == float("inf"):
        hi = max(b for _, b in spans) + PASSAGE_PAD_S
    kids = []
    for a, b in spans:
        start, end = max(lo, a - PASSAGE_PAD_S), min(hi, b + PASSAGE_PAD_S)
        kid = Video(url=video.url, source_path=video.source_path, title=f"{video.title or 'Vidéo'} · {hms(a)}",
                    channel=video.channel, owner_id=video.owner_id, profile_id=video.profile_id, parent_id=video.id,
                    passage=True, range_start_s=start, range_end_s=end, focus_start_s=a, focus_end_s=b, kind=video.kind,
                    credits_reserved=pricing.CLIP_CREDITS, agent_run_id=video.agent_run_id,
                    language=video.language if video.agent_run_id else None)   # agent : langue du streamer
        s.add(kid)
        kids.append(kid)
    s.flush()
    try:
        for kid in kids:
            credits.reserve(s, user, kid, pricing.CLIP_CREDITS)
    except credits.InsufficientCredits:
        s.rollback()
        bal = sum(credits.balance(s, user.id))
        raise ChoiceError(402, "insufficient_credits", needed=pricing.CLIP_CREDITS * len(spans),
                          available=bal, unit=credits.CLIPS) from None
    for kid in kids:
        enqueue(s, ingest_kind(kid.url, agent=kid.agent_run_id is not None), video_id=kid.id)
    video.state = VideoState.DONE
    _record_choice(s, video, user, picked, extra)
    return kids


def _record_choice(s: Session, video: Video, user: AppUser, picked: list[Moment],
                   extra: list[tuple[float, float]]) -> None:
    """Pilotage : chaque proposition de l'écran (rang = ordre d'affichage), cochée ou non, et les ajouts à la main."""
    shown = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True))
                      .order_by(Moment.start_s, Moment.id)).all()
    chosen = {m.id for m in picked}
    for m in picked:
        m.selected = True
    feedback.record(s, "choice_made", user_id=user.id, video_id=video.id, algo=shown[0].algo if shown else None,
                    data={"proposals": [{"moment_id": m.id, "rank": i, "score": m.score, "prechecked": m.prechecked,
                                         "checked": m.id in chosen,
                                         "sources": [x.get("detail") for x in m.sources or [] if "t" not in x],
                                         "start_s": m.start_s, "end_s": m.end_s} for i, m in enumerate(shown, 1)],
                          "manual": [{"start_s": a, "end_s": b} for a, b in extra],
                          "range": [video.range_start_s, video.range_end_s]})
