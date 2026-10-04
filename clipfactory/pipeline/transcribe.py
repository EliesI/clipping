"""Étape transcribe : Scribe (ElevenLabs) ou Whisper sur GPU en secours ; langue détectée, horodatage par mot."""
import json
import logging
import subprocess
from functools import lru_cache

import httpx
from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video
from clipfactory.media import read_audio
from clipfactory.pipeline import scribe
from clipfactory.pipeline.words import merge_fragments
from clipfactory.settings import get_settings
from clipfactory.storage import put_json, source_key, transcript_key
from clipfactory.workspace import workspace

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def whisper_model(name: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device="cuda", compute_type="float16")


def scribe_key() -> str:
    return get_settings().elevenlabs_key


def whisper_transcript(audio) -> dict:
    segments, info = whisper_model(get_settings().whisper_model).transcribe(
        audio, language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
    return {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw),
            "engine": "whisper"}


def transcribe(s: Session, task: Task) -> None:
    """Scribe (ElevenLabs) si une clé est réglée, sinon — ou en cas de panne — Whisper sur le GPU."""
    video = s.get(Video, task.video_id)
    data = None
    with workspace(task) as ws:
        src = ws.fetch(source_key(video.id))
        if key := scribe_key():
            try:
                mp3 = ws.path("audio.mp3")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                                "-b:a", "64k", str(mp3)], check=True)
                data = scribe.to_transcript(scribe.call(mp3, key), duration=video.duration_s or 0.0)
            except (httpx.HTTPError, subprocess.CalledProcessError, KeyError, ValueError) as e:
                log.warning("Scribe indisponible pour la vidéo %s (%s) : Whisper", video.id, type(e).__name__)
        if data is None:
            # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
            data = whisper_transcript(read_audio(src))
    put_json(transcript_key(video.id), json.dumps(data, ensure_ascii=False))
    video.language = data["language"]
