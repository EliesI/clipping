"""Données du backoffice (clips du compte connecté), miniatures et page d'accueil publique."""
import os
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.api.deps import SessionDep, current_user, owned_clip
from clipfactory.db.models import Clip, ClipEdit, OPEN_TASK_STATES, Render, Task, Template, Video
from clipfactory.landing import load_landing
from clipfactory.montage.store import get_montage
from clipfactory.settings import get_settings
from clipfactory.storage import clip_dir

router = APIRouter()


def current_render(s: Session, clip: Clip) -> tuple[str, Render | None]:
    """Modèle du rendu affiché (celui du montage s'il existe, sinon celui du profil) et sa ligne, si le fichier existe."""
    montage, _ = get_montage(s, clip.id)
    name = montage.style.template if montage else clip.video.profile.template.name
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == clip.id, Template.name == name))
    return name, row if row is not None and Path(row.path).exists() else None


def clip_status(s: Session, clip: Clip) -> str:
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


def _card(s: Session, clip: Clip) -> dict:
    _, row = current_render(s, clip)
    return {"id": clip.id, "title": _title(clip), "duration": round(clip.end_s - clip.start_s, 2),
            "status": clip_status(s, clip), "edited": _edited(s, clip), "has_render": row is not None}


@router.get("/me/videos")
def my_videos(request: Request, s: SessionDep) -> list[dict]:
    user = current_user(request, s)
    videos = s.scalars(select(Video).where(Video.owner_id == user.id).order_by(Video.created_at.desc(), Video.id.desc()))
    return [{"id": v.id, "title": v.title, "channel": v.channel, "duration_s": v.duration_s,
             "created_at": v.created_at.isoformat(), "clips": [_card(s, c) for c in v.clips]} for v in videos]


@router.get("/me/clips/{clip_id}")
def my_clip(clip_id: int, request: Request, s: SessionDep) -> dict:
    current_user(request, s)            # le jeton admin ne sert pas ici : page du compte connecté
    clip = owned_clip(request, s, clip_id)
    name, row = current_render(s, clip)
    return {**_card(s, clip), "video": {"id": clip.video.id, "title": clip.video.title},
            "render_url": f"/clips/{clip.id}/render?template={name}" if row else None,
            "qa_score": clip.qa_score, "hook": clip.moment.hook,
            "metadata": {m.platform: {"title": m.title, "description": m.description, "hashtags": m.hashtags}
                         for m in clip.metadata_rows}}


@router.get("/clips/{clip_id}/thumb.jpg")
def thumbnail(clip_id: int, request: Request, s: SessionDep) -> FileResponse:
    clip = owned_clip(request, s, clip_id)
    _, row = current_render(s, clip)
    if row is None:
        raise HTTPException(404, "pas encore de rendu")
    thumb = clip_dir(clip.video_id, clip.id) / "thumb.jpg"
    if not thumb.exists() or thumb.stat().st_mtime_ns < Path(row.path).stat().st_mtime_ns:
        # nom temporaire unique : deux requêtes simultanées ne se marchent pas dessus
        fd, name = tempfile.mkstemp(suffix=".jpg", prefix=".thumb-", dir=thumb.parent)
        os.close(fd)
        tmp = Path(name)
        try:
            # image à 1 s ; rendu plus court (ffmpeg échoue ou n'écrit rien) : première image
            for seek in (["-ss", "1"], []):
                done = subprocess.run(["ffmpeg", "-v", "error", "-y", *seek, "-i", row.path, "-frames:v", "1",
                                       "-vf", "scale=480:-2", str(tmp)], capture_output=True)
                if done.returncode == 0 and tmp.exists() and tmp.stat().st_size:
                    tmp.replace(thumb)
                    break
            else:
                raise HTTPException(404, "miniature indisponible")
        finally:
            tmp.unlink(missing_ok=True)
    return FileResponse(thumb, media_type="image/jpeg")


def _demo(s: Session) -> list[tuple[Clip, Render]]:
    out = []
    for cid in load_landing(get_settings().config_dir).demo_clips:
        clip = s.get(Clip, cid)
        if clip is None:
            continue
        _, row = current_render(s, clip)
        if row is not None:
            out.append((clip, row))
    return out


@router.get("/landing")
def landing(s: SessionDep) -> dict:
    cfg = load_landing(get_settings().config_dir)
    return {"product_name": cfg.product_name, "plans": [p.model_dump() for p in cfg.plans],
            "demo": [{"id": c.id, "title": _title(c), "duration": round(c.end_s - c.start_s, 2)} for c, _ in _demo(s)]}


@router.get("/landing/clips/{clip_id}/video")
def landing_video(clip_id: int, s: SessionDep) -> FileResponse:
    row = next((r for c, r in _demo(s) if c.id == clip_id), None)
    if row is None:
        raise HTTPException(404, "clip introuvable")
    return FileResponse(row.path, media_type="video/mp4")
