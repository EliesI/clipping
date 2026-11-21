"""Étape ingest : récupère la vidéo — lien (yt-dlp, seulement la plage demandée), fichier envoyé depuis
le site (uploads/…, découpé sans réencodage) ou fichier de data/inbox (administration) —, envoie la source dans le
stockage, la décrit et détecte les doublons parmi les vidéos du même compte (doublon : crédits remboursés)."""
import hashlib
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import httpx
import yt_dlp
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore, credits, pricing, twitch_auth as tw, youtube_auth
from clipfactory.config import profile_config
from clipfactory.db.models import Task, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.moments.audio import fetch_parts, hls_section
from clipfactory.media import LOCAL_ONLY, UPLOAD_FORMATS, VideoInfo, probe, untrusted_input
from clipfactory.settings import get_settings
from clipfactory.storage import is_upload_key, source_key, upload_meta_key
from clipfactory.workspace import Workspace, workspace

_PERMANENT = ("private video", "no suitable extractor", "video unavailable", "has been removed", "unsupported url",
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


# liens des comptes : extracteurs connus seulement ; le générique lirait n'importe quelle adresse (y compris les
# services internes : api, minio, métadonnées du VPS) et en renverrait le titre
ALLOWED_EXTRACTORS = ["default", "-generic"]


def download(url: str, dest_dir: Path, section: tuple[float, float] | None = None, *,
             twitch_auth: bool = False) -> tuple[Path, dict]:
    opts = {"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
            "merge_output_format": "mp4", "outtmpl": str(dest_dir / "dl.%(ext)s"),
            "quiet": True, "noprogress": True, "allowed_extractors": ALLOWED_EXTRACTORS}
    opts.update(youtube_auth.ydl_opts(url))
    opts.update(tw.ydl_opts(url, allowed=twitch_auth))
    if section is not None:
        # seule la plage est téléchargée (coupe aux images clés : quelques secondes de marge possibles)
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [section])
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


TWITCH_VOD = re.compile(r"twitch\.tv/videos/\d+")


def twitch_section(url: str, dest_dir: Path, section: tuple[float, float], *,
                   twitch_auth: bool = False) -> tuple[Path, dict]:
    """Plage d'une rediff Twitch : seuls les morceaux HLS qui la couvrent (yt-dlp lit ces playlists comme un direct,
    en temps réel, et rend un fichier vide sur les rediffs fMP4), puis coupe au début demandé."""
    opts = {"format": "best[height<=1080]/best", "quiet": True, "allowed_extractors": ALLOWED_EXTRACTORS,
            **tw.ydl_opts(url, allowed=twitch_auth)}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    http = httpx.Client(timeout=30, follow_redirects=True)
    urls, t0, fmp4 = hls_section(http.get(info["url"]).raise_for_status().text, info["url"], *section)
    if not urls:
        raise PermanentError("plage hors de la rediff")
    raw = fetch_parts(urls, dest_dir / ("part.mp4" if fmp4 else "part.ts"), http)
    dest = dest_dir / "dl.mp4"
    cut(raw, dest, section[0] - t0, section[1] - section[0], formats=UPLOAD_FORMATS + ",mpegts")
    raw.unlink()
    return dest, info


