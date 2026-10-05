"""Banc d'essai (`clip bench`, spec D2 §5) : une vidéo de référence suit le parcours vendu sur un compte technique sans
limite (recherche des moments puis passages des moments cochés, ou clip direct pour une source courte), puis temps
par étape, coût de la recherche par heure de source, coût par clip et marges comparés aux formules
(config/landing.yaml : prix, crédits, heures de recherche incluses)."""
import secrets

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from clipfactory import blobstore, pricing
from clipfactory.accounts import hash_password, normalize_email
from clipfactory.api.videos import create_video
from clipfactory.db.models import (
    AppUser, Clip, ClipState, CreditEntry, CreditKind, Moment, Profile, Task, TaskKind, TaskState, UsageCost, Video,
    VideoState,
)
from clipfactory.landing import load_landing
from clipfactory.moments_choice import ChoiceError, choose
from clipfactory.pipeline.graph import REFUNDED_FAILURE_KINDS
from clipfactory.queue import utcnow
from clipfactory.settings import get_settings
from clipfactory.storage import UPLOAD_ID_RE
from clipfactory.usernames import suggest_username

ORDER = [k.value for k in (TaskKind.INGEST, TaskKind.INGEST_REMOTE, TaskKind.PREANALYZE, TaskKind.TRANSCRIBE,
                           TaskKind.SELECT, TaskKind.METADATA, TaskKind.REFINE, TaskKind.ANALYZE, TaskKind.RENDER,
                           TaskKind.QA)]
OPEN_STATES = (VideoState.QUEUED, VideoState.PREANALYZING, VideoState.CHOOSING, VideoState.PROCESSING)


class BenchRefused(Exception):
    """Demande de banc d'essai refusée (compte non technique, fichier absent…)."""


def bench_user(s: Session, email: str) -> AppUser:
    email = normalize_email(email)
    if not email.startswith("bench"):
        raise BenchRefused("compte technique seulement : adresse bench…@… (jamais un compte réel)")
    user = s.scalar(select(AppUser).where(AppUser.email == email))
    if user is None:
        taken = lambda name: s.scalar(select(AppUser.id).where(AppUser.username == name)) is not None  # noqa: E731
        user = AppUser(email=email, password_hash=hash_password(secrets.token_urlsafe(32)),
                       username=suggest_username("bench", taken), email_verified_at=utcnow(), unlimited=True,
                       notify_clips_ready=False, exclude_from_stats=True)
        s.add(user)
        s.flush()
    elif not user.unlimited:
        raise BenchRefused(f"{email} n'est pas un compte sans limite : choisir un autre compte technique")
    return user


def start(s: Session, email: str, upload_key: str, duration_s: float, profile_name: str,
          title: str | None = None) -> Video:
    """Vidéo créée comme depuis le site (`api.videos.create_video`) : recherche des moments au-delà d'un clip."""
    user = bench_user(s, email)
    prefix = f"uploads/{user.id}/"
    if not upload_key.startswith(prefix) or not UPLOAD_ID_RE.match(upload_key[len(prefix):]):
        raise BenchRefused("clé d'envoi invalide : relancer clip bench")
    if not blobstore.exists(upload_key):
        raise BenchRefused("fichier absent du stockage : relancer clip bench")
    profile = s.scalar(select(Profile).where(Profile.name == profile_name))
    if profile is None:
        raise BenchRefused(f"profil inconnu : {profile_name}")
    # un banc relancé sur la même vidéo ne doit pas finir en doublon : empreintes des essais précédents oubliées
    s.execute(update(Video).where(Video.owner_id == user.id).values(sha256=None))
    return create_video(s, user, profile, source={"source_path": upload_key},
                        title=title or upload_key.rsplit("/", 1)[-1], channel=None, duration=duration_s)


def choose_prechecked(s: Session, video_id: int) -> int:
    """Choix automatique du banc : un passage par moment coché d'office ; renvoie le nombre de passages."""
    video = s.get(Video, video_id)
    user = s.get(AppUser, video.owner_id) if video is not None and video.owner_id is not None else None
    if user is None:
        raise BenchRefused("vidéo inconnue ou sans compte")
    user = bench_user(s, user.email)          # compte technique sans limite seulement : jamais de crédits débités
    ids = list(s.scalars(select(Moment.id).where(Moment.video_id == video.id, Moment.proposal.is_(True),
                                                 Moment.prechecked.is_(True))))
    if not ids:
        raise BenchRefused("aucun moment coché d'office : rien à traiter")
    try:
        return len(choose(s, video, user, ids))
    except ChoiceError as e:
        raise BenchRefused(f"choix refusé : {e.code}") from None


def _offers(per_passage: float | None, per_hour: float | None) -> list[dict]:
    """Marges par formule : l'unité vendue est le passage (ou le clip direct), facturé `CLIP_CREDITS` crédits même
    s'il ne donne aucun clip ; heures de recherche incluses (coût pour nous) ; heure au-delà du forfait vendue
    3600 / `OVERAGE_S_PER_CREDIT` crédits."""
    out = []
    overage_credits_h = 3600 / pricing.OVERAGE_S_PER_CREDIT
    for p in load_landing(get_settings().config_dir).plans:
        per_credit = p.price_eur / p.credits
        price = pricing.CLIP_CREDITS * per_credit
        included = p.preanalysis_h * per_hour if per_hour is not None else None
        full = (p.credits / pricing.CLIP_CREDITS * per_passage + (included or 0.0)) if per_passage is not None else None
        out.append({
            "offer": f"{p.name} {p.price_eur:g} €/{p.credits}", "eur_per_credit": per_credit,
            "passage_price_eur": price,
            "passage_margin": 1 - per_passage / price if per_passage is not None else None,
            "preanalysis_h": p.preanalysis_h, "included_eur": included,
            "included_share": included / p.price_eur if included is not None else None,
            "overage_margin": 1 - per_hour / (overage_credits_h * per_credit) if per_hour is not None else None,
            # formule entièrement consommée : tous les crédits en passages, toutes les heures de recherche utilisées
            "plan_margin": 1 - full / p.price_eur if full is not None else None,
        })
    return out


