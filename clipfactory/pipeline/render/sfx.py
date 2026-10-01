"""Piste d'effets sonores de l'accroche : un tic sec à chaque changement de police du mot-clé, et un impact
dont le coup tombe à la fin de l'accroche. Mixée sous la voix au rendu."""
import subprocess
import wave
from pathlib import Path

import numpy as np

from clipfactory.config import Hook

SR = 48000


def tick(rng: np.random.Generator, sr: int = SR, dur: float = 0.012) -> np.ndarray:
    """Clic sec : bruit filtré 1,5–12 kHz, décroissance de 2,5 ms."""
    n = int(dur * sr)
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / sr)
    spec[(f < 1500) | (f > 12000)] = 0
    x = np.fft.irfft(spec, n) * np.exp(-np.arange(n) / (0.0025 * sr))
    return x / (np.abs(x).max() + 1e-9)


def load_sound(path: Path, sr: int = SR) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64)


def _add(out: np.ndarray, sound: np.ndarray, at: float, gain: float, sr: int) -> None:
    i = int(round(at * sr))
    a, b = max(0, i), min(len(out), i + len(sound))
    if b > a:
        out[a:b] += gain * sound[a - i:b - i]


def build_sfx(dur: float, switches: list[float], hook_end: float, hk: Hook, sfx_dir: Path, seed: int,
              sr: int = SR) -> np.ndarray:
    """Piste mono de la durée du clip : tics aux `switches` (niveau variable, comme un vrai montage),
    impact aligné sur `hook_end`."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(round(dur * sr)))
    for t in switches:
        _add(out, tick(rng, sr), t, hk.tick_gain * rng.uniform(0.35, 1.0), sr)
    if hk.impact:
        _add(out, load_sound(sfx_dir / f"{hk.impact}.wav", sr), hook_end - hk.impact_hit_s, hk.impact_gain, sr)
    return np.clip(out, -1.0, 1.0)


def write_wav(path: Path, x: np.ndarray, sr: int = SR) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
