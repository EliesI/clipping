"""Étape analyze : coupes, détections, suivi, cadrage et textes incrustés, sur la plage du clip uniquement."""
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from clipfactory.config import load_framing
from clipfactory.db.models import Clip, Task
from clipfactory.errors import PermanentError
from clipfactory.media import read_frames
from clipfactory.pipeline.analyze.cuts import detect_shots
from clipfactory.pipeline.analyze.plan import PLAN_VERSION, analysis_size, build_plan
from clipfactory.pipeline.analyze.textzones import OcrFn
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_write_text, clip_dir, video_dir


@lru_cache(maxsize=1)
def _detector(models_dir: Path):
    from clipfactory.pipeline.analyze.detect import Detector
    return Detector(models_dir)


@lru_cache(maxsize=1)
def _ocr() -> OcrFn:
    from rapidocr_onnxruntime import RapidOCR
    engine = RapidOCR()
    return lambda img: engine(img, use_cls=False)[0] or []


def analyze(s: Session, task: Task) -> None:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if None in (video.width, video.height, video.fps, video.fps_str):
        raise PermanentError("métadonnées vidéo manquantes")
    settings = get_settings()
    p = load_framing(settings.config_dir)
    aw, ah = analysis_size(video.width, video.height, max(p.analysis_w, p.analysis_h))
    frames = read_frames(video_dir(video.id) / "source.mp4", clip.start_s, clip.end_s, aw, ah, video.fps_str)
    if len(frames) == 0:
        raise PermanentError("aucune image dans la plage du clip")
    dets = _detector(settings.data_dir / "models").detect(frames)
    plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=video.width, src_h=video.height,
                      fps=video.fps, fps_str=video.fps_str, start=clip.start_s, end=clip.end_s)
    path = clip_dir(video.id, clip.id) / "plan.json"
    atomic_write_text(path, plan.model_dump_json())
    clip.plan_path, clip.plan_version = str(path), PLAN_VERSION