def _refunded(s: Session, video: Video) -> bool:
    """Passage (ou clip direct) remboursé : écriture `refund`, ou, sur un compte sans limite (aucune écriture),
    doublon ou panne définitive d'une étape remboursée (`graph.REFUNDED_FAILURE_KINDS`). NO_CLIPS reste facturé."""
    if s.scalar(select(CreditEntry.id).where(CreditEntry.video_id == video.id,
                                             CreditEntry.kind == CreditKind.REFUND)) is not None:
        return True
    if video.state == VideoState.DUPLICATE:
        return True
    return video.state == VideoState.FAILED and s.scalar(select(Task.id).where(
        Task.video_id == video.id, Task.state == TaskState.FAILED,
        Task.kind.in_([k.value for k in REFUNDED_FAILURE_KINDS]))) is not None


def report(s: Session, video_id: int) -> dict | None:
    video = s.get(Video, video_id)
    if video is None:
        return None
    kids = s.scalars(select(Video).where(Video.parent_id == video_id).order_by(Video.id)).all()
    ids = [video.id, *(k.id for k in kids)]
    clip_ids = select(Clip.id).where(Clip.video_id.in_(ids))
    tasks = s.scalars(select(Task).where(or_(Task.video_id.in_(ids), Task.clip_id.in_(clip_ids)))).all()
    rows = s.scalars(select(UsageCost).where(UsageCost.video_id.in_(ids))).all()
    stages: dict[str, dict] = {}

    def stage(kind: str) -> dict:
        return stages.setdefault(kind, {"kind": kind, "tasks": 0, "seconds": 0.0, "billed_s": 0.0, "gpu_eur": 0.0,
                                        "brain_eur": 0.0, "workers": set()})

    for t in tasks:
        st = stage(t.kind)
        st["tasks"] += 1
        st["seconds"] += (t.duration_ms or 0) / 1000
    for c in rows:
        st = stage(c.kind)
        st["billed_s"] += (c.billed_ms or 0) / 1000
        st["gpu_eur"] += c.gpu_eur
        st["brain_eur"] += c.brain_eur
        st["workers"].add(c.worker)
    ordered = sorted(stages.values(), key=lambda st: ORDER.index(st["kind"]) if st["kind"] in ORDER else 99)
    for st in ordered:
        st["workers"] = sorted(st["workers"])
        for k in ("seconds", "billed_s"):
            st[k] = round(st[k], 1)
        for k in ("gpu_eur", "brain_eur"):
            st[k] = round(st[k], 4)

    def wall(ts: list[Task]) -> int | None:
        done = [t.finished_at for t in ts if t.finished_at is not None]
        return round((max(done) - video.created_at).total_seconds()) if done else None

    gpu, brain = sum(c.gpu_eur for c in rows), sum(c.brain_eur for c in rows)
    total = gpu + brain
    pre_eur = sum(c.gpu_eur + c.brain_eur for c in rows if c.kind == TaskKind.PREANALYZE)
    clips_eur = total - pre_eur
    searched = video.preanalysis_s is not None
    lo, hi = video.range_start_s or 0.0, video.range_end_s or video.duration_s or 0.0
    hours = (hi - lo) / 3600 if searched else 0.0
    per_hour = pre_eur / hours if searched and hours > 0 else None
    clips = s.scalar(select(func.count()).select_from(Clip).where(Clip.video_id.in_(ids),
                                                                  Clip.state != ClipState.AUTO_REJECTED))
    per_clip = clips_eur / clips if clips else None
    units = kids if searched else [video]                 # unités facturées 6 crédits : passages, ou clip direct
    billed = sum(not _refunded(s, u) for u in units)
    per_passage = clips_eur / billed if billed else None
    finished = video.state not in OPEN_STATES and all(k.state not in OPEN_STATES for k in kids)
    return {"video_id": video.id, "state": video.state, "error": video.error,
            "mode": "choose" if searched else "direct", "finished": finished,
            "source_min": round((video.duration_s or 0) / 60, 2),
            "credits": sum(v.credits_reserved for v in (video, *kids)), "passages": len(kids),
            "passages_failed": sum(k.state in (VideoState.FAILED, VideoState.NO_CLIPS) for k in kids),
            "billed": billed, "clips": clips, "wall_s": wall(tasks),
            "preanalysis_wall_s": wall([t for t in tasks if t.kind == TaskKind.PREANALYZE]),
            "stages": ordered, "gpu_eur": round(gpu, 4), "brain_eur": round(brain, 4), "total_eur": round(total, 4),
            "preanalysis_eur": round(pre_eur, 4), "preanalysis_eur_per_h": per_hour,
            "clips_eur": round(clips_eur, 4), "eur_per_passage_billed": per_passage, "eur_per_clip": per_clip,
            "offers": _offers(per_passage, per_hour)}
