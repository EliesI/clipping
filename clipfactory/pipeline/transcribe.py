"""Étape transcribe : Whisper sur GPU, langue détectée, horodatage par mot."""
import json
from functools import lru_cache

from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video
from clipfactory.media import read_audio
from clipfactory.pipeline.words import merge_fragments
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_write_text, video_dir


@lru_cache(maxsize=1)
def whisper_model(name: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device="cuda", compute_type="float16")


def transcribe(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
    audio = read_audio(video_dir(video.id) / "source.mp4")
    segments, info = whisper_model(get_settings().whisper_model).transcribe(
        audio, language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
    data = {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw)}
    atomic_write_text(video_dir(video.id) / "transcript.json", json.dumps(data, ensure_ascii=False))
    video.language = info.language
