"""Données du backoffice (clips du compte connecté), miniatures et page d'accueil publique."""
import logging
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from clipfactory import blobstore, caption, ratelimit
from clipfactory.api.admin import CamIn
from clipfactory.api.deps import SessionDep, current_user, owned_clip
from clipfactory.api.files import signed_redirect
from clipfactory.db.models import Clip, ClipEdit, OPEN_TASK_STATES, Profile, Render, Task, Template, Video
from clipfactory.landing import load_landing
from clipfactory.legal import load_legal
from clipfactory.montage.store import get_montage
from clipfactory.settings import get_settings
from clipfactory.storage import thumb_key

router = APIRouter()
log = logging.getLogger(__name__)


def template_name(clip: Clip, montage) -> str:
    """Modèle du rendu affiché : celui du montage s'il existe, sinon celui du profil."""
    return montage.style.template if montage else clip.video.profile.template.name


def current_render(s: Session, clip: Clip) -> tuple[str, Render | None]:
    """Modèle du rendu affiché (celui du montage s'il existe, sinon celui du profil) et sa ligne, si ses fichiers n'ont pas expiré."""
    montage, _ = get_montage(s, clip.id)
    name = template_name(clip, montage)
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == clip.id, Template.name == name))
    return name, row if row is not None and clip.files_expired_at is None else None


def clip_status(s: Session, clip: Clip, tasks: list[Task] | None = None) -> str:
    """État affiché ; `tasks` : tâches du clip déjà chargées (par id croissant), sinon lues ici."""
    if tasks is None:
        tasks = s.scalars(select(Task).where(Task.clip_id == clip.id).order_by(Task.id)).all()
    if any(t.kind in ("analyze", "render", "qa") and t.state in OPEN_TASK_STATES for t in tasks):
        return "rendering"
    last_render = next((t for t in reversed(tasks) if t.kind == "render"), None)
    if clip.state == "auto_rejected" or (last_render is not None and last_render.state == "failed"):
        return "failed"
    return "ready" if clip.state in ("approved", "published") else "to_review"


def _title(clip: Clip) -> str:
    tiktok = next((m for m in clip.metadata_rows if m.platform == "tiktok" and m.title), None)
    return tiktok.title if tiktok else clip.moment.title_idea


def _edited(s: Session, clip: Clip) -> bool:
    row = s.scalar(select(ClipEdit).where(ClipEdit.clip_id == clip.id))
    return row is not None and row.data is not None


def thumb_version(row: Render) -> int:
    """Version de la miniature d'un rendu : sa date (un nouveau rendu change l'adresse, l'ancienne reste en cache)."""
    return int(row.created_at.timestamp())


def _cards(s: Session, clips: list[Clip]) -> dict[int, dict]:
    """Cartes de « Mes clips », données lues en un passage pour tous les clips (et non requête par requête)."""
    from clipfactory.db.models import ClipMetadata
    from clipfactory.montage.model import Montage
    ids = [c.id for c in clips]
    if not ids:
        return {}
    edits = {e.clip_id: e for e in s.scalars(select(ClipEdit).where(ClipEdit.clip_id.in_(ids)))}
    renders = {(r.clip_id, name): r for r, name in s.execute(
        select(Render, Template.name).join(Template, Render.template_id == Template.id).where(Render.clip_id.in_(ids)))}
    tasks: dict[int, list[Task]] = {}
    for t in s.scalars(select(Task).where(Task.clip_id.in_(ids)).order_by(Task.id)):
        tasks.setdefault(t.clip_id, []).append(t)
    titles = {m.clip_id: m.title for m in s.scalars(select(ClipMetadata).where(
        ClipMetadata.clip_id.in_(ids), ClipMetadata.platform == "tiktok", ClipMetadata.title.is_not(None)))
        if m.title}
    out = {}
    for c in clips:
        edit = edits.get(c.id)
        montage = Montage.model_validate(edit.data) if edit is not None and edit.data else None
        row = renders.get((c.id, template_name(c, montage)))
        if c.files_expired_at is not None:
            row = None
        out[c.id] = {"id": c.id, "title": titles.get(c.id) or c.moment.title_idea,
                     "duration": round(c.end_s - c.start_s, 2), "status": clip_status(s, c, tasks.get(c.id, [])),
                     "edited": edit is not None and edit.data is not None, "has_render": row is not None,
                     "thumb_v": thumb_version(row) if row is not None else None,
                     "potential": round(c.moment.score * 10)}
    return out


