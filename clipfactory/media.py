"""Accès aux médias via ffmpeg/ffprobe : informations, audio mono, images brutes."""
import json
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float
    fps_str: str
    duration: float


# fichiers envoyés par les comptes : le format est détecté d'après le contenu, pas l'extension. Seuls les
# démultiplexeurs des extensions acceptées (mp4/mov, mkv/webm) sont permis : une liste HLS ou un ffconcat déguisés
# feraient lire à ffmpeg les adresses qu'ils contiennent (réseau interne).
UPLOAD_FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
LOCAL_ONLY = "file"
INTERNAL_HTTP = "http,https,tcp,tls"   # lien signé interne vers le stockage, lu par ffprobe dans l'API


def untrusted_input(protocols: str = LOCAL_ONLY, formats: str = UPLOAD_FORMATS) -> list[str]:
    """Options d'entrée de ffmpeg/ffprobe pour un fichier envoyé (à placer avant `-i` ou le chemin)."""
    return ["-protocol_whitelist", protocols, "-format_whitelist", formats]


def probe(path: Path | str, *, untrusted: str | None = None) -> VideoInfo:
    """`untrusted` : fichier envoyé, avec les protocoles permis (LOCAL_ONLY, ou INTERNAL_HTTP pour un lien signé)."""
    guard = untrusted_input(untrusted) if untrusted else []
    out = subprocess.run(["ffprobe", "-v", "error", *guard, "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    if not data.get("streams"):
        raise subprocess.CalledProcessError(1, "ffprobe", output="aucun flux vidéo")
    stream = data["streams"][0]
    num, den = map(int, stream["r_frame_rate"].split("/"))
    try:
        duration = float(data["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        raise subprocess.CalledProcessError(1, "ffprobe", output="durée inconnue") from None
    return VideoInfo(int(stream["width"]), int(stream["height"]), num / den, stream["r_frame_rate"], duration)


def has_audio(path: Path) -> bool:
    """Le fichier a-t-il une piste audio ? (une vidéo importée peut être muette)"""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=index",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout
    return bool(out.strip())


def _seek(start: float | None, end: float | None) -> list[str]:
    args = []
    if start is not None:
        args += ["-ss", f"{max(start, 0):.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    return args


def read_audio(path: Path, start: float | None = None, end: float | None = None, sr: int = 16000) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", *_seek(start, end), "-i", str(path), "-ac", "1", "-ar", str(sr),
           "-f", "s16le", "-"]
    pcm = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.int16).astype(np.float32) / 32768


def iter_frames(path: Path, start: float | None, end: float | None, width: int, height: int,
                fps_str: str | None = None) -> Iterator[np.ndarray]:
    """Images BGR ; avec `fps_str`, cadence constante imposée (source à cadence variable : indice = temps × fps)."""
    rate = ["-fps_mode", "cfr", "-r", fps_str] if fps_str else []
    cmd = ["ffmpeg", "-v", "error", *_seek(start, end), "-i", str(path), "-vf", f"scale={width}:{height}", *rate,
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    size = width * height * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while len(buf := proc.stdout.read(size)) == size:
            yield np.frombuffer(buf, np.uint8).reshape(height, width, 3)
    if proc.returncode not in (0, None, -13):  # -13 : on a fermé le tube avant la fin
        raise subprocess.CalledProcessError(proc.returncode, cmd)


def read_frames(path: Path, start: float | None, end: float | None, width: int, height: int,
                fps_str: str | None = None) -> np.ndarray:
    frames = list(iter_frames(path, start, end, width, height, fps_str))
    return np.stack(frames) if frames else np.zeros((0, height, width, 3), np.uint8)
