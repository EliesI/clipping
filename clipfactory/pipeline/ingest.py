"""Étape ingest : récupère la vidéo (URL via yt-dlp, ou fichier de data/inbox, supprimé après
l'envoi de la source dans le stockage), la décrit, détecte les doublons."""
import hashlib
import subprocess
from pathlib import Path

import yt_dlp
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.db.models import Task, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.media import probe
from clipfactory.settings import get_settings
from clipfactory.storage import source_key
from clipfactory.workspace import workspace

_PERMANENT = ("private video", "video unavailable", "has been removed", "unsupported url",
              "account associated with this video has been terminated", "not available in your country",
              "members-only")


def is_permanent_download_error(message: str) -> bool:
    m = message.lower()
    return any(p in m for p in _PERMANENT)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest_dir: Path) -> tuple[Path, dict]:
    opts = {"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
            "merge_output_format": "mp4", "outtmpl": str(dest_dir / "dl.%(ext)s"),
            "quiet": True, "noprogress": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    # le conteneur réel peut différer de mp4 (formats de repli) : on prend le fichier effectivement écrit
    downloads = info.get("requested_downloads") or []
    if downloads and downloads[0].get("filepath") and Path(downloads[0]["filepath"]).exists():
        return Path(downloads[0]["filepath"]), info
    found = sorted(dest_dir.glob("dl.*"))
    if not found:
        raise PermanentError("téléchargement terminé mais aucun fichier trouvé")
    return found[0], info


def ingest(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    video.state = VideoState.PROCESSING
    key = source_key(video.id)
    inbox_file = None
    with workspace(task) as ws:
        if video.url:
            try:
                path, info = download(video.url, ws.dir)
            except yt_dlp.utils.DownloadError as e:
                if is_permanent_download_error(str(e)):
                    raise PermanentError(str(e)) from e
                raise
            video.title = info.get("title") or video.title
            video.channel = info.get("channel") or info.get("uploader")
        else:
            src = Path(video.source_path)
            inbox = (get_settings().data_dir / "inbox").resolve()
            if src.exists() and src.resolve().is_relative_to(inbox):
                path = inbox_file = src
            elif blobstore.exists(key):   # reprise : la source a déjà été envoyée et l'inbox vidée
                path = ws.fetch(key)
            else:
                raise PermanentError(f"fichier introuvable dans data/inbox : {src}")
            video.title = video.title or src.stem

        digest = sha256_file(path)
        original = s.scalar(select(Video).where(Video.sha256 == digest, Video.id != video.id))
        if original is not None and original.state == VideoState.FAILED:
            # l'original a échoué : la nouvelle vidéo reprend son empreinte au lieu d'être un doublon
            original.sha256 = None
            s.flush()
            original = None
        if original is not None:
            video.state = VideoState.DUPLICATE
            video.duplicate_of = original.id
            blobstore.delete(key)         # envoyée par une tentative précédente
            if inbox_file is not None:
                inbox_file.unlink(missing_ok=True)
            return
        try:
            info = probe(path)
        except subprocess.CalledProcessError as e:
            raise PermanentError(f"fichier vidéo illisible : {e}") from e
        ws.publish(path, key, "video/mp4")
    video.sha256 = digest
    video.width, video.height = info.width, info.height
    video.fps, video.fps_str, video.duration_s = info.fps, info.fps_str, info.duration
    if inbox_file is not None:
        inbox_file.unlink(missing_ok=True)
