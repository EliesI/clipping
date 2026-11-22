"""Découverte des rediffusions du jeu suivi : une vidéo par rediffusion retenue, bornée au passage consacré au jeu.
Source : les rediffusions Twitch du streamer, ou sa chaîne YouTube de rediffusions (`Streamer.youtube`)."""
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import yt_dlp
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import youtube_auth
from clipfactory.agent.config import AgentConfig, AgentConfigError, Streamer
from clipfactory.api.videos import create_video
from clipfactory.db.models import AgentRun, AppUser, Profile, Video
from clipfactory.moments.twitch_api import TwitchApi
from clipfactory.pipeline.ingest import ALLOWED_EXTRACTORS

log = logging.getLogger(__name__)
YOUTUBE_UPLOADS = 15                    # dernières vidéos lues sur l'onglet « Vidéos » d'une chaîne
_GTA = re.compile(r"\bgta(?:\s*(?:6|vi))?\b|grand\s+theft\s+auto", re.IGNORECASE)
_LIVE = ("is_live", "is_upcoming", "post_live")    # direct en cours, à venir, ou pas encore traité par YouTube


def gta_title(title: str | None, exclude: list[str] = ()) -> bool:
    """Titre d'une vidéo de GTA (« GTA », « GTA 6 », « GTA VI », « Grand Theft Auto ») sans aucun des morceaux
    `exclude` (casse ignorée : « rob run », autre jeu comparé à GTA dans le titre)."""
    low = (title or "").casefold()
    return bool(_GTA.search(low)) and not any(x.casefold() in low for x in exclude)


def youtube_uploads(channel_url: str, n: int = YOUTUBE_UPLOADS) -> list[dict]:
    """Dernières vidéos d'une chaîne YouTube, sans les lire une à une (extraction « à plat » : ni date ni chapitres)."""
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
            "playlistend": n, "allowed_extractors": ALLOWED_EXTRACTORS, **youtube_auth.channel_opts()}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(channel_url, download=False)
    return [e for e in list(info.get("entries") or [])[:n] if e and e.get("id")]


def _published(info: dict) -> datetime | None:
    ts = info.get("timestamp") or info.get("release_timestamp")
    if ts:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc)
    day = info.get("upload_date")
    return datetime.strptime(day, "%Y%m%d").replace(tzinfo=timezone.utc) if day else None


def youtube_span(chapters: list[dict] | None, duration_s: float, game: str) -> tuple[float, float]:
    """Plage d'une vidéo YouTube : le plus long chapitre de GTA ; sinon (chapitres sans nom de jeu) toute la vidéo."""
    blocks = [(float(c.get("start_time") or 0), min(float(c.get("end_time") or duration_s), duration_s))
              for c in chapters or []
              if gta_title(c.get("title")) or (c.get("title") or "").casefold() == game.casefold()]
    blocks = [b for b in blocks if b[1] > b[0]]
    return max(blocks, key=lambda b: b[1] - b[0]) if blocks else (0.0, duration_s)


def game_span(chapters: list[dict] | None, category: str | None, duration_s: float, game: str) -> tuple[float, float] | None:
    """Plage de la rediffusion consacrée au jeu : le plus long chapitre du jeu ; sans chapitre, toute la rediffusion si
    la catégorie est le jeu ; sinon `None`."""
    if not chapters:
        return (0.0, duration_s) if category and category.casefold() == game.casefold() else None
    blocks = [(float(c.get("start_time") or 0), min(float(c.get("end_time") or duration_s), duration_s))
              for c in chapters if (c.get("title") or "").casefold() == game.casefold()]
    blocks = [b for b in blocks if b[1] > b[0]]
    return max(blocks, key=lambda b: b[1] - b[0]) if blocks else None


def _window_start(s: Session, run: AgentRun, cfg: AgentConfig, now: datetime) -> datetime:
    last = s.scalar(select(AgentRun).where(AgentRun.state == "done", AgentRun.id != run.id)
                    .order_by(AgentRun.started_at.desc()))
    # 24 h de marge : une rediffusion en direct pendant la passe précédente (ignorée) reste éligible à la suivante ;
    # la déduplication par URL évite les doublons
    return last.started_at - timedelta(hours=24) if last else now - timedelta(days=cfg.first_window_days)


def _seen(s: Session, url: str) -> bool:
    return s.scalar(select(Video.id).where(Video.url == url, Video.agent_run_id.is_not(None)).limit(1)) is not None