def cut(src: Path, dest: Path, start: float | None, max_s: float | None, formats: str = UPLOAD_FORMATS) -> None:
    """Extrait au plus `max_s` secondes à partir de `start` (ou tout) sans réencodage et les remet en MP4 (mov, mkv,
    webm acceptés en entrée)."""
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    if max_s is not None:
        cmd += ["-t", f"{max_s:.3f}"]
    cmd += [*untrusted_input(formats=formats), "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
            "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(dest)]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise PermanentError(f"fichier vidéo illisible : {done.stderr.strip()[-500:]}")


def moov_first(path: Path) -> bool:
    """L'index (boîte `moov`) précède-t-il les données (`mdat`) ? Sinon le navigateur doit aller le chercher en fin
    de fichier avant de pouvoir se placer dans la vidéo (éditeur lent sur une grosse source)."""
    with path.open("rb") as f:
        while header := f.read(8):
            if len(header) < 8:
                return False
            size, kind = int.from_bytes(header[:4], "big"), header[4:]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if size == 1:
                size = int.from_bytes(f.read(8), "big") - 8
            elif size == 0:
                return False
            f.seek(size - 8, 1)
    return False


def faststart(path: Path, dest: Path) -> Path:
    """Copie sans réencodage avec l'index au début, si besoin ; renvoie le fichier à publier."""
    if moov_first(path):
        return path
    done = subprocess.run(["ffmpeg", "-v", "error", "-y", *untrusted_input(), "-i", str(path), "-map", "0",
                           "-c", "copy", "-movflags", "+faststart", str(dest)], capture_output=True, text=True)
    if done.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise PermanentError(f"fichier vidéo illisible : {done.stderr.strip()[-500:]}")
    return dest


def section_of(video: Video) -> tuple[float, float] | None:
    if video.range_start_s is None or video.range_end_s is None:
        return None
    return video.range_start_s, video.range_end_s


def paid_seconds(s: Session, video: Video) -> float | None:
    """Durée payée : la plage demandée, sinon celle couverte par les clips réservés (vidéo montée directement :
    2 min 30 par clip), au moins la durée maximale d'un clip ; None : sans contrôle (vidéo de l'administration)."""
    if (section := section_of(video)) is not None:
        return section[1] - section[0]
    if video.owner_id is None:
        return None
    return max(profile_config(s, video.profile_id).rules.max_duration_s,
               (video.credits_reserved or 0) * pricing.DIRECT_SLICE_S)


def _drop_upload(key: str) -> None:
    blobstore.delete(key)
    blobstore.delete(upload_meta_key(key))


def fetch_url(url: str, ws: Workspace, section: tuple[float, float] | None, *,
              twitch_auth: bool = False) -> tuple[Path, dict]:
    """Télécharge le lien (seulement la plage demandée) et remet l'index au début ; renvoie le fichier et les
    informations de yt-dlp. Erreur définitive pour une vidéo privée, supprimée, etc. `twitch_auth` : vidéo de
    l'agent (cookies Twitch du propriétaire), jamais pour un client."""
    if section is not None and TWITCH_VOD.search(url):
        path, info = twitch_section(url, ws.dir, section, twitch_auth=twitch_auth)
        return faststart(path, ws.path("source-faststart.mp4")), info
    try:
        path, info = download(url, ws.dir, section, twitch_auth=twitch_auth)
    except yt_dlp.utils.DownloadError as e:
        if is_permanent_download_error(str(e)):
            raise PermanentError(str(e)) from e
        raise
    return faststart(path, ws.path("source-faststart.mp4")), info


def probe_source(path: Path, *, shared: bool = False) -> VideoInfo:
    try:
        return probe(path, untrusted=LOCAL_ONLY if shared else None)
    except subprocess.CalledProcessError as e:
        raise PermanentError(f"fichier vidéo illisible : {e}") from e


def find_original(s: Session, video: Video, digest: str) -> Video | None:
    """Vidéo du même compte déjà ingérée avec la même empreinte (un original en échec n'en est pas un)."""
    same_owner = Video.owner_id.is_(None) if video.owner_id is None else Video.owner_id == video.owner_id
    original = s.scalar(select(Video).where(Video.sha256 == digest, Video.id != video.id, same_owner))
    if original is not None and original.state == VideoState.FAILED:
        # l'original a échoué : la nouvelle vidéo reprend son empreinte au lieu d'être un doublon
        original.sha256 = None
        s.flush()
        original = None
    return original


def finish_ingest(s: Session, video: Video, digest: str, info: VideoInfo,
                  publish: Callable[[], None] | None = None) -> bool:
    """Fin commune des ingestions : doublon (source retirée du stockage, solde rendu) → False ; sinon durée vérifiée
    face à ce qui a été payé (plage demandée, ou durée maximale d'un clip pour une vidéo courte), source publiée
    (`publish`, si elle ne l'est pas déjà) et colonnes remplies."""
    key = source_key(video.id)
    original = find_original(s, video, digest)
    if original is not None:
        video.state = VideoState.DUPLICATE
        video.duplicate_of = original.id
        blobstore.delete(key)         # envoyée par cette tentative ou une précédente
        credits.refund(s, video, f"doublon de la vidéo {original.id}")
        return False
    # durée réelle au-delà de ce qui a été payé (durée annoncée fausse) : échec définitif, solde rendu
    paid = paid_seconds(s, video)
    if paid is not None and info.duration > paid + 60:
        blobstore.delete(key)
        raise PermanentError(f"durée réelle ({info.duration:.0f} s) qui dépasse les {paid:.0f} s payées")
    if publish is not None:
        publish()
    video.sha256 = digest
    video.width, video.height = info.width, info.height
    video.fps, video.fps_str, video.duration_s = info.fps, info.fps_str, info.duration
    return True


def ingest(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    video.state = VideoState.PROCESSING
    key = source_key(video.id)
    section = section_of(video)
    inbox_file = upload = shared = None
    with workspace(task) as ws:
        if video.url:
            path, info = fetch_url(video.url, ws, section, twitch_auth=bool(video.agent_run_id))
            video.title = info.get("title") or video.title
            video.channel = info.get("channel") or info.get("uploader")
        elif is_upload_key(video.source_path) or (video.passage and video.source_path):
            # passage d'un fichier envoyé : source de la vidéo parente, partagée, jamais supprimée ici
            upload = video.source_path if is_upload_key(video.source_path) else None
            shared = video.source_path
            if blobstore.exists(key):     # reprise : source déjà découpée et envoyée par une tentative précédente
                path = ws.fetch(key)
            else:
                try:
                    src = ws.fetch(shared)
                except blobstore.StorageNotFound:
                    raise PermanentError("fichier envoyé introuvable (supprimé après 24 h ?) : "
                                         "ajoute-le à nouveau") from None
                path = ws.path("source.mp4")
                # jamais plus que ce qui a été payé, même si le conteneur annonçait une durée plus courte
                paid_s = paid_seconds(s, video)
                length = None if section is None else section[1] - section[0]
                if paid_s is not None:
                    length = paid_s if length is None else min(length, paid_s)
                cut(src, path, section[0] if section else None, length)
        else:
            src = Path(video.source_path)
            inbox = (get_settings().data_dir / "inbox").resolve()
            if src.exists() and src.resolve().is_relative_to(inbox):
                inbox_file = src
                path = faststart(src, ws.path("source-faststart.mp4"))
            elif blobstore.exists(key):   # reprise : la source a déjà été envoyée et l'inbox vidée
                path = ws.fetch(key)
            else:
                raise PermanentError(f"fichier introuvable dans data/inbox : {src}")
            video.title = video.title or src.stem

        digest = sha256_file(path)
        finish_ingest(s, video, digest, probe_source(path, shared=bool(shared)),
                      publish=lambda: ws.publish(path, key, "video/mp4"))
    # doublon ou non, le fichier de l'inbox et l'envoi temporaire ne servent plus
    if inbox_file is not None:
        inbox_file.unlink(missing_ok=True)
    if upload is not None:
        _drop_upload(upload)
