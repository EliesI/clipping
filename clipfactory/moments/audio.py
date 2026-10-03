"""Signal du son : piste audio seule (jamais la vidéo), intensité sonore par seconde (ffmpeg ebur128), pics au-dessus
du niveau habituel du streamer (médiane glissante, silences exclus)."""
import re
import subprocess
from pathlib import Path

import numpy as np
import yt_dlp

from clipfactory.moments.config import AudioCfg
from clipfactory.moments.peaks import AUDIO, Peak, rolling_median, runs

M_LINE = re.compile(r"t:\s*([\d.]+)\s+TARGET.*?M:\s*(-?[\d.]+)")


def download_audio(url: str, dest: Path) -> Path:
    # morceaux HLS en parallèle : un par un, une rediff de 3 h prend ~3 h à télécharger
    # Twitch : « Audio_Only » ; sinon la plus petite vidéo (jamais la source en 1080p pour n'écouter que le son)
    opts = {"format": "Audio_Only/audio_only/bestaudio[vcodec=none]/worst",
            "outtmpl": str(dest.with_suffix(".%(ext)s")), "quiet": True,
            "noprogress": True, "concurrent_fragment_downloads": 16}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return Path(ydl.prepare_filename(info))


def extract_audio(src: Path, dest: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "96k",
                    str(dest)], check=True)
    return dest


def parse_ebur128(stderr: str) -> list[float]:
    """Moyenne énergétique des mesures « M » (toutes les 100 ms) par seconde entière."""
    buckets: dict[int, list[float]] = {}
    for t, m in M_LINE.findall(stderr):
        buckets.setdefault(int(float(t)), []).append(float(m))
    if not buckets:
        return []
    out = []
    for sec in range(max(buckets) + 1):
        vals = buckets.get(sec)
        out.append(10 * np.log10(np.mean([10 ** (v / 10) for v in vals])) if vals else -70.0)
    return [round(float(v), 2) for v in out]


def loudness(path: Path) -> list[float]:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128",
                           "-f", "null", "-"], capture_output=True, text=True, check=True)
    return parse_ebur128(done.stderr)


def audio_peaks(lufs: list[float], cfg: AudioCfg) -> list[Peak]:
    x = np.asarray(lufs, dtype=float)
    if len(x) == 0:
        return []
    voiced = x > cfg.floor_lufs
    if not voiced.any():
        return []
    # niveau habituel calculé sans les silences : un silence remplacé par le niveau médian du stream
    filled = np.where(voiced, x, np.median(x[voiced]))
    normal = rolling_median(filled, cfg.baseline_s)
    excess = np.where(voiced, x - normal, 0.0)
    peaks = []
    for a, b in runs(excess >= cfg.min_lu):
        if b - a < cfg.min_len_s:
            continue
        i = a + int(np.argmax(excess[a:b]))
        peaks.append(Peak(float(i), min(1.0, excess[i] / (cfg.min_lu * 2)), AUDIO, f"son +{excess[i]:.0f} LU"))
    return peaks