def _card(s: Session, clip: Clip) -> dict:
    return _cards(s, [clip])[clip.id]


@router.get("/me/videos")
def my_videos(request: Request, s: SessionDep) -> list[dict]:
    from sqlalchemy.orm import joinedload, selectinload
    user = current_user(request, s)
    videos = s.scalars(select(Video).where(Video.owner_id == user.id)
                       .options(selectinload(Video.clips).joinedload(Clip.moment),
                                joinedload(Video.profile).joinedload(Profile.template))
                       .order_by(Video.created_at.desc(), Video.id.desc())).unique().all()
    cards = _cards(s, [c for v in videos for c in v.clips])
    return [{"id": v.id, "title": v.title, "channel": v.channel, "duration_s": v.duration_s, "state": v.state,
             "parent_id": v.parent_id, "created_at": v.created_at.isoformat(),
             "at_s": v.focus_start_s if v.passage else None,          # minutage du moment dans la vidéo d'origine
             "clips": [cards[c.id] for c in v.clips]} for v in videos]


@router.get("/me/activity")
def my_activity(request: Request, s: SessionDep) -> dict:
    """Indicateur léger pour rafraîchir « Mes clips » sans recalculer la page : tâches en cours (`busy`) et compteur
    qui bouge quand un clip finit ou qu'une recherche de moments aboutit (`ready`)."""
    user = current_user(request, s)
    mine = select(Video.id).where(Video.owner_id == user.id)
    busy = s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES),
        or_(Task.video_id.in_(mine), Task.clip_id.in_(select(Clip.id).where(Clip.video_id.in_(mine))))))
    clips = s.scalar(select(func.count()).select_from(Clip).where(Clip.video_id.in_(mine), Clip.state != "analyzing"))
    videos = s.scalar(select(func.count()).select_from(Video).where(
        Video.owner_id == user.id, Video.state.in_(("choosing", "no_clips", "failed"))))
    return {"busy": busy, "ready": clips + videos}


@router.get("/me/progress")
def my_progress(request: Request, s: SessionDep) -> dict:
    """Avancement des lots et des recherches de moments en cours (E3) : étapes et temps restant estimé."""
    from clipfactory.progress_view import user_progress
    return user_progress(s, current_user(request, s).id)


@router.get("/me/clips/{clip_id}")
def my_clip(clip_id: int, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)     # le jeton admin ne sert pas ici : page du compte connecté
    clip = owned_clip(request, s, clip_id)
    name, row = current_render(s, clip)
    return {**_card(s, clip), "expired": clip.files_expired_at is not None, "video": {"id": clip.video.id, "title": clip.video.title},
            "render_url": f"/clips/{clip.id}/render?template={name}" if row else None,
            "qa_score": clip.qa_score, "hook": clip.moment.hook,
            # potentiel (0–100), type de vidéo et badges ; contrôles qualité ratés (voyants « à revoir »)
            "potential": round(clip.moment.score * 10), "kind": clip.video.kind,
            "badges": (clip.moment.criteria or {}).get("badges", []),
            "qa_issues": [k for k, ok in ((clip.qa_report or {}).get("checks") or {}).items() if not ok],
            "metadata": {m.platform: {"title": m.title, "description": m.description, "hashtags": m.hashtags}
                         for m in clip.metadata_rows},
            "captions_left": ratelimit.remaining(s, "caption_user", str(user.id))}


class CaptionIn(BaseModel):
    clipy: bool = True          # mention « clip fait avec Clipy (clipy.fr) » dans la ligne de crédit


