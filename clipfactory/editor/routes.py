"""PROTOTYPE — éditeur de montage dans le navigateur (timeline, aperçu en direct, retouches).

Jetable : sert à juger le rendu et l'ergonomie. Les retouches sont enregistrées dans
data/videos/<vidéo>/clips/<clip>/editor/ mais ne sont pas encore reprises par le moteur de rendu."""
import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import select

from clipfactory.config import TemplateConfig
from clipfactory.db.models import Clip, Template
from clipfactory.pipeline.render.fonts import ass_em_scale, font_file
from clipfactory.pipeline.words import load_transcript
from clipfactory.storage import atomic_write_text, clip_dir, video_dir

STATIC = Path(__file__).parent / "static"
PAD_S = 10.0          # mots chargés autour du clip, pour pouvoir élargir les bornes
MAX_ASSET = 200 * 1024 * 1024
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

# Polices proposées : (nom affiché, nom ASS, gras, requête fontconfig)
FONTS = [
    ("Montserrat Black", "Montserrat Black", False, "Montserrat Black"),
    ("Montserrat ExtraBold", "Montserrat ExtraBold", False, "Montserrat ExtraBold"),
    ("Montserrat Thin", "Montserrat Thin", False, "Montserrat Thin"),
    ("Nimbus Sans (Helvetica)", "Nimbus Sans", True, "Nimbus Sans:bold"),
    ("URW Gothic", "URW Gothic", True, "URW Gothic:bold"),
    ("P052 (Palatino)", "P052", True, "P052:bold"),
    ("Nimbus Mono", "Nimbus Mono PS", True, "Nimbus Mono PS:bold"),
    ("Z003 (manuscrite)", "Z003", False, "Z003"),
    ("DejaVu Sans", "DejaVu Sans", True, "DejaVu Sans:bold"),
]

router = APIRouter(prefix="/editor")


def _session():
    from clipfactory.db.session import session_factory
    return session_factory()()


def _clip(s, clip_id: int) -> Clip:
    clip = s.get(Clip, clip_id)
    if clip is None:
        raise HTTPException(404, "clip introuvable")
    return clip


def _editor_dir(clip: Clip) -> Path:
    return clip_dir(clip.video_id, clip.id) / "editor"


@router.get("/{clip_id}", response_class=HTMLResponse)
def page(clip_id: int) -> HTMLResponse:
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@router.get("/static/{name}")
def static(name: str) -> FileResponse:
    path = STATIC / SAFE_NAME.sub("", name)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)


@router.get("/api/clips/{clip_id}")
def clip_data(clip_id: int) -> dict:
    with _session() as s:
        clip = _clip(s, clip_id)
        video = clip.video
        templates = {t.name: TemplateConfig(**t.config).model_dump() for t in s.scalars(select(Template))}
        words = [w for w in load_transcript(video_dir(video.id) / "transcript.json")["words"]
                 if clip.start_s - PAD_S <= w["s"] <= clip.end_s + PAD_S]
        plan = json.loads(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        edits_path = _editor_dir(clip) / "edits.json"
        return {
            "clip": {"id": clip.id, "start": clip.start_s, "end": clip.end_s, "title": clip.moment.title_idea,
                     "hook_keyword": clip.hook_keyword, "template": video.profile.template.name},
            "video": {"id": video.id, "width": video.width, "height": video.height, "fps": video.fps,
                      "duration": video.duration_s, "title": video.title},
            "plan": plan, "words": words, "templates": templates,
            "fonts": [{"label": label, "ass": ass, "bold": bold, "query": q, "scale": ass_em_scale(font_file(q))}
                      for label, ass, bold, q in FONTS],
            "edits": json.loads(edits_path.read_text(encoding="utf-8")) if edits_path.exists() else None,
            "assets": sorted(p.name for p in (_editor_dir(clip) / "assets").glob("*")) if
            (_editor_dir(clip) / "assets").exists() else [],
        }


@router.get("/api/videos/{video_id}/source")
def source(video_id: int) -> FileResponse:
    path = video_dir(video_id) / "source.mp4"
    if not path.exists():
        raise HTTPException(404, "vidéo source supprimée")
    return FileResponse(path, media_type="video/mp4")


@router.get("/api/font")
def font(name: str) -> FileResponse:
    path = Path(font_file(name))
    if not str(path).startswith("/usr/share/fonts/") or not path.is_file():
        raise HTTPException(404, "police introuvable")
    return FileResponse(path)


@router.post("/api/clips/{clip_id}/edits")
async def save_edits(clip_id: int, request: Request) -> dict:
    body = await request.json()
    with _session() as s:
        clip = _clip(s, clip_id)
        path = _editor_dir(clip) / "edits.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, json.dumps(body, ensure_ascii=False, indent=1))
    return {"ok": True, "path": str(path)}


@router.put("/api/clips/{clip_id}/assets/{name}")
async def upload_asset(clip_id: int, name: str, request: Request) -> dict:
    safe = SAFE_NAME.sub("_", name).strip("._")[:120]
    if not safe:
        raise HTTPException(400, "nom de fichier invalide")
    data = await request.body()
    if len(data) > MAX_ASSET:
        raise HTTPException(413, "fichier trop gros (200 Mo max)")
    with _session() as s:
        clip = _clip(s, clip_id)
        folder = _editor_dir(clip) / "assets"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / safe).write_bytes(data)
    return {"name": safe}


@router.get("/api/clips/{clip_id}/assets/{name}")
def get_asset(clip_id: int, name: str) -> FileResponse:
    with _session() as s:
        path = _editor_dir(_clip(s, clip_id)) / "assets" / SAFE_NAME.sub("_", name)
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path)
