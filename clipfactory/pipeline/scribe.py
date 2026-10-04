"""Transcription des clips par ElevenLabs Scribe v2 : plus juste que Whisper sur l'argot, les noms et la parole
couverte par le son du jeu. Seule la conversation compte : en français, les phrases en anglais (répliques du jeu,
annonces) sont retirées."""
import math
import re
from pathlib import Path

import httpx

from clipfactory.pipeline.words import Word

SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"
LANG3 = {"fra": "fr", "eng": "en", "spa": "es", "deu": "de", "ita": "it", "por": "pt", "nld": "nl"}
SENTENCE_END = re.compile(r"[.!?…]$")
STRIP = re.compile(r"[^\w']+")
EN = {"the", "is", "are", "you", "you're", "gonna", "be", "it", "it's", "i", "i'm", "to", "and", "of", "my", "your",
      "we", "this", "that", "what", "yeah", "let's", "like", "there's", "he's", "she's", "did", "do", "don't", "got"}
FR = {"le", "la", "les", "de", "des", "un", "une", "et", "je", "tu", "il", "elle", "on", "nous", "vous", "c'est", "ça",
      "pas", "que", "qui", "moi", "lui", "est", "mais", "avec", "dans", "pour", "du", "au", "en", "ce", "se", "ne",
      "j'ai", "t'es", "frérot", "ouais", "oui", "non", "bon", "putain", "mec"}
GAP_S = 1.0


def call(path: Path, key: str, http: httpx.Client | None = None) -> dict:
    http = http or httpx.Client(timeout=180)
    with path.open("rb") as f:
        r = http.post(SCRIBE_URL, headers={"xi-api-key": key},
                      data={"model_id": "scribe_v2", "timestamps_granularity": "word", "tag_audio_events": "false"},
                      files={"file": (path.name, f, "audio/mpeg")})
    r.raise_for_status()
    return r.json()


def _foreign(tokens: list[str], language: str) -> bool:
    """Phrase dans une autre langue que celle de la vidéo (seulement repérée pour une vidéo en français)."""
    if language != "fr":
        return False
    words = {STRIP.sub("", t.lower()) for t in tokens}
    return bool(words & EN) and not words & FR


def to_transcript(resp: dict, duration: float) -> dict:
    code = resp.get("language_code") or "fr"
    language = LANG3.get(code, code[:2])
    items = [w for w in resp.get("words", []) if w.get("type") == "word" and w.get("text", "").strip()]
    sentences: list[list[dict]] = []
    for w in items:
        if sentences and not SENTENCE_END.search(sentences[-1][-1]["text"].strip()) \
                and w["start"] - sentences[-1][-1]["end"] <= GAP_S:
            sentences[-1].append(w)
        else:
            sentences.append([w])
    segments, words = [], []
    for sent in sentences:
        texts = [w["text"].strip() for w in sent]
        if _foreign(texts, language):
            continue
        segments.append({"start": sent[0]["start"], "end": sent[-1]["end"], "text": " ".join(texts)})
        words += [Word(w=" " + t, s=w["start"], e=w["end"], p=round(math.exp(min(0.0, w.get("logprob", 0.0))), 3))
                  for t, w in zip(texts, sent)]
    return {"language": language, "duration": duration, "segments": segments, "words": words, "engine": "scribe_v2"}
