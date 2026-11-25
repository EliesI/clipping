"""Étape transcribe : Scribe (ElevenLabs) ou Whisper sur GPU en secours ; langue détectée, horodatage par mot
(trois temps : voir steps.py)."""
import json
import logging
import subprocess
from functools import lru_cache

import httpx
from sqlalchemy.orm import Session

from clipfactory import progress
from clipfactory.db.models import Task, Video
from clipfactory.media import read_audio
from clipfactory.pipeline import scribe
from clipfactory.pipeline.steps import run_local
from clipfactory.pipeline.words import merge_fragments
from clipfactory.settings import get_settings
from clipfactory.storage import put_json, source_key, transcript_key
from clipfactory.workspace import Workspace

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
        progress.report("transcribe", 100 * seg.end / max(info.duration, 1))
    progress.report("transcribe", 100)
    return {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw),
            "engine": "whisper"}


def build_inputs(s: Session, task: Task) -> dict:
    return {"video_id": task.video_id, "duration_s": s.get(Video, task.video_id).duration_s}


def compute(inputs: dict, ws: Workspace) -> dict:
    """Scribe (ElevenLabs) si une clé est réglée sur le worker, sinon — ou en cas de panne — Whisper sur le GPU.
    La transcription est écrite dans le stockage ; le résultat ne porte que la langue et le moteur."""
    video_id = inputs["video_id"]
    data = None
    src = ws.fetch(source_key(video_id))
    if key := scribe_key():
        try:
            mp3 = ws.path("audio.mp3")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                            "-b:a", "64k", str(mp3)], check=True)
            data = scribe.to_transcript(scribe.call(mp3, key), duration=inputs["duration_s"] or 0.0)
        except (httpx.HTTPError, subprocess.CalledProcessError, KeyError, ValueError) as e:
            log.warning("Scribe indisponible pour la vidéo %s (%s) : Whisper", video_id, type(e).__name__)
    if data is None:
        # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
        data = whisper_transcript(read_audio(src))
    put_json(transcript_key(video_id), json.dumps(data, ensure_ascii=False))
    return {"language": data["language"], "engine": data.get("engine")}


def apply_result(s: Session, task: Task, result: dict) -> None:
    video = s.get(Video, task.video_id)
    # vidéo de l'agent : langue du streamer (config/agent.yaml) ; Whisper se trompe quand le jeu parle une autre langue
    if not (video.agent_run_id and video.language):
        video.language = result["language"]


def transcribe(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
