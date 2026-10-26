"""API de l'usine : soumettre des vidéos, suivre le traitement, consulter et modifier les clips."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.api.deps import SessionDep, get_session, owned_clip, require_admin
from clipfactory.api.files import signed_redirect
from clipfactory.api.schemas import (
    ClipDetail, ClipPatch, ClipSummary, RerenderIn, TaskOut, VideoDetail, VideoIn, VideoOut,
)
from clipfactory.db.models import (
    Clip, ClipMetadata, ClipState, Profile, Render, Task, TaskKind, TaskState, Template, Video, VideoState,
)
from clipfactory.montage.store import get_montage
from clipfactory.pipeline.graph import update_video_state
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import qa_key, source_key
from clipfactory.urls import normalize_url  # noqa: F401  (utilisée par submit_video, importée par les tests)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_settings()   # en prod : refus de démarrer si un réglage requis manque (MissingProductionSettings)
    yield


app = FastAPI(title="Usine à clips", lifespan=lifespan)


class _HideOAuthQuery(logging.Filter):
    """Journal d'accès d'uvicorn : la query du retour de Google (code, state) n'est jamais écrite."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) \
                and args[2].startswith("/auth/google/") and "?" in args[2]:
            record.args = (*args[:2], args[2].split("?", 1)[0] + "?…", *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_HideOAuthQuery())


@app.exception_handler(blobstore.StorageUnavailable)
async def storage_unavailable(request, exc) -> JSONResponse:
    return JSONResponse({"detail": "Stockage indisponible, réessaie dans un instant"}, status_code=503)


@app.exception_handler(blobstore.StorageNotFound)
async def storage_not_found(request, exc) -> JSONResponse:
    return JSONResponse({"detail": "fichier introuvable"}, status_code=404)


from clipfactory.api.account import router as account_router  # noqa: E402
from clipfactory.api.affiliate import admin as affiliate_admin_router  # noqa: E402
from clipfactory.api.affiliate import router as affiliate_router  # noqa: E402
from clipfactory.api.admin import router as admin_router  # noqa: E402
from clipfactory.api.admin_gpu import router as admin_gpu_router  # noqa: E402
from clipfactory.api.billing import router as billing_router  # noqa: E402
from clipfactory.api.changelog import router as changelog_router  # noqa: E402
from clipfactory.api.auth import router as auth_router  # noqa: E402
from clipfactory.api.csp import router as csp_router  # noqa: E402
from clipfactory.api.editor import make_router  # noqa: E402
from clipfactory.api.google import router as google_router  # noqa: E402
from clipfactory.api.health import router as health_router  # noqa: E402
from clipfactory.api.me import router as me_router  # noqa: E402
from clipfactory.api.videos import router as videos_router  # noqa: E402
from clipfactory.api.moments import router as moments_router  # noqa: E402
from clipfactory.api.tiktok import router as tiktok_router  # noqa: E402
from clipfactory.api.traffic import admin as traffic_admin_router  # noqa: E402
from clipfactory.api.traffic import router as traffic_router  # noqa: E402
from clipfactory.api.workers import router as workers_router  # noqa: E402

app.include_router(make_router(get_session))
app.include_router(auth_router)
app.include_router(google_router)
app.include_router(tiktok_router)
app.include_router(traffic_router)
app.include_router(traffic_admin_router)
app.include_router(csp_router)
app.include_router(admin_router)
app.include_router(admin_gpu_router)
app.include_router(me_router)
app.include_router(account_router)
app.include_router(videos_router)
app.include_router(moments_router)
app.include_router(billing_router)
app.include_router(affiliate_router)
app.include_router(affiliate_admin_router)
app.include_router(changelog_router)
app.include_router(health_router)
app.include_router(workers_router)


def _video_out(v: Video, existing: bool = False) -> VideoOut:
    return VideoOut(id=v.id, state=v.state, url=v.url, title=v.title, existing=existing)


def _clip_summary(c: Clip) -> ClipSummary:
    return ClipSummary(id=c.id, video_id=c.video_id, state=c.state, start_s=c.start_s, end_s=c.end_s,
                       qa_score=c.qa_score, title_idea=c.moment.title_idea)


def _task_out(t: Task) -> TaskOut:
    return TaskOut(id=t.id, kind=t.kind, state=t.state, video_id=t.video_id, clip_id=t.clip_id,
                   attempts=t.attempts, duration_ms=t.duration_ms, error=t.error, payload=t.payload)


def _get(s: Session, model, id_: int):
    row = s.get(model, id_)
    if row is None:
        raise HTTPException(404, f"{model.__tablename__} {id_} introuvable")
    return row


