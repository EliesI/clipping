"""Routes de l'éditeur de montage (spec éditeur §7)."""
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated

import cv2
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore, timeline_media
from clipfactory.api.deps import owned_clip, owned_video
from clipfactory.api.files import signed_redirect
from clipfactory.db.models import OPEN_TASK_STATES, AppUser, Clip, Render, Task, TaskKind, Template
from clipfactory.media import has_audio, probe
from clipfactory.montage.apply import plan_fits, stack_spans
from clipfactory.montage.model import MAX_EXTEND_S, Montage, check_montage
from clipfactory.montage.store import VersionConflict, get_montage, save_montage, clear_montage
from clipfactory.pipeline.render.fonts import FONTS_DIR, ass_em_scale, font_file, safe_font_name
from clipfactory.pipeline.render.hook import font_query
from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare
from clipfactory.pipeline.render.subtitles import phrases
from clipfactory.queue import enqueue
from clipfactory.storage import asset_key, assets_prefix, read_plan, read_transcript, source_key

SAFE = re.compile(r"[^A-Za-z0-9._-]+")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
MAX_VISUAL, MAX_AUDIO = 200 * 1024 * 1024, 50 * 1024 * 1024
# Polices proposées dans l'éditeur : (nom affiché, nom ASS, gras)
EDITOR_FONTS = [("Montserrat Black", "Montserrat Black", False), ("Montserrat ExtraBold", "Montserrat ExtraBold", False),
                ("Montserrat Thin", "Montserrat Thin", False), ("Nimbus Sans (Helvetica)", "Nimbus Sans", True),
                ("URW Gothic", "URW Gothic", True), ("P052 (Palatino)", "P052", True),
                ("Nimbus Mono", "Nimbus Mono PS", True), ("Z003 (manuscrite)", "Z003", False),
                ("DejaVu Sans", "DejaVu Sans", True)]


MAX_RENDERS = 10      # nouveaux rendus demandés depuis l'éditeur, par clip (le rendu automatique initial ne compte pas)


def renders_left(s, clip: Clip) -> int | None:
    """Rendus encore possibles depuis l'éditeur ; None : compte sans limite."""
    owner = s.get(AppUser, clip.video.owner_id) if clip.video.owner_id is not None else None
    if owner is None or owner.unlimited:
        return None
    return max(0, MAX_RENDERS - (clip.render_count or 0))


