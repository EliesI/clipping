"""Routes de l'éditeur de montage (spec éditeur §7)."""
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated

import cv2
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.api.deps import owned_clip, owned_video
from clipfactory.db.models import Clip, Render, Task, TaskKind, Template
from clipfactory.media import has_audio, probe
from clipfactory.montage.apply import covers, stack_spans
from clipfactory.montage.model import MAX_EXTEND_S, Montage, check_montage
from clipfactory.montage.store import VersionConflict, get_montage, save_montage, clear_montage
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.fonts import ass_em_scale, font_file
from clipfactory.pipeline.render.hook import font_query
from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare
from clipfactory.pipeline.words import load_transcript
from clipfactory.queue import enqueue
from clipfactory.storage import assets_dir, video_dir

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


def make_router(get_session) -> APIRouter:
    router = APIRouter()
    SessionDep = Annotated[Session, Depends(get_session)]

    def source(clip: Clip) -> Path:
        return video_dir(clip.video_id) / "source.mp4"

    def source_duration(clip: Clip) -> float | None:
        """Durée de la vidéo source : celle enregistrée, sinon lue dans le fichier (None s'il n'existe plus)."""
        if clip.video.duration_s:
            return clip.video.duration_s
        return probe(source(clip)).duration if source(clip).exists() else None

    def font_specs(templates: dict[str, dict]) -> set[str]:
        specs = {f"{ass}:b" if bold else ass for _, ass, bold in EDITOR_FONTS}
        for cfg in templates.values():
            specs.add(f"{cfg.get('font', 'Montserrat Black')}:b" if cfg.get("bold") else cfg.get("font", "Montserrat Black"))
            specs.add((cfg.get("title_bar") or {}).get("font", "Montserrat ExtraBold"))
            specs.update((cfg.get("hook") or {}).get("glitch_fonts", []))
        return specs

    @router.get("/clips/{clip_id}/editor")
    def editor_data(clip_id: int, request: Request, s: SessionDep) -> dict:
        clip = owned_clip(request, s, clip_id)
        v = clip.video
        templates = {t.name: t.config for t in s.scalars(select(Template))}
        montage, version = get_montage(s, clip.id)
        plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        all_words = load_transcript(video_dir(v.id) / "transcript.json")["words"]
        lo, hi = clip.start_s - MAX_EXTEND_S - 1, clip.end_s + MAX_EXTEND_S + 1
        idx = [i for i, w in enumerate(all_words) if lo <= w["s"] <= hi]
        folder = assets_dir(v.id, clip.id)
        return {
            "clip": {"id": clip.id, "start": clip.start_s, "end": clip.end_s, "title": clip.moment.title_idea,
                     "hook_keyword": clip.hook_keyword, "template": v.profile.template.name, "state": clip.state},
            "video": {"id": v.id, "width": v.width, "height": v.height, "fps": v.fps, "duration": source_duration(clip),
                      "title": v.title},
            "plan": plan.model_dump() if plan else None,
            "stack_spans": stack_spans(plan) if plan else [],
            "words": [all_words[i] for i in idx], "word_offset": idx[0] if idx else 0,
            "templates": templates,
            "fonts": [{"label": label, "ass": ass, "bold": bold,
                       "scale": ass_em_scale(font_file(f"{ass}:bold" if bold else ass))} for label, ass, bold in EDITOR_FONTS],
            "font_files": sorted({f"/fonts?name={font_query(spec)}" for spec in font_specs(templates)}),
            "montage": montage.model_dump(mode="json") if montage else None, "version": version,
            "assets": sorted(p.name for p in folder.glob("*")) if folder.exists() else [],
            "source_available": source(clip).exists(),
        }

    @router.get("/videos/{video_id}/source")
    def video_source(video_id: int, request: Request, s: SessionDep) -> FileResponse:
        owned_video(request, s, video_id)
        path = video_dir(video_id) / "source.mp4"
        if not path.exists():
            raise HTTPException(404, "vidéo source supprimée")
        return FileResponse(path, media_type="video/mp4")

    class SaveIn(BaseModel):
        version: int
        montage: Montage | None

    def check(s: Session, clip: Clip, m: Montage) -> None:
        plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        folder = assets_dir(clip.video_id, clip.id)
        errors = check_montage(
            # durée inconnue (fichier source supprimé) : la règle « sort de la source » ne s'applique pas
            m, clip_start=clip.start_s, clip_end=clip.end_s, source_duration=source_duration(clip) or float("inf"),
            stack_spans=stack_spans(plan) if plan else [],
            templates={t.name: t.config for t in s.scalars(select(Template))},
            assets={p.name for p in folder.glob("*")} if folder.exists() else set())
        if errors:
            raise HTTPException(422, errors)

    @router.put("/clips/{clip_id}/montage")
    def save(clip_id: int, request: Request, body: SaveIn, s: SessionDep) -> dict:
        clip = owned_clip(request, s, clip_id)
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
        clip = owned_clip(request, s, clip_id)
        try:
            inp = prepare(s, clip, None, montage)
        except NeedsAnalysis as e:
            raise HTTPException(409, "l'aperçu sera disponible après l'analyse des nouvelles bornes") from e
        # hauteur du bandeau titre (0 : aucun) : l'aperçu cadre alors l'image sous le bandeau, comme compose()
        return PlainTextResponse(inp.ass, headers={"X-Title-Band": str(inp.band)})

    @router.put("/clips/{clip_id}/assets/{name}")
    async def upload(clip_id: int, name: str, request: Request, s: SessionDep) -> dict:
        clip = owned_clip(request, s, clip_id)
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
            folder = assets_dir(clip.video_id, clip.id)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / safe).write_bytes(data)
        return {"name": safe, "kind": kind, "duration": duration}

    @router.get("/clips/{clip_id}/assets/{name}")
    def get_asset(clip_id: int, request: Request, name: str, s: SessionDep) -> FileResponse:
        clip = owned_clip(request, s, clip_id)
        path = assets_dir(clip.video_id, clip.id) / SAFE.sub("_", name)
        if not path.is_file():
            raise HTTPException(404, "fichier importé introuvable")
        return FileResponse(path)

    @router.get("/fonts")
    def font(name: str) -> FileResponse:
        path = Path(font_file(name))
        if not str(path).startswith("/usr/share/fonts/") or not path.is_file():
            raise HTTPException(404, "police introuvable")
        return FileResponse(path)

    @router.post("/clips/{clip_id}/montage/render", status_code=202)
    def render_montage(clip_id: int, request: Request, s: SessionDep) -> dict:
        clip = owned_clip(request, s, clip_id)
        if not source(clip).exists():
            raise HTTPException(409, "vidéo source supprimée : rendu impossible")
        montage, _ = get_montage(s, clip.id)
        if montage is None:
            raise HTTPException(409, "aucun montage enregistré pour ce clip")
        plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        if plan is None or not covers(plan, montage.trim.start, montage.trim.end):
            task = enqueue(s, TaskKind.ANALYZE, clip_id=clip.id, payload={"render": {"chain": True}})
        else:
            task = enqueue(s, TaskKind.RENDER, clip_id=clip.id, payload={"chain": True})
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