def _twitch_candidates(streamer: Streamer, twitch: TwitchApi, probe: Callable[[str], dict], start_window: datetime,
                       game: str):
    """(url, lecture) des rediffusions Twitch de la fenêtre ; la lecture renvoie (titre, durée, plage) ou None."""
    for vod in sorted(twitch.archives(streamer.login, 20), key=lambda v: v.created_at, reverse=True):
        if vod.created_at < start_window:
            continue
        url = f"https://www.twitch.tv/videos/{vod.id}"
        yield url, lambda url=url, vod=vod: _twitch_info(url, vod, probe, game)


def _twitch_info(url, vod, probe, game):
    info = probe(url)
    if info.get("is_live"):
        return None
    duration = float(info.get("duration") or vod.duration_s)
    span = game_span(info.get("chapters"), (info.get("categories") or [None])[0], duration, game)
    return (vod.title, duration, span) if span else None


def _youtube_candidates(streamer: Streamer, uploads: Callable[[str], list[dict]], probe: Callable[[str], dict],
                        start_window: datetime, cfg: AgentConfig):
    """Vidéos de GTA de la chaîne YouTube ; la date (absente de la liste à plat) vient de la lecture complète."""
    for entry in uploads(streamer.youtube):
        if not gta_title(entry.get("title"), cfg.exclude_titles) or entry.get("live_status") in _LIVE:
            continue
        url = f"https://www.youtube.com/watch?v={entry['id']}"
        yield url, lambda url=url, entry=entry: _youtube_info(url, entry, probe, start_window, cfg)


def _youtube_info(url, entry, probe, start_window, cfg):
    info = probe(url)
    title = info.get("title") or entry.get("title")
    if info.get("is_live") or info.get("live_status") in _LIVE or not gta_title(title, cfg.exclude_titles):
        return None
    at = _published(info)
    duration = float(info.get("duration") or entry.get("duration") or 0)
    if at is None or at < start_window or duration <= 0:
        return None
    return title, duration, youtube_span(info.get("chapters"), duration, cfg.game)


def discover(s: Session, run: AgentRun, cfg: AgentConfig, twitch: TwitchApi, probe: Callable[[str], dict],
             now: datetime, uploads: Callable[[str], list[dict]] | None = None) -> list[Video]:
    """Crée les vidéos de la passe (les plus récentes de la fenêtre, `vods_per_streamer` par chaîne) ; ne valide pas.
    Une erreur sur une chaîne ou une rediffusion est journalisée et comptée (`run.summary["discover_errors"]`).
    `uploads` : liste à plat d'une chaîne YouTube (`youtube_uploads` par défaut)."""
    owner = s.scalar(select(AppUser).where(AppUser.email == cfg.owner_email))
    profile = s.scalar(select(Profile).where(Profile.name == "twitch"))
    if owner is None:
        raise AgentConfigError(f"compte propriétaire introuvable : {cfg.owner_email}")
    if profile is None:
        raise AgentConfigError("profil « twitch » introuvable")
    uploads = uploads or youtube_uploads
    start_window = _window_start(s, run, cfg, now)
    errors, out = 0, []
    for streamer in cfg.streamers:
        if streamer.youtube:     # chaîne de rediffusions YouTube : Twitch ignoré (rediffs réservées aux abonnés)
            candidates = _youtube_candidates(streamer, uploads, probe, start_window, cfg)
        else:
            candidates = _twitch_candidates(streamer, twitch, probe, start_window, cfg.game)
        kept = 0
        try:
            for url, read in candidates:
                if kept >= cfg.vods_per_streamer:
                    break
                if _seen(s, url):
                    continue
                try:
                    found = read()
                except Exception:
                    log.exception("agent : %s illisible", url)
                    errors += 1
                    continue
                if found is None:
                    continue
                title, duration, span = found
                if span[1] - span[0] < cfg.min_span_s:
                    continue
                partial = span[0] > 0 or span[1] < duration
                try:
                    with s.begin_nested():     # un échec (solde, base) n'abandonne pas la passe
                        video = create_video(s, owner, profile, source={"url": url}, title=title,
                                             channel=streamer.login, duration=duration,
                                             range_start=span[0] if partial else None,
                                             range_end=span[1] if partial else None, url=url, kind="gaming")
                        video.agent_run_id, video.language = run.id, streamer.lang
                except Exception:    # dont credits.InsufficientCredits
                    log.exception("agent : %s non créée", url)
                    errors += 1
                    continue
                out.append(video)
                kept += 1
        except Exception:    # liste de la chaîne illisible (Twitch ou YouTube)
            log.exception("agent : rediffusions de %s illisibles", streamer.login)
            errors += 1
    if errors:
        run.summary = {**(run.summary or {}), "discover_errors": errors}
    return out