@app.post("/videos", response_model=VideoOut, status_code=201, dependencies=[Depends(require_admin)])
def submit_video(body: VideoIn, s: SessionDep, response: Response) -> VideoOut:
    profile = s.scalar(select(Profile).where(Profile.name == body.profile))
    if profile is None:
        raise HTTPException(404, f"profil inconnu : {body.profile}")
    if body.url is not None:
        url = normalize_url(body.url)
        existing = s.scalar(select(Video).where(Video.url == url, Video.state != VideoState.FAILED))
        if existing is not None:
            response.status_code = 200
            return _video_out(existing, existing=True)
        video = Video(url=url, profile_id=profile.id)
    else:
        name = Path(body.path).name
        inbox = (get_settings().data_dir / "inbox").resolve()
        path = inbox / name
        # un vrai fichier, situé dans l'inbox une fois les liens symboliques résolus
        if name in ("", ".", "..") or not path.is_file() or not path.resolve().is_relative_to(inbox):
            raise HTTPException(400, f"fichier absent de data/inbox : {name}")
        video = Video(source_path=str(path), profile_id=profile.id)
    s.add(video)
    s.flush()
    enqueue(s, TaskKind.INGEST, video_id=video.id)
    s.commit()
    return _video_out(video)


@app.get("/videos", response_model=list[VideoOut], dependencies=[Depends(require_admin)])
def list_videos(s: SessionDep, limit: Annotated[int, Query(ge=1, le=500)] = 20) -> list[VideoOut]:
    return [_video_out(v) for v in s.scalars(select(Video).order_by(Video.id.desc()).limit(limit))]


@app.get("/videos/{video_id}", response_model=VideoDetail, dependencies=[Depends(require_admin)])
def video_detail(video_id: int, s: SessionDep) -> VideoDetail:
    v = _get(s, Video, video_id)
    clip_ids = [c.id for c in v.clips]
    tasks = s.scalars(select(Task).where((Task.video_id == v.id) | Task.clip_id.in_(clip_ids)).order_by(Task.id))
    return VideoDetail(**_video_out(v).model_dump(), language=v.language, duration_s=v.duration_s, error=v.error,
                       owner_email=v.owner.email if v.owner else None,
                       clips=[_clip_summary(c) for c in v.clips], tasks=[_task_out(t) for t in tasks])


@app.get("/clips", response_model=list[ClipSummary], dependencies=[Depends(require_admin)])
def list_clips(s: SessionDep, state: str | None = None) -> list[ClipSummary]:
    q = select(Clip).order_by(Clip.id)
    if state:
        q = q.where(Clip.state == state)
    return [_clip_summary(c) for c in s.scalars(q)]


def _clip_detail(s: Session, c: Clip) -> ClipDetail:
    names = s.scalars(select(Template.name).join(Render, Render.template_id == Template.id)
                      .where(Render.clip_id == c.id))
    meta = {m.platform: {"title": m.title, "description": m.description, "hashtags": m.hashtags,
                         "edited": m.edited} for m in c.metadata_rows}
    return ClipDetail(**_clip_summary(c).model_dump(), hook=c.moment.hook, qa_report=c.qa_report,
                      metadata=meta, renders=list(names))


@app.get("/clips/{clip_id}", response_model=ClipDetail, dependencies=[Depends(require_admin)])
def clip_detail(clip_id: int, s: SessionDep) -> ClipDetail:
    return _clip_detail(s, _get(s, Clip, clip_id))


@app.patch("/clips/{clip_id}", response_model=ClipDetail, dependencies=[Depends(require_admin)])
def patch_clip(clip_id: int, body: ClipPatch, s: SessionDep) -> ClipDetail:
    c = _get(s, Clip, clip_id)
    if body.state:
        c.state = body.state
    for platform, text in (body.metadata or {}).items():
        row = s.scalar(select(ClipMetadata).where(ClipMetadata.clip_id == c.id, ClipMetadata.platform == platform))
        row = row or ClipMetadata(clip_id=c.id, platform=platform, description="", hashtags=[])
        for field, value in text.model_dump(exclude_none=True).items():
            setattr(row, field, value)
        row.edited = True
        s.add(row)
    s.commit()
    s.refresh(c)
    return _clip_detail(s, c)


