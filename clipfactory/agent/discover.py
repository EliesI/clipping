"""Découverte des rediffusions du jeu suivi : une vidéo par rediffusion retenue, bornée au passage consacré au jeu."""
import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.agent.config import AgentConfig, AgentConfigError
from clipfactory.api.videos import create_video
from clipfactory.db.models import AgentRun, AppUser, Profile, Video
from clipfactory.moments.twitch_api import TwitchApi

log = logging.getLogger(__name__)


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


def discover(s: Session, run: AgentRun, cfg: AgentConfig, twitch: TwitchApi, probe: Callable[[str], dict],
             now: datetime) -> list[Video]:
    """Crée les vidéos de la passe (les plus récentes de la fenêtre, `vods_per_streamer` par chaîne) ; ne valide pas.
    Une erreur sur une chaîne ou une rediffusion est journalisée et comptée (`run.summary["discover_errors"]`)."""
    owner = s.scalar(select(AppUser).where(AppUser.email == cfg.owner_email))
    profile = s.scalar(select(Profile).where(Profile.name == "twitch"))
    if owner is None:
        raise AgentConfigError(f"compte propriétaire introuvable : {cfg.owner_email}")
    if profile is None:
        raise AgentConfigError("profil « twitch » introuvable")
    start_window = _window_start(s, run, cfg, now)
    errors, out = 0, []
    for streamer in cfg.streamers:
        try:
            vods = twitch.archives(streamer.login, 20)
        except Exception:
            log.exception("agent : rediffusions de %s illisibles", streamer.login)
            errors += 1
            continue
        kept = 0
        for vod in sorted(vods, key=lambda v: v.created_at, reverse=True):
            if kept >= cfg.vods_per_streamer:
                break
            if vod.created_at < start_window:
                continue
            url = f"https://www.twitch.tv/videos/{vod.id}"
            if s.scalar(select(Video.id).where(Video.url == url, Video.agent_run_id.is_not(None)).limit(1)):
                continue
            try:
                info = probe(url)
            except Exception:
                log.exception("agent : %s illisible", url)
                errors += 1
                continue
            if info.get("is_live"):
                continue
            duration = float(info.get("duration") or vod.duration_s)
            span = game_span(info.get("chapters"), (info.get("categories") or [None])[0], duration, cfg.game)
            if span is None:
                continue
            if span[1] - span[0] < cfg.min_span_s:
                continue
            partial = span[0] > 0 or span[1] < duration
            try:
                with s.begin_nested():     # un échec (solde, base) n'abandonne pas la passe
                    video = create_video(s, owner, profile, source={"url": url}, title=vod.title,
                                         channel=vod.login, duration=duration,
                                         range_start=span[0] if partial else None,
                                         range_end=span[1] if partial else None, url=url, kind="gaming")
                    video.agent_run_id, video.language = run.id, streamer.lang
            except Exception:    # dont credits.InsufficientCredits
                log.exception("agent : %s non créée", url)
                errors += 1
                continue
            out.append(video)
            kept += 1
    if errors:
        run.summary = {**(run.summary or {}), "discover_errors": errors}
    return out
