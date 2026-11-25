"""Découverte des rediffusions du jeu suivi : une rediffusion suivie (`AgentVod`) par rediffusion retenue, bornée au
passage consacré au jeu, analysée ensuite par tranches (clipfactory/agent/run.py). Source : les rediffusions Twitch du
streamer, ou sa chaîne YouTube de rediffusions (`Streamer.youtube`) : liste à plat de la chaîne par yt-dlp (le VPS y
a accès sans proxy), date, durée et direct par l'API officielle (CF_YOUTUBE_API_KEY)."""
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta

import yt_dlp
from sqlalchemy import exists, select
from sqlalchemy.orm import Session, aliased

from clipfactory.agent.config import AgentConfig, Streamer
from clipfactory.db.models import AgentRun, AgentVod, Video, VideoState
from clipfactory.moments.twitch_api import TwitchApi
from clipfactory.pipeline.ingest import ALLOWED_EXTRACTORS

log = logging.getLogger(__name__)
YOUTUBE_UPLOADS = 15                    # dernières vidéos lues sur l'onglet « Vidéos » d'une chaîne
_GTA = re.compile(r"\bgta(?:\s*(?:6|vi))?\b|grand\s+theft\s+auto", re.IGNORECASE)
_LIVE = ("is_live", "is_upcoming", "post_live")    # direct en cours, à venir, ou pas encore traité par YouTube
YoutubeDetails = Callable[[list[str]], dict[str, dict]]   # identifiants → fiches de l'API YouTube (videos.list)


def gta_title(title: str | None, exclude: list[str] = ()) -> bool:
    """Titre d'une vidéo de GTA (« GTA », « GTA 6 », « GTA VI », « Grand Theft Auto ») sans aucun des morceaux
    `exclude` (casse ignorée : « rob run », autre jeu comparé à GTA dans le titre)."""
    low = (title or "").casefold()
    return bool(_GTA.search(low)) and not any(x.casefold() in low for x in exclude)


def youtube_uploads(channel_url: str, n: int = YOUTUBE_UPLOADS) -> list[dict]:
    """Dernières vidéos d'une chaîne YouTube, sans les lire une à une (extraction « à plat » : ni date ni chapitres)."""
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist",
            "playlistend": n, "allowed_extractors": ALLOWED_EXTRACTORS}     # ni cookies ni proxy : inutiles ici
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(channel_url, download=False)
    return [e for e in list(info.get("entries") or [])[:n] if e and e.get("id")]


def youtube_api_details(key: str) -> YoutubeDetails:
    """Lecture des fiches par l'API officielle (une requête par chaîne, 1 unité de quota)."""
    from clipfactory.api.videos import youtube_api_items

    def details(ids: list[str]) -> dict[str, dict]:
        return {item["id"]: item for item in youtube_api_items(ids, key) if item.get("id")} if ids else {}
    return details


def _api_published(snippet: dict) -> datetime | None:
    raw = snippet.get("publishedAt")
    return datetime.fromisoformat(raw.replace("Z", "+00:00")) if raw else None


def game_span(chapters: list[dict] | None, category: str | None, duration_s: float, game: str) -> tuple[float, float] | None:
    """Plage de la rediffusion consacrée au jeu : le plus long chapitre du jeu ; sans chapitre, toute la rediffusion si
    la catégorie est le jeu ; sinon `None`."""
    if not chapters:
        return (0.0, duration_s) if category and category.casefold() == game.casefold() else None
    blocks = [(float(c.get("start_time") or 0), min(float(c.get("end_time") or duration_s), duration_s))
              for c in chapters if (c.get("title") or "").casefold() == game.casefold()]
    blocks = [b for b in blocks if b[1] > b[0]]
    return max(blocks, key=lambda b: b[1] - b[0]) if blocks else None


def _window_start(cfg: AgentConfig, now: datetime) -> datetime:
    """Rediffusions des `max_vod_age_days` derniers jours : les curseurs (agent_vod) évitent de refaire le travail, et
    une passe finie sans rien analyser ne cache plus rien à la suivante."""
    return now - timedelta(days=cfg.max_vod_age_days)


def _seen(s: Session, url: str) -> bool:
    """Rediffusion déjà suivie, ou analysée d'un bloc par une passe d'avant les tranches qui en a vraiment tiré des
    passages. Les anciennes en échec (échéance, jamais analysées) sont redécouvertes et reprises par tranches."""
    if s.scalar(select(AgentVod.id).where(AgentVod.url == url)) is not None:
        return True
    old = aliased(Video)
    return s.scalar(select(old.id).where(old.url == url, old.agent_run_id.is_not(None), old.passage.is_(False),
                                         old.state == VideoState.DONE,
                                         exists().where(Video.parent_id == old.id, Video.passage.is_(True)))
                    .limit(1)) is not None