@router.post("/me/clips/{clip_id}/description")
def my_clip_description(clip_id: int, body: CaptionIn, request: Request, s: SessionDep) -> dict:
    """Description TikTok écrite par Claude à partir des paroles du clip (30 par jour et par compte)."""
    user = current_user(request, s)
    clip = owned_clip(request, s, clip_id)
    key = str(user.id)
    if ratelimit.over(s, "caption_user", key):
        raise HTTPException(429, {"code": "caption_limit", "message": "Tu as atteint la limite de descriptions pour aujourd'hui"})
    ratelimit.record(s, "caption_user", key)
    s.commit()
    try:
        out = caption.generate(s, clip, clipy=body.clipy)
    except Exception:
        log.exception("description du clip %s", clip.id)
        s.rollback()
        raise HTTPException(502, {"code": "caption_failed", "message": "La description n'a pas pu être écrite, réessaie"}) from None
    s.commit()
    return {**out, "captions_left": ratelimit.remaining(s, "caption_user", key)}


@router.get("/clips/{clip_id}/thumb.jpg")
def thumbnail(clip_id: int, request: Request, s: SessionDep) -> RedirectResponse:
    """Miniature du rendu affiché, créée une fois par rendu (clé datée gardée dans sa ligne) : ensuite, ni lecture du
    stockage ni ffmpeg, et la redirection reste en cache dans le navigateur (adresse versionnée par ?v=)."""
    clip = owned_clip(request, s, clip_id)
    _, row = current_render(s, clip)
    if row is None:
        raise HTTPException(404, "pas encore de rendu")
    key = thumb_key(clip.video_id, clip.id, thumb_version(row))
    if row.thumb_path != key:                # nouveau rendu, ou miniature jamais faite : seul passage par le stockage
        if not blobstore.exists(row.path):
            raise HTTPException(404, "pas encore de rendu")
        _make_thumb(row.path, key)
        row.thumb_path = key
        s.commit()
    r = RedirectResponse(blobstore.signed_url(key, content_type="image/jpeg"), status_code=307)
    r.headers["Cache-Control"] = f"private, max-age={max(0, get_settings().signed_url_ttl_s - 600)}"
    return r


def _make_thumb(render_key: str, key: str) -> None:
    """Image à 1 s du rendu (rendu plus court : première image) ; ffmpeg lit seulement le début du fichier par un
    lien signé interne, sans le télécharger en entier."""
    src = blobstore.signed_url(render_key, internal=True)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "thumb.jpg"
        for seek in (["-ss", "1"], []):
            try:
                done = subprocess.run(["ffmpeg", "-v", "error", "-y", *seek, "-i", src, "-frames:v", "1",
                                       "-vf", "scale=480:-2", str(tmp)], capture_output=True, timeout=60)
            except subprocess.TimeoutExpired:   # stockage bloqué : ne pas garder le fil de l'API
                break
            if done.returncode == 0 and tmp.exists() and tmp.stat().st_size:
                blobstore.put_file(key, tmp, "image/jpeg")
                return
    raise HTTPException(404, "miniature indisponible")


@router.get("/landing")
def landing() -> dict:
    cfg = load_landing(get_settings().config_dir)
    return {"plans": [p.model_dump() for p in cfg.plans],
            "demo": [{"id": n, "title": d.title, "duration": d.duration} for n, d in enumerate(cfg.demos, 1)]}


@router.get("/legal")
def legal() -> dict:
    """Identité de l'éditeur et prestataires, lus par les pages légales du site."""
    return load_legal(get_settings().config_dir).model_dump()


@router.get("/landing/demos/{n}/video")
def landing_video(n: int) -> RedirectResponse:
    demos = load_landing(get_settings().config_dir).demos
    if not 1 <= n <= len(demos):
        raise HTTPException(404, "démo introuvable")
    return signed_redirect(demos[n - 1].key, "démo introuvable", content_type="video/mp4")


@router.put("/me/videos/{video_id}/cam")
def my_video_cam(video_id: int, body: CamIn, request: Request, s: SessionDep) -> dict:
    """Zone de webcam choisie dans l'éditeur, appliquée à toute la vidéo (prochains rendus de ses clips) :
    rectangle, [] (pas de webcam) ou null (nouvelle détection). Mêmes règles que la route d'administration."""
    from clipfactory.api.deps import owned_video
    video = owned_video(request, s, video_id)
    if body.box and video.width and video.height:
        x, y, w, h = body.box
        if x + w > video.width or y + h > video.height:
            raise HTTPException(422, f"rectangle hors de l'image ({video.width}×{video.height})")
    video.cam_box = body.box
    s.commit()
    return {"video_id": video.id, "cam_box": video.cam_box}
