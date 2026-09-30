"""Étape refine : coupe au point le plus silencieux entre le mot voisin et le mot du clip, alignée sur une image."""
import math

import numpy as np
from sqlalchemy.orm import Session

from clipfactory.db.models import Clip, Task
from clipfactory.media import read_audio
from clipfactory.pipeline.words import Word, load_transcript
from clipfactory.storage import video_dir

SR = 16000
HALF_WINDOW_S = 0.02  # fenêtre d'énergie de 40 ms


def quietest_time(audio: np.ndarray, sr: int, t0: float, lo: float, hi: float, fps: float) -> float:
    best, best_t = None, round(lo * fps) / fps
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
    lo = first["s"] - 0.3
    if i0 > 0:
        lo = max(lo, words[i0 - 1]["e"] - 0.05)
    hi = last["e"] + 0.4
    if i1 + 1 < len(words):
        hi = min(hi, words[i1 + 1]["s"] + 0.05)
    return (max(0.0, round(lo, 3)), round(first["s"] + 0.02, 3)), (round(last["e"] - 0.05, 3), min(duration, round(hi, 3)))


def refine(s: Session, task: Task) -> None:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    words = load_transcript(video_dir(video.id) / "transcript.json")["words"]
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - clip.start_s))
    i1 = min(range(len(words)), key=lambda i: abs(words[i]["e"] - clip.end_s))
    (a0, a1), (b0, b1) = cut_windows(words, i0, i1, video.duration_s)
    src = video_dir(video.id) / "source.mp4"
    clip.start_s = quietest_time(read_audio(src, a0, a1 + 0.05, SR), SR, a0, a0, a1, video.fps)
    clip.end_s = quietest_time(read_audio(src, b0, b1 + 0.05, SR), SR, b0, b0, b1, video.fps)