def make_router(get_session) -> APIRouter:
    router = APIRouter()
    SessionDep = Annotated[Session, Depends(get_session)]

    def source_available(clip: Clip) -> bool:
        return clip.video.source_expired_at is None and blobstore.exists(source_key(clip.video_id))

    def asset_names(clip: Clip) -> list[str]:
        return sorted(k.rsplit("/", 1)[1] for k in blobstore.list_keys(assets_prefix(clip.video_id, clip.id)))

    def font_specs(templates: dict[str, dict]) -> set[str]:
        specs = {f"{ass}:b" if bold else ass for _, ass, bold in EDITOR_FONTS}
        for cfg in templates.values():
            specs.add(f"{cfg.get('font', 'Montserrat Black')}:b" if cfg.get("bold") else cfg.get("font", "Montserrat Black"))
            specs.add((cfg.get("title_bar") or {}).get("font", "Montserrat ExtraBold"))
            specs.update((cfg.get("hook") or {}).get("glitch_fonts", []))
        return specs

    def live_clip(request: Request, s: Session, clip_id: int) -> Clip:
        clip = owned_clip(request, s, clip_id)
        if clip.files_expired_at is not None:
            raise HTTPException(410, "Clip expiré")
        return clip

    @router.get("/clips/{clip_id}/editor")
    def editor_data(clip_id: int, request: Request, s: SessionDep) -> dict:
        clip = live_clip(request, s, clip_id)
        v = clip.video
        # modèles proposés : ceux encore dans config/templates (un modèle retiré mais gardé en base pour d'anciens
        # rendus n'est plus proposé), plus celui du montage s'il en utilise encore un
        from clipfactory.config import load_templates
        from clipfactory.settings import get_settings
        offered = set(load_templates(get_settings().config_dir))
        montage, version = get_montage(s, clip.id)
        if montage is not None:
            offered.add(montage.style.template)
        templates = {t.name: t.config for t in s.scalars(select(Template)) if t.name in offered}
        plan = read_plan(clip)
        all_words = [] if v.source_expired_at else read_transcript(v.id)["words"]
        lo, hi = clip.start_s - MAX_EXTEND_S - 1, clip.end_s + MAX_EXTEND_S + 1
        idx = [i for i, w in enumerate(all_words) if lo <= w["s"] <= hi]
        return {
            "clip": {"id": clip.id, "start": clip.start_s, "end": clip.end_s, "title": clip.moment.title_idea,
                     "hook_keyword": clip.hook_keyword, "template": v.profile.template.name, "state": clip.state,
                     "renders_left": renders_left(s, clip)},
            "video": {"id": v.id, "width": v.width, "height": v.height, "fps": v.fps, "duration": v.duration_s,
                      "title": v.title, "cam_box": v.cam_box},
            "plan": plan.model_dump() if plan else None,
            "stack_spans": stack_spans(plan) if plan else [],
            # repères de rythme : signaux datés du moment (pics de chat, son, « clip » crié…), temps source
            "beats": [{"t": x["t"], "kind": x.get("kind", ""), "strength": x.get("strength", 0), "detail": x.get("detail", "")}
                      for x in (clip.moment.sources or []) if "t" in x],
            "words": [all_words[i] for i in idx], "word_offset": idx[0] if idx else 0,
            "templates": templates,
            "fonts": [{"label": label, "ass": ass, "bold": bold,
                       "scale": ass_em_scale(font_file(f"{ass}:bold" if bold else ass))} for label, ass, bold in EDITOR_FONTS],
            "font_files": sorted({f"/fonts?name={font_query(spec)}" for spec in font_specs(templates)}),
            "montage": montage.model_dump(mode="json") if montage else None, "version": version,
            "assets": asset_names(clip),
            "source_available": source_available(clip),
        }

    @router.get("/videos/{video_id}/source")
    def video_source(video_id: int, request: Request, s: SessionDep) -> RedirectResponse:
        video = owned_video(request, s, video_id)
        if video.source_expired_at is not None:
            raise HTTPException(404, "Source expirée : retouche impossible")
        return signed_redirect(source_key(video_id), "vidéo source supprimée", content_type="video/mp4")

    class SaveIn(BaseModel):
        version: int
        montage: Montage | None

    def check(s: Session, clip: Clip, m: Montage) -> None:
        plan = read_plan(clip)
        errors = check_montage(
            # durée inconnue (fichier source supprimé) : la règle « sort de la source » ne s'applique pas
            m, clip_start=clip.start_s, clip_end=clip.end_s, source_duration=clip.video.duration_s or float("inf"),
            stack_spans=stack_spans(plan) if plan else [],
            templates={t.name: t.config for t in s.scalars(select(Template))},
            assets=set(asset_names(clip)),
            source_size=(clip.video.width, clip.video.height) if clip.video.width and clip.video.height else None)
        if errors:
            raise HTTPException(422, errors)

    @router.put("/clips/{clip_id}/montage")
    def save(clip_id: int, request: Request, body: SaveIn, s: SessionDep) -> dict:
        clip = live_clip(request, s, clip_id)
        if body.montage is not None:
            check(s, clip, body.montage)
        try:
            version = (save_montage(s, clip.id, body.montage, body.version) if body.montage is not None
                       else clear_montage(s, clip.id, body.version))
        except VersionConflict as e:
            raise HTTPException(409, str(e)) from e
        s.commit()
        return {"version": version}

    @router.post("/clips/{clip_id}/montage/preview.ass", response_class=PlainTextResponse)
    def preview(clip_id: int, montage: Montage, request: Request, s: SessionDep) -> PlainTextResponse:
        clip = live_clip(request, s, clip_id)
        try:
            inp = prepare(s, clip, None, montage)
        except NeedsAnalysis as e:
            raise HTTPException(409, "l'aperçu sera disponible après l'analyse des nouvelles bornes") from e
        # hauteur du bandeau titre (0 : aucun) : l'aperçu cadre alors l'image sous le bandeau, comme compose()
        return PlainTextResponse(inp.ass, headers={"X-Title-Band": str(inp.band)})

    @router.post("/clips/{clip_id}/montage/preview")
    def preview_json(clip_id: int, montage: Montage, request: Request, s: SessionDep) -> dict:
        """Comme preview.ass, plus le découpage des sous-titres en phrases (onglet Texte de l'éditeur)."""
        clip = live_clip(request, s, clip_id)
        try:
            inp = prepare(s, clip, None, montage)
        except NeedsAnalysis as e:
            raise HTTPException(409, "l'aperçu sera disponible après l'analyse des nouvelles bornes") from e
        return {"ass": inp.ass, "band": inp.band, "boxes": inp.boxes or {},
                "phrases": phrases(inp.words, inp.plan.start, inp.tpl, inp.keyword, inp.first_cut)}

    @router.put("/clips/{clip_id}/assets/{name}")
    async def upload(clip_id: int, name: str, request: Request, s: SessionDep) -> dict:
        clip = live_clip(request, s, clip_id)
        safe = SAFE.sub("_", name).strip("._")[:120]
        ext = Path(safe).suffix.lower()
        if ext not in IMAGE_EXT | VIDEO_EXT | AUDIO_EXT:
            raise HTTPException(415, "type de fichier non pris en charge")
        data = await request.body()
        if len(data) > (MAX_AUDIO if ext in AUDIO_EXT else MAX_VISUAL):
            raise HTTPException(413, "fichier trop gros (200 Mo max pour le B-roll, 50 Mo pour la musique)")
        with tempfile.NamedTemporaryFile(suffix=ext) as tmp:
            tmp.write(data)
            tmp.flush()
            kind, duration = _identify(Path(tmp.name), ext)
            blobstore.put_file(asset_key(clip.video_id, clip.id, safe), Path(tmp.name))
        return {"name": safe, "kind": kind, "duration": duration}

    @router.get("/clips/{clip_id}/assets/{name}")
    def get_asset(clip_id: int, request: Request, name: str, s: SessionDep) -> RedirectResponse:
        clip = owned_clip(request, s, clip_id)
        return signed_redirect(asset_key(clip.video_id, clip.id, SAFE.sub("_", name)), "fichier importé introuvable")

    @router.get("/clips/{clip_id}/editor/strip.jpg")
    def strip(clip_id: int, start: float, end: float, request: Request, s: SessionDep) -> Response:
        """Bande de vignettes de la timeline (une par seconde de [start, end]) ; leur nombre dans X-Frames."""
        clip = live_clip(request, s, clip_id)
        if not source_available(clip):
            raise HTTPException(409, "vidéo source supprimée")
        try:
            data, n = timeline_media.strip(clip.video_id, start, end)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except subprocess.SubprocessError as e:
            raise HTTPException(502, "vignettes indisponibles") from e
        return Response(data, media_type="image/jpeg",
                        headers={"X-Frames": str(n), "Cache-Control": "private, max-age=86400"})

    @router.get("/clips/{clip_id}/editor/waveform")
    def wave(clip_id: int, start: float, end: float, request: Request, s: SessionDep) -> dict:
        """Forme d'onde du son de [start, end] pour la timeline."""
        clip = live_clip(request, s, clip_id)
        if not source_available(clip):
            raise HTTPException(409, "vidéo source supprimée")
        try:
            return timeline_media.waveform(clip.video_id, start, end)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except subprocess.SubprocessError as e:
            raise HTTPException(502, "forme d'onde indisponible") from e

    @router.get("/fonts")
    def font(name: str) -> FileResponse:
        # nom refusé s'il pourrait être lu comme une option de fontconfig ; chemin résolu puis confiné aux polices
        if not safe_font_name(name):
            raise HTTPException(404, "police introuvable")
        path = Path(font_file(name)).resolve()
        if not path.is_relative_to(FONTS_DIR.resolve()) or not path.is_file():
            raise HTTPException(404, "police introuvable")
        return FileResponse(path)

    @router.post("/clips/{clip_id}/montage/render", status_code=202)
    def render_montage(clip_id: int, request: Request, s: SessionDep) -> dict:
        clip = live_clip(request, s, clip_id)
        if not source_available(clip):
            raise HTTPException(409, "vidéo source supprimée : rendu impossible")
        busy = s.scalar(select(Task.id).where(Task.clip_id == clip.id, Task.kind.in_(("analyze", "render", "qa")),
                                              Task.state.in_(OPEN_TASK_STATES)).limit(1))
        if busy is not None:     # deux rendus du même clip finiraient dans un ordre aléatoire
            raise HTTPException(409, "un rendu de ce clip est déjà en cours")
        if renders_left(s, clip) == 0:
            raise HTTPException(409, {"code": "render_limit", "message": f"{MAX_RENDERS} rendus au plus par clip"})
        clip.render_count += 1
        montage, _ = get_montage(s, clip.id)
        # sans montage (retour à la version originale) : rendu automatique aux bornes du clip
        lo, hi = (montage.trim.start, montage.trim.end) if montage else (clip.start_s, clip.end_s)
        plan = read_plan(clip)
        if plan is None or not plan_fits(plan, montage, lo, hi):
            task = enqueue(s, TaskKind.ANALYZE, clip_id=clip.id, payload={"render": {"chain": True}})
        else:
            task = enqueue(s, TaskKind.RENDER, clip_id=clip.id, payload={"chain": True})
        _record_edit(request, s, clip, montage)
        s.commit()
        return {"id": task.id, "kind": task.kind, "state": task.state}

    @router.post("/clips/{clip_id}/montage/analyze", status_code=202)
    def analyze_montage(clip_id: int, request: Request, s: SessionDep) -> dict:
        """Analyse seule (nouvelles bornes, personne à suivre) : l'aperçu se met à jour sans attendre un rendu."""
        clip = live_clip(request, s, clip_id)
        if not source_available(clip):
            raise HTTPException(409, "vidéo source supprimée : analyse impossible")
        busy = s.scalar(select(Task.id).where(Task.clip_id == clip.id, Task.kind.in_(("analyze", "render", "qa")),
                                              Task.state.in_(OPEN_TASK_STATES)).limit(1))
        if busy is not None:
            raise HTTPException(409, "une analyse ou un rendu de ce clip est déjà en cours")
        task = enqueue(s, TaskKind.ANALYZE, clip_id=clip.id, payload={"then_render": False})
        s.commit()
        return {"id": task.id, "kind": task.kind, "state": task.state}

    @router.get("/clips/{clip_id}/montage/status")
    def status(clip_id: int, request: Request, since: int, s: SessionDep) -> dict:
        clip = owned_clip(request, s, clip_id)
        tasks = s.scalars(select(Task).where(Task.clip_id == clip.id, Task.id >= since).order_by(Task.id)).all()
        montage, _ = get_montage(s, clip.id)
        name = montage.style.template if montage else clip.video.profile.template.name
        row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                       .where(Render.clip_id == clip.id, Template.name == name))
        # le rendu est disponible dès que sa tâche est terminée ; pour un clip monté, le contrôle qualité
        # n'est qu'informatif : son échec devient un avertissement, il ne masque pas le rendu
        rendered = any(t.kind == "render" and t.state == "done" for t in tasks)
        qa = next((t for t in reversed(tasks) if t.kind == "qa"), None)
        checked = qa is not None and qa.state == "done"
        report = clip.qa_report or {}
        warnings = report.get("warnings", []) if checked else []
        if qa is not None and qa.state == "failed":
            warnings = [f"contrôle qualité impossible : {qa.error or 'erreur inconnue'}"]
        return {"tasks": [{"id": t.id, "kind": t.kind, "state": t.state, "error": t.error} for t in tasks],
                "render_url": f"/clips/{clip.id}/render?template={name}" if rendered and row else None,
                "warnings": warnings, "qa_score": clip.qa_score if checked else None}

    return router