@app.get("/clips/{clip_id}/render")
def clip_render(clip_id: int, request: Request, s: SessionDep, template: str | None = None,
                download: bool = False) -> RedirectResponse:
    c = owned_clip(request, s, clip_id)
    if c.files_expired_at is not None:
        raise HTTPException(404, "Clip expiré")
    name = template or c.video.profile.template.name
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == c.id, Template.name == name))
    if row is None:
        raise HTTPException(404, "rendu introuvable")
    _record_use(request, s, c, download, name)
    slug = get_settings().product_slug
    return signed_redirect(row.path, "rendu introuvable", content_type="video/mp4",
                           download_name=f"{slug}-clip-{c.id}.mp4" if download else None)


def _record_use(request: Request, s: Session, clip: Clip, download: bool, template: str) -> None:
    """Pilotage : lecture (une par jour) ou téléchargement (un par heure) du propriétaire ; rien pour l'admin."""
    from datetime import timedelta

    from clipfactory import feedback
    from clipfactory.api.deps import is_admin
    from clipfactory.montage.store import get_montage
    if is_admin(request) or clip.video.owner_id is None:
        return
    try:
        kind, window = ("clip_downloaded", timedelta(hours=1)) if download else ("clip_viewed", timedelta(days=1))
        if feedback.recent(s, kind, clip.video.owner_id, clip.id, window):
            return
        data = {"template": template, "edited": get_montage(s, clip.id)[0] is not None} if download else {}
        feedback.record(s, kind, user_id=clip.video.owner_id, video_id=clip.video_id, clip_id=clip.id, data=data)
        s.commit()
    except Exception:  # noqa: BLE001 — la mesure ne bloque jamais la lecture ni le téléchargement
        logging.getLogger(__name__).exception("événement de lecture non enregistré")
        s.rollback()


@app.get("/clips/{clip_id}/qa.png")
def clip_qa_sheet(clip_id: int, request: Request, s: SessionDep) -> RedirectResponse:
    c = owned_clip(request, s, clip_id)
    return signed_redirect(qa_key(c.video_id, c.id), "planche de contrôle introuvable", content_type="image/png")


@app.post("/clips/{clip_id}/rerender", status_code=202, response_model=TaskOut, dependencies=[Depends(require_admin)])
def rerender(clip_id: int, body: RerenderIn, s: SessionDep) -> TaskOut:
    c = _get(s, Clip, clip_id)
    if s.scalar(select(Template).where(Template.name == body.template)) is None:
        raise HTTPException(404, f"modèle de style inconnu : {body.template}")
    if c.video.source_expired_at is not None or not blobstore.exists(source_key(c.video_id)):
        raise HTTPException(409, "vidéo source supprimée : rerender impossible")
    montage, _ = get_montage(s, c.id)
    if montage is not None and montage.style.template != body.template:
        # le rendu d'un clip monté suit le modèle du montage : l'autre modèle ne serait jamais rendu
        raise HTTPException(409, "ce clip a un montage : change le modèle dans l'éditeur")
    task = enqueue(s, TaskKind.RENDER, clip_id=c.id, payload={"template": body.template, "chain": False})
    s.commit()
    return _task_out(task)


@app.post("/clips/{clip_id}/regen-meta", status_code=202, response_model=TaskOut, dependencies=[Depends(require_admin)])
def regen_meta(clip_id: int, s: SessionDep) -> TaskOut:
    c = _get(s, Clip, clip_id)
    task = enqueue(s, TaskKind.METADATA, video_id=c.video_id, payload={"clip_ids": [c.id]})
    s.commit()
    return _task_out(task)


@app.get("/tasks", response_model=list[TaskOut], dependencies=[Depends(require_admin)])
def list_tasks(s: SessionDep, state: str | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[TaskOut]:
    q = select(Task).order_by(Task.id).limit(limit)
    if state:
        q = q.where(Task.state == state)
    return [_task_out(t) for t in s.scalars(q)]


@app.post("/tasks/{task_id}/retry", response_model=TaskOut, dependencies=[Depends(require_admin)])
def retry_task(task_id: int, s: SessionDep) -> TaskOut:
    t = _get(s, Task, task_id)
    if t.state != TaskState.FAILED:
        raise HTTPException(409, f"seule une tâche en échec peut être relancée (état : {t.state})")
    t.state, t.attempts, t.not_before, t.error = TaskState.PENDING, 0, None, None
    # l'échec avait fait échouer la vidéo ou rejeter le clip : on les remet en route
    if t.clip_id is not None:
        c = s.get(Clip, t.clip_id)
        if c.state == ClipState.AUTO_REJECTED and set(c.qa_report or {}) == {"error"}:
            c.state, c.qa_report = ClipState.ANALYZING, None
        update_video_state(s, c.video_id)
    elif t.video_id is not None:
        v = s.get(Video, t.video_id)
        v.state, v.error = VideoState.PROCESSING, None
    s.commit()
    return _task_out(t)
