"""Rangement des fichiers sur disque et écriture atomique (jamais de résultat à moitié écrit)."""
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from clipfactory.settings import get_settings


def video_dir(video_id: int) -> Path:
    return get_settings().data_dir / "videos" / str(video_id)


def clip_dir(video_id: int, clip_id: int) -> Path:
    return video_dir(video_id) / "clips" / str(clip_id)


def assets_dir(video_id: int, clip_id: int) -> Path:
    """Fichiers importés dans l'éditeur (B-roll, musiques) pour ce clip."""
    return clip_dir(video_id, clip_id) / "assets"


@contextmanager
def atomic_path(dest: Path) -> Iterator[Path]:
    """Donne un chemin temporaire à côté de `dest`, renommé en `dest` seulement si le bloc réussit."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.stem}.{uuid.uuid4().hex}.tmp{dest.suffix}")
    try:
        yield tmp
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()


def atomic_write_text(dest: Path, text: str) -> None:
    with atomic_path(dest) as tmp:
        tmp.write_text(text, encoding="utf-8")
