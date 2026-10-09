"""Clés des fichiers dans le stockage objet, lecture des petits JSON, écriture atomique locale."""
import json
import os
import re
import threading
import uuid
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from clipfactory import blobstore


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



def video_prefix(video_id: int) -> str:
    return f"videos/{video_id}/"


def source_key(video_id: int) -> str:
    return f"videos/{video_id}/source.mp4"


def transcript_key(video_id: int) -> str:
    return f"videos/{video_id}/transcript.json"


def speakers_key(video_id: int) -> str:
    return f"videos/{video_id}/speakers.npy"


def clip_prefix(video_id: int, clip_id: int) -> str:
    return f"videos/{video_id}/clips/{clip_id}/"


def plan_key(video_id: int, clip_id: int) -> str:
    return f"{clip_prefix(video_id, clip_id)}plan.json"


def render_key(video_id: int, clip_id: int, template: str) -> str:
    return f"{clip_prefix(video_id, clip_id)}renders/{template}.mp4"


def subs_key(video_id: int, clip_id: int, template: str) -> str:
    return f"{clip_prefix(video_id, clip_id)}subs-{template}.ass"


def debug_key(video_id: int, clip_id: int, template: str) -> str:
    return f"{clip_prefix(video_id, clip_id)}debug-{template}.mp4"


def qa_key(video_id: int, clip_id: int) -> str:
    return f"{clip_prefix(video_id, clip_id)}qa.png"


def thumb_key(video_id: int, clip_id: int, version: int | None = None) -> str:
    """Miniature d'un clip ; `version` (date du rendu) : une clé par rendu, une miniature à jour se reconnaît sans
    interroger le stockage."""
    return f"{clip_prefix(video_id, clip_id)}thumb{f'-{version}' if version is not None else ''}.jpg"


def assets_prefix(video_id: int, clip_id: int) -> str:
    """Fichiers importés dans l'éditeur (B-roll, musiques) pour ce clip."""
    return f"{clip_prefix(video_id, clip_id)}assets/"


def asset_key(video_id: int, clip_id: int, name: str) -> str:
    return f"{assets_prefix(video_id, clip_id)}{name}"


# Fichiers envoyés depuis le site (avant l'ingestion) : uploads/<compte>/<32 hex>.<ext>, plus <clé>.json (nom,
# taille, envoi en plusieurs parties, durée). Supprimés par l'ingestion, ou par le nettoyage après 24 h sans usage.
UPLOAD_EXTS = ("mp4", "mov", "mkv", "webm")
UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{32}\.(mp4|mov|mkv|webm)$")


def upload_key(user_id: int, upload_id: str) -> str:
    return f"uploads/{user_id}/{upload_id}"


def upload_meta_key(key: str) -> str:
    return f"{key}.json"


def is_upload_key(value: str | None) -> bool:
    return bool(value) and value.startswith("uploads/")


def put_json(key: str, text: str) -> None:
    blobstore.put_bytes(key, text.encode("utf-8"), "application/json")


# Petits JSON relus souvent (aperçu de l'éditeur à chaque retouche) : gardés en mémoire tant que l'etag ne change pas.
_JSON_CACHE: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
_JSON_LOCK = threading.Lock()
_JSON_MAX = 32


def _read_cached(key: str) -> bytes:
    info = blobstore.stat(key)
    if info is None:
        raise blobstore.StorageNotFound(key)
    with _JSON_LOCK:
        hit = _JSON_CACHE.get(key)
        if hit is not None and hit[0] == info.etag:
            _JSON_CACHE.move_to_end(key)
            return hit[1]
    data = blobstore.get_bytes(key)
    with _JSON_LOCK:
        _JSON_CACHE[key] = (info.etag, data)
        _JSON_CACHE.move_to_end(key)
        while len(_JSON_CACHE) > _JSON_MAX:
            _JSON_CACHE.popitem(last=False)
    return data


def read_transcript(video_id: int) -> dict:
    return json.loads(_read_cached(transcript_key(video_id)))


def read_plan_key(key: str | None):
    """Plan d'analyse (`ClipPlan`) rangé sous `key`, ou None si le clip n'a pas encore été analysé."""
    if not key:
        return None
    from clipfactory.pipeline.analyze.plan import ClipPlan
    return ClipPlan.model_validate_json(_read_cached(key))


def read_plan(clip):
    """Plan d'analyse du clip (`ClipPlan`), ou None s'il n'a pas encore été analysé."""
    return read_plan_key(clip.plan_path)
