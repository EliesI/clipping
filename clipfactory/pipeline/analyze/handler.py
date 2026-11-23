"""Étape analyze : coupes, détections, suivi, cadrage et textes incrustés, sur la plage du clip uniquement (trois
temps : voir steps.py)."""
import io
from functools import lru_cache
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.config import FramingParams, load_framing
from clipfactory.db.models import Clip, Task, Video
from clipfactory.errors import PermanentError
from clipfactory.media import iter_frames, read_frames
from clipfactory.montage.apply import follow_targets, plan_range
from clipfactory.montage.store import get_montage
from clipfactory.pipeline.analyze.cuts import detect_shots
from clipfactory.pipeline.analyze.plan import PLAN_VERSION, analysis_size, build_plan
from clipfactory.pipeline.analyze.speakers import speaker_refs
from clipfactory.pipeline.analyze.textzones import OcrFn
from clipfactory.pipeline.analyze.webcam import detect_cam_box
from clipfactory.pipeline.steps import run_local
from clipfactory.settings import get_settings
from clipfactory.storage import plan_key, put_json, source_key, speakers_key
from clipfactory.workspace import Workspace


@lru_cache(maxsize=1)
def _detector(models_dir: Path):
    from clipfactory.pipeline.analyze.detect import Detector
    return Detector(models_dir)


@lru_cache(maxsize=1)
def _ocr() -> OcrFn:
    from rapidocr_onnxruntime import RapidOCR
    engine = RapidOCR()
    return lambda img: engine(img, use_cls=False)[0] or []


def video_speakers(video_id: int, source: Path, detector, aw: int, ah: int, p: FramingParams) -> np.ndarray:
    """Empreintes des orateurs de la vidéo, calculées une fois (vidéo entière échantillonnée) puis réutilisées
    par tous ses clips."""
    try:
        return np.load(io.BytesIO(blobstore.get_bytes(speakers_key(video_id))))
    except blobstore.StorageNotFound:
        pass
    rate = f"1/{p.speaker_step_s:g}" if p.speaker_step_s >= 1 else f"{1 / p.speaker_step_s:g}"
    feats = [detector.face_feats(f) for f in iter_frames(source, None, None, aw, ah, rate)]
    refs = speaker_refs(feats, p.speaker_min_share, p.speaker_sim)
    buf = io.BytesIO()
    np.save(buf, refs)
    blobstore.put_bytes(speakers_key(video_id), buf.getvalue(), "application/octet-stream")
    return refs


MAX_CAM_CANDIDATES = 8


def find_cam_box(cam_box: list[int] | None, layout: str | None, source: Path, start: float, end: float,
                 src_w: int, src_h: int, models_dir: Path,
                 candidates: list[list[int]] | None = None) -> list[int] | None:
    """Valeur de `video.cam_box` après l'analyse de ce clip : None = pas encore cherchée, [x, y, w, h] = webcam
    (détectée ou corrigée à la main), [] = pas de webcam (détection sans résultat ou forcé à la main). Cherchée une
    seule fois, sur la plage du premier clip analysé, si le modèle du profil est camsplit : le résultat, même
    négatif, vaut pour tous les clips de la vidéo. Détection sans résultat : webcams déjà connues (`candidates`)
    validées sur les images de cette vidéo."""
    if cam_box is None and layout == "camsplit":
        return detect_cam_box(source, start, end, src_w, src_h, models_dir, candidates or ()) or []
    return cam_box


def cam_candidates(s: Session, video: Video) -> list[list[int]]:
    """Webcams déjà connues pour une vidéo camsplit pas encore cherchée : celles des autres passages de la même vidéo, puis
    des autres vidéos de la même chaîne et du même compte, les plus récentes d'abord (sans doublon)."""
    if video.cam_box is not None or video.profile.template.config.get("layout") != "camsplit":
        return []
    same_owner = Video.owner_id.is_(None) if video.owner_id is None else Video.owner_id == video.owner_id
    queries = []
    if video.parent_id is not None:
        queries.append(select(Video.cam_box).where(Video.parent_id == video.parent_id))
    if video.channel:
        queries.append(select(Video.cam_box).where(Video.channel == video.channel, same_owner))
    out: list[list[int]] = []
    for q in queries:
        for box in s.scalars(q.where(Video.id != video.id, Video.cam_box.is_not(None))
                             .order_by(Video.id.desc()).limit(50)):
            if isinstance(box, list) and len(box) == 4 and box not in out:
                out.append(box)
    return out[:MAX_CAM_CANDIDATES]


def video_cam_box(video: Video, source: Path, start: float, end: float, models_dir: Path) -> list[int] | None:
    """Webcam de la vidéo pour la mise en page camsplit, mémorisée dans `video.cam_box` ; None si aucune (le rendu
    reprend alors la mise en page automatique et le contrôle qualité le signale)."""
    video.cam_box = find_cam_box(video.cam_box, video.profile.template.config.get("layout"), source, start, end,
                                 video.width, video.height, models_dir)
    return video.cam_box or None


def build_inputs(s: Session, task: Task) -> dict:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if None in (video.width, video.height, video.fps, video.fps_str):
        raise PermanentError("métadonnées vidéo manquantes")       # connu ici : aucun GPU réservé pour rien
    montage, _ = get_montage(s, clip.id)
    start, end = plan_range(clip.start_s, clip.end_s, montage)
    return {"video_id": video.id, "clip_id": clip.id, "width": video.width, "height": video.height,
            "fps": video.fps, "fps_str": video.fps_str, "start": start, "end": end, "cam_box": video.cam_box,
            "layout": video.profile.template.config.get("layout"), "follows": follow_targets(montage),
            "cam_candidates": cam_candidates(s, video),
            "framing": load_framing(get_settings().config_dir).model_dump()}


def compute(inputs: dict, ws: Workspace) -> dict:
    video_id, clip_id = inputs["video_id"], inputs["clip_id"]
    width, height, start, end = inputs["width"], inputs["height"], inputs["start"], inputs["end"]
    p = FramingParams(**inputs["framing"])
    aw, ah = analysis_size(width, height, max(p.analysis_w, p.analysis_h))
    models_dir = get_settings().models_path
    src = ws.fetch(source_key(video_id))
    frames = read_frames(src, start, end, aw, ah, inputs["fps_str"])
    if len(frames) == 0:
        raise PermanentError("aucune image dans la plage du clip")
    detector = _detector(models_dir)
    dets = detector.detect(frames)
    speakers = video_speakers(video_id, src, detector, aw, ah, p)
    cam_box = find_cam_box(inputs["cam_box"], inputs["layout"], src, start, end, width, height, models_dir,
                           inputs.get("cam_candidates"))
    plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=width, src_h=height,
                      fps=inputs["fps"], fps_str=inputs["fps_str"], start=start, end=end, speakers=speakers,
                      cam_box=cam_box or None, follows=inputs.get("follows") or [])
    key = plan_key(video_id, clip_id)
    put_json(key, plan.model_dump_json())
    return {"plan_path": key, "plan_version": PLAN_VERSION, "cam_box": cam_box}


def apply_result(s: Session, task: Task, result: dict) -> None:
    clip = s.get(Clip, task.clip_id)
    clip.plan_path, clip.plan_version = result["plan_path"], result["plan_version"]
    if clip.video.cam_box is None:          # une correction à la main pendant le calcul l'emporte
        clip.video.cam_box = result["cam_box"]


def analyze(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
