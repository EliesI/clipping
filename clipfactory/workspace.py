"""Dossier de travail d'une tâche (supprimé à la fin, même en cas d'erreur) et cache local des gros fichiers du
stockage objet (sources, rendus, fichiers importés), partagé par les tâches d'un même worker.

Cache : un fichier par (clé, etag), éviction des moins récemment utilisés au-delà de CF_CACHE_MAX_GB. Une tâche garde
un verrou partagé sur chaque fichier du cache qu'elle utilise : l'éviction (verrou exclusif non bloquant) l'épargne.
"""
import fcntl
import hashlib
import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from pathlib import Path

from clipfactory import blobstore
from clipfactory.errors import LowDisk
from clipfactory.settings import get_settings

CACHE_MIN_BYTES = 8 * 1024 * 1024   # en dessous : copie simple dans le dossier de travail
LOW_DISK_RETRY = timedelta(minutes=5)
GB = 1024 ** 3


def _cache_files(cache: Path) -> list[Path]:
    return [p for p in cache.iterdir() if p.is_file() and p.suffix != ".lock" and not p.name.startswith(".")]


def evict(cache: Path, max_bytes: float) -> None:
    """Supprime les fichiers du cache les moins récemment utilisés tant que le total dépasse `max_bytes`, sauf ceux
    qu'une tâche utilise encore."""
    sized = []
    for p in _cache_files(cache):
        try:
            st = p.stat()
        except FileNotFoundError:            # supprimé entre la liste et le stat par un autre fil
            continue
        sized.append((st.st_mtime, st.st_size, p))
    sized.sort(key=lambda t: t[0])
    files = [p for _, _, p in sized]
    total = sum(size for _, size, _ in sized)
    for p in files:
        if total <= max_bytes:
            return
        with open(cache / f"{p.name[:64]}.lock", "a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue                     # utilisé par une tâche en cours
            try:
                size = p.stat().st_size
            except FileNotFoundError:
                continue
            p.unlink(missing_ok=True)
            total -= size


class Workspace:
    def __init__(self, root: Path, stack: ExitStack):
        self.dir = root
        self._stack = stack

    def path(self, name: str) -> Path:
        """Chemin d'un fichier produit par la tâche dans son dossier de travail."""
        return self.dir / name

    def fetch(self, key: str) -> Path:
        """Chemin local du fichier de `key` (StorageNotFound s'il n'existe pas)."""
        info = blobstore.stat(key)
        if info is None:
            raise blobstore.StorageNotFound(key)
        if info.size < CACHE_MIN_BYTES:
            dest = self.dir / "in" / key
            blobstore.get_file(key, dest)
            return dest
        return self._cached(key, info.etag)

    def _cached(self, key: str, etag: str) -> Path:
        settings = get_settings()
        cache = settings.cache_dir
        cache.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(f"{key}\0{etag}".encode()).hexdigest()
        path = cache / f"{digest}{Path(key).suffix}"
        lock = self._stack.enter_context(open(cache / f"{digest}.lock", "a+"))
        fcntl.flock(lock, fcntl.LOCK_EX)     # une seule copie à la fois du même fichier
        try:
            if path.exists():
                os.utime(path)               # récemment utilisé : évincé en dernier
            else:
                blobstore.get_file(key, path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_SH)   # gardé jusqu'à la fin de la tâche
        evict(cache, settings.cache_max_gb * GB)
        return path

    def publish(self, path: Path, key: str, content_type: str | None = None) -> None:
        """Envoie un résultat dans le stockage (visible seulement une fois complet)."""
        blobstore.put_file(key, path, content_type)


@contextmanager
def workspace(task) -> Iterator[Workspace]:
    """Dossier de travail de la tâche ; reporte la tâche (LowDisk) si le disque de travail est presque plein."""
    from clipfactory.queue import utcnow

    settings = get_settings()
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(settings.work_dir).free
    if free < settings.min_free_gb * GB:
        raise LowDisk(utcnow() + LOW_DISK_RETRY,
                      f"espace disque insuffisant ({free / GB:.1f} Go libres, {settings.min_free_gb:g} Go requis) : "
                      f"tâche reportée de {LOW_DISK_RETRY.seconds // 60} min")
    root = settings.work_dir / f"{task.id}-{uuid.uuid4().hex[:8]}"
    root.mkdir()
    try:
        with ExitStack() as stack:
            yield Workspace(root, stack)
    finally:
        shutil.rmtree(root, ignore_errors=True)
