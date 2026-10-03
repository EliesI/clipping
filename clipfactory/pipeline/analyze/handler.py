"""Étape analyze : coupes, détections, suivi, cadrage et textes incrustés, sur la plage du clip uniquement."""
import io
from functools import lru_cache
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.config import FramingParams, load_framing
from clipfactory.db.models import Clip, Task, Video
from clipfactory.errors import PermanentError
from clipfactory.media import iter_frames, read_frames
from clipfactory.montage.apply import plan_range
from clipfactory.montage.store import get_montage
from clipfactory.pipeline.analyze.cuts import detect_shots
from clipfactory.pipeline.analyze.plan import PLAN_VERSION, analysis_size, build_plan
from clipfactory.pipeline.analyze.speakers import speaker_refs
from clipfactory.pipeline.analyze.textzones import OcrFn
from clipfactory.pipeline.analyze.webcam import detect_cam_box
from clipfactory.settings import get_settings
from clipfactory.storage import plan_key, put_json, source_key, speakers_key
from clipfactory.workspace import workspace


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


def video_cam_box(video: Video, source: Path, start: float, end: float, models_dir: Path) -> list[int] | None:
    """Webcam de la vidéo pour la mise en page camsplit. `video.cam_box` : None = pas encore cherchée,
    [x, y, w, h] = webcam (détectée ou corrigée à la main), [] = pas de webcam (détection sans résultat ou forcé
    à la main). Cherchée une seule fois, sur la plage du premier clip analysé, si le modèle du profil est
    camsplit : le résultat, même négatif, vaut pour tous les clips de la vidéo. Renvoie la webcam ou None (le
    rendu reprend alors la mise en page automatique et le contrôle qualité le signale)."""
    if video.cam_box is None and video.profile.template.config.get("layout") == "camsplit":
        found = detect_cam_box(source, start, end, video.width, video.height, models_dir)
        video.cam_box = found or []
    return video.cam_box or None


def analyze(s: Session, task: Task) -> None:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if None in (video.width, video.height, video.fps, video.fps_str):
        raise PermanentError("métadonnées vidéo manquantes")
    settings = get_settings()
    p = load_framing(settings.config_dir)
    aw, ah = analysis_size(video.width, video.height, max(p.analysis_w, p.analysis_h))
    montage, _ = get_montage(s, clip.id)
    start, end = plan_range(clip.start_s, clip.end_s, montage)
    with workspace(task) as ws:
        src = ws.fetch(source_key(video.id))
        frames = read_frames(src, start, end, aw, ah, video.fps_str)
        if len(frames) == 0:
            raise PermanentError("aucune image dans la plage du clip")
        detector = _detector(settings.data_dir / "models")
        dets = detector.detect(frames)
        speakers = video_speakers(video.id, src, detector, aw, ah, p)
        cam_box = video_cam_box(video, src, start, end, settings.data_dir / "models")
        plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=video.width, src_h=video.height,
                          fps=video.fps, fps_str=video.fps_str, start=start, end=end, speakers=speakers,
                          cam_box=cam_box)
    key = plan_key(video.id, clip.id)
    put_json(key, plan.model_dump_json())
    clip.plan_path, clip.plan_version = key, PLAN_VERSION