def _twitch_candidates(streamer: Streamer, twitch: TwitchApi, probe: Callable[[str], dict], start_window: datetime,
                       game: str):
    """(url, lecture) des rediffusions Twitch de la fenêtre ; la lecture renvoie (titre, durée, plage, date) ou None."""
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
    return (vod.title, duration, span, vod.created_at) if span else None


def _youtube_candidates(streamer: Streamer, uploads: Callable[[str], list[dict]], details: YoutubeDetails,
                        start_window: datetime, cfg: AgentConfig):
    """Vidéos de GTA de la chaîne YouTube ; date, durée et direct (absents de la liste à plat) viennent de l'API,
    en une requête pour toute la chaîne."""
    entries = [e for e in uploads(streamer.youtube)
               if gta_title(e.get("title"), cfg.exclude_titles) and e.get("live_status") not in _LIVE]
    found = details([e["id"] for e in entries])
    for entry in entries:
        url = f"https://www.youtube.com/watch?v={entry['id']}"
        yield url, lambda entry=entry: _youtube_info(entry, found.get(entry["id"]), start_window, cfg)


def _youtube_info(entry, item, start_window, cfg):
    """(titre, durée, plage, date) d'une vidéo d'après sa fiche ; None si absente (privée, supprimée), en direct ou à
    venir, hors fenêtre ou sans durée. Toute la vidéo est analysée (pas de chapitres)."""
    from clipfactory.api.videos import iso_duration_s
    if item is None:
        return None
    snippet = item.get("snippet") or {}
    title = snippet.get("title") or entry.get("title")
    if snippet.get("liveBroadcastContent") in ("live", "upcoming") or not gta_title(title, cfg.exclude_titles):
        return None
    at = _api_published(snippet)
    duration = float(iso_duration_s((item.get("contentDetails") or {}).get("duration")))
    if at is None or at < start_window or duration <= 0:
        return None
    return title, duration, (0.0, duration), at


def discover(s: Session, run: AgentRun, cfg: AgentConfig, twitch: TwitchApi, probe: Callable[[str], dict],
             now: datetime, uploads: Callable[[str], list[dict]] | None = None,
             youtube: YoutubeDetails | None = None) -> list[AgentVod]:
    """Ajoute les nouvelles rediffusions à suivre (les plus récentes de la fenêtre, `vods_per_streamer` par chaîne),
    curseur au début du passage du jeu ; ne valide pas. Une erreur sur une chaîne ou une rediffusion est journalisée et
    comptée (`run.summary["discover_errors"]`). `uploads` : liste à plat d'une chaîne YouTube (`youtube_uploads`) ;
    `youtube` : fiches de l'API YouTube (sans clé CF_YOUTUBE_API_KEY, les chaînes YouTube sont sautées, en erreur)."""
    uploads = uploads or youtube_uploads
    if youtube is None:
        from clipfactory.settings import get_settings
        key = get_settings().youtube_api_key
        youtube = youtube_api_details(key) if key else None
    start_window = _window_start(cfg, now)
    errors, out = 0, []
    for streamer in cfg.streamers:
        if streamer.youtube:     # chaîne de rediffusions YouTube : Twitch ignoré (rediffs réservées aux abonnés)
            if youtube is None:
                log.error("agent : CF_YOUTUBE_API_KEY absente, chaîne YouTube de %s sautée", streamer.login)
                errors += 1
                continue
            candidates = _youtube_candidates(streamer, uploads, youtube, start_window, cfg)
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
                title, duration, span, published = found
                if span[1] - span[0] < cfg.min_span_s:
                    continue
                try:
                    with s.begin_nested():     # un échec (base) n'abandonne pas la passe
                        vod = AgentVod(url=url, streamer=streamer.login, lang=streamer.lang, title=title,
                                       duration_s=duration, published_at=published, span_start_s=span[0],
                                       span_end_s=span[1], cursor_s=span[0])
                        s.add(vod)
                except Exception:
                    log.exception("agent : %s non ajoutée", url)
                    errors += 1
                    continue
                out.append(vod)
                kept += 1
        except Exception:    # liste de la chaîne illisible (Twitch ou YouTube)
            log.exception("agent : rediffusions de %s illisibles", streamer.login)
            errors += 1
    if errors:
        run.summary = {**(run.summary or {}), "discover_errors": errors}
    return out
