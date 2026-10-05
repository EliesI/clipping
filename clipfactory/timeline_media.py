"""Bande de vignettes et forme d'onde de la timeline de l'éditeur, sur une plage de la vidéo source : calculées par
ffmpeg à la demande (lien signé interne vers le stockage), puis gardées dans le stockage à côté de la source."""
import json
import math
import subprocess

import numpy as np

from clipfactory import blobstore
from clipfactory.media import INTERNAL_HTTP, untrusted_input
from clipfactory.storage import source_key

STRIP_H = 48            # hauteur d'une vignette (px)
STRIP_STEP_S = 1.0      # une vignette par seconde de vidéo
WAVE_RATE = 20          # valeurs de la forme d'onde par seconde
MAX_SPAN_S = 600        # plage la plus longue acceptée (la vue de l'éditeur : clip ± 30 s, 180 s au plus)


def span(start: float, end: float) -> tuple[int, int]:
    """Plage arrondie à la seconde (clé de cache stable pendant de petits déplacements des bornes)."""
    lo, hi = max(0, math.floor(start)), math.ceil(end)
    if hi <= lo or hi - lo > MAX_SPAN_S:
        raise ValueError(f"plage invalide : {start}–{end} s")
    return lo, hi


def _key(video_id: int, name: str) -> str:
    return f"{source_key(video_id).rsplit('/', 1)[0]}/editor/{name}"


def _ffmpeg(args: list[str]) -> bytes:
    cmd = ["ffmpeg", "-v", "error", *untrusted_input(INTERNAL_HTTP), *args]
    return subprocess.run(cmd, check=True, capture_output=True, timeout=180).stdout


def strip(video_id: int, start: float, end: float) -> tuple[bytes, int]:
    """Vignettes de la plage, côte à côte (une par seconde), JPEG ; et leur nombre. Images clés seulement : rapide."""
    lo, hi = span(start, end)
    n = max(1, round((hi - lo) / STRIP_STEP_S))
    key = _key(video_id, f"strip-{lo}-{hi}.jpg")
    try:
        return blobstore.get_bytes(key), n
    except blobstore.StorageNotFound:
        pass
    url = blobstore.signed_url(source_key(video_id), internal=True)
    args = ["-ss", str(lo), "-t", str(hi - lo), "-i", url, "-an",
            "-vf", f"fps=1/{STRIP_STEP_S:g},scale=-2:{STRIP_H},tile={n}x1", "-frames:v", "1",
            "-q:v", "6", "-f", "image2", "-c:v", "mjpeg", "-"]
    # images clés seulement (rapide) ; s'il n'y en a pas assez dans la plage, toutes les images
    try:
        data = _ffmpeg(["-skip_frame", "nokey", *args])
    except subprocess.CalledProcessError:
        data = b""
    if not data:
        data = _ffmpeg(args)
    blobstore.put_bytes(key, data, "image/jpeg")
    return data, n


def waveform(video_id: int, start: float, end: float) -> dict:
    """Niveau du son de la plage, WAVE_RATE valeurs par seconde entre 0 et 100 (crête de chaque tranche)."""
    lo, hi = span(start, end)
    key = _key(video_id, f"wave-{lo}-{hi}.json")
    try:
        return json.loads(blobstore.get_bytes(key))
    except blobstore.StorageNotFound:
        pass
    url = blobstore.signed_url(source_key(video_id), internal=True)
    sr = 4000
    raw = _ffmpeg(["-ss", str(lo), "-t", str(hi - lo), "-i", url, "-vn", "-ac", "1", "-ar", str(sr),
                   "-f", "s16le", "-"])
    pcm = np.abs(np.frombuffer(raw, dtype=np.int16).astype(np.float32))
    per = sr // WAVE_RATE
    n = len(pcm) // per
    peaks = pcm[:n * per].reshape(n, per).max(axis=1) if n else np.zeros(0)
    top = float(np.percentile(peaks, 98)) if n else 1.0
    out = {"start": lo, "rate": WAVE_RATE,
           "peaks": [int(v) for v in np.clip(np.round(100 * peaks / max(top, 1.0)), 0, 100)]}
    blobstore.put_bytes(key, json.dumps(out).encode(), "application/json")
    return out