def _identify(path: Path, ext: str) -> tuple[str, float | None]:
    """Vérifie que le fichier est bien ce que son extension annonce ; renvoie (genre, durée)."""
    if ext in IMAGE_EXT:
        if cv2.imread(str(path)) is None:
            raise HTTPException(415, "image illisible")
        return "image", None
    try:
        if ext in VIDEO_EXT:
            # probe() lève CalledProcessError si le fichier est illisible ou sans piste vidéo
            return "video", probe(path).duration
        # un fichier audio n'a pas de piste vidéo : probe() ne convient pas, on lit seulement la durée
        if not has_audio(path):
            raise ValueError("aucune piste audio")
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, check=True).stdout
        return "audio", float(out.strip())
    except Exception as e:
        raise HTTPException(415, "fichier audio ou vidéo illisible, ou sans la piste attendue") from e


def _record_edit(request: Request, s: Session, clip: Clip, montage: Montage | None) -> None:
    """Pilotage : retouche rendue par le propriétaire (écart des bornes avec celles proposées, sous-titres ou cadrage
    changés) ; jamais bloquant."""
    from sqlalchemy import func

    from clipfactory import feedback
    from clipfactory.api.deps import is_admin
    from clipfactory.db.models import FeedbackEvent
    owner = clip.video.owner_id
    if owner is None or montage is None or is_admin(request):     # sans montage : retour à l'original
        return
    try:
        with s.begin_nested():
            n = s.scalar(select(func.count()).select_from(FeedbackEvent).where(
                FeedbackEvent.kind == "clip_edited", FeedbackEvent.clip_id == clip.id)) or 0
    except Exception:  # noqa: BLE001
        n = 0
    feedback.record(s, "clip_edited", user_id=owner, video_id=clip.video_id, clip_id=clip.id,
                    data={"start_delta_s": round(montage.trim.start - clip.start_s, 2),
                          "end_delta_s": round(montage.trim.end - clip.end_s, 2),
                          "subtitles_changed": bool(montage.words), "layout_changed": bool(montage.framing),
                          "render_n": n + 1})
