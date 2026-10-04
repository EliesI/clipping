"""Étape refine : coupe au point le plus silencieux entre le mot voisin et le mot du clip, alignée sur une image."""
import math

import numpy as np
from sqlalchemy.orm import Session

from clipfactory.db.models import Clip, Task
from clipfactory.errors import PermanentError
from clipfactory.media import read_audio
from clipfactory.pipeline.steps import run_local
from clipfactory.pipeline.words import Word
from clipfactory.storage import read_transcript, source_key
from clipfactory.workspace import Workspace

SR = 16000
HALF_WINDOW_S = 0.02  # fenêtre d'énergie de 40 ms
TOUCH_S = 0.1  # écart en dessous duquel deux mots sont considérés comme collés


def quietest_time(audio: np.ndarray, sr: int, t0: float, lo: float, hi: float, fps: float, fallback: float) -> float:
    """Instant d'image le plus silencieux dans [lo, hi] ; `fallback` si aucun instant d'image n'y tient."""
    best, best_t = None, fallback
    half = int(HALF_WINDOW_S * sr)
    for k in range(math.ceil(lo * fps - 1e-9), math.floor(hi * fps + 1e-9) + 1):
        t = k / fps
        c = int(round((t - t0) * sr))
        seg = audio[max(0, c - half):c + half]
        if len(seg) == 0:
            continue
        energy = float(np.mean(seg ** 2))
        if best is None or energy < best:
            best, best_t = energy, t
    return best_t


def cut_windows(words: list[Word], i0: int, i1: int, duration: float) -> tuple[tuple[float, float], tuple[float, float]]:
    first, last = words[i0], words[i1]
    # Les fenêtres mordent volontairement de 20 ms / 50 ms sur le mot : les timestamps Whisper sont imprécis.
    # Mots collés (écart < TOUCH_S) : la frontière Whisper n'est pas fiable, la vraie pause peut être plus loin ;
    # on cherche alors jusque dans le mot voisin, sans dépasser son milieu : il reste hors du clip pour les
    # sous-titres (un mot est dans le clip si son milieu y est).
    lo = first["s"] - 0.3
    if i0 > 0:
        prev = words[i0 - 1]
        lo = max(lo, (prev["s"] + prev["e"]) / 2 + 0.02 if first["s"] - prev["e"] < TOUCH_S else prev["e"] - 0.05)
    hi = last["e"] + 0.4
    if i1 + 1 < len(words):
        nxt = words[i1 + 1]
        hi = min(hi, (nxt["s"] + nxt["e"]) / 2 - 0.02 if nxt["s"] - last["e"] < TOUCH_S else nxt["s"] + 0.05)
    return (max(0.0, round(lo, 3)), round(first["s"] + 0.02, 3)), (round(last["e"] - 0.05, 3), min(duration, round(hi, 3)))


def build_inputs(s: Session, task: Task) -> dict:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    moment = clip.moment
    whole = moment.start_s <= 0.05 and moment.end_s >= (video.duration_s or 0) - 0.05
    if video.fps and video.duration_s and (video.passage or whole):
        # source courte ou passage : bornes voulues par la sélection (action muette comprise), alignées sur les
        # images ; ni mot ni audio à lire, donc aucun calcul GPU
        return {"immediate": {
            "start_s": math.floor(moment.start_s * video.fps) / video.fps,
            "end_s": min(video.duration_s, math.ceil(moment.end_s * video.fps) / video.fps)}}
    # bornes du moment (cerveau, alignées sur les mots), pas celles du clip : relancer refine ne dérive pas
    return {"video_id": video.id, "fps": video.fps, "duration_s": video.duration_s,
            "moment_start_s": moment.start_s, "moment_end_s": moment.end_s}


def compute(inputs: dict, ws: Workspace) -> dict:
    video_id = inputs["video_id"]
    words = read_transcript(video_id)["words"]
    if not words:
        raise PermanentError("transcription sans mot : ajustement impossible")
    if inputs["fps"] is None or inputs["duration_s"] is None:
        raise PermanentError("fps ou durée de la vidéo inconnus : ajustement impossible")
    fps = inputs["fps"]
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - inputs["moment_start_s"]))
    i1 = max(i0, min(range(len(words)), key=lambda i: abs(words[i]["e"] - inputs["moment_end_s"])))
    (a0, a1), (b0, b1) = cut_windows(words, i0, i1, inputs["duration_s"])
    src = ws.fetch(source_key(video_id))
    start = quietest_time(read_audio(src, a0, max(a0, a1) + 0.05, SR), SR, a0, a0, a1, fps,
                          fallback=math.floor(words[i0]["s"] * fps) / fps)
    end = quietest_time(read_audio(src, b0, max(b0, b1) + 0.05, SR), SR, b0, b0, b1, fps,
                        fallback=math.ceil(words[i1]["e"] * fps) / fps)
    return {"start_s": start, "end_s": end} if end > start else {}   # sinon on garde les bornes d'origine


def apply_result(s: Session, task: Task, result: dict) -> None:
    if result:
        clip = s.get(Clip, task.clip_id)
        clip.start_s, clip.end_s = result["start_s"], result["end_s"]


def refine(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
