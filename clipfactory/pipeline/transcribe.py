"""Étape transcribe : Whisper sur GPU, langue détectée, horodatage par mot."""
import json
from functools import lru_cache

from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video
from clipfactory.media import read_audio
from clipfactory.pipeline.words import merge_fragments
from clipfactory.settings import get_settings
from clipfactory.storage import put_json, source_key, transcript_key
from clipfactory.workspace import workspace


@lru_cache(maxsize=1)
def whisper_model(name: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device="cuda", compute_type="float16")


def transcribe(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    with workspace(task) as ws:
        # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
        audio = read_audio(ws.fetch(source_key(video.id)))
    segments, info = whisper_model(get_settings().whisper_model).transcribe(
        audio, language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
    data = {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw)}
    put_json(transcript_key(video.id), json.dumps(data, ensure_ascii=False))
    video.language = info.language
