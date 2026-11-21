"""Passe de l'agent du compte Clipy.fr : lancement (découverte des rediffusions), avancement (choix des moments,
attente des tâches, échéance), puis programmation et récapitulatif (clipfactory/agent/schedule.py). Boucle du
worker-io : `loop`."""
import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import pilotage
from clipfactory.agent import config, schedule
from clipfactory.agent.config import AgentConfig, AgentConfigError
from clipfactory.agent.discover import discover
from clipfactory.agent.select import pick_moments
from clipfactory.db.models import (OPEN_TASK_STATES, AgentRun, AppUser, Clip, Moment, Task, TaskState, Video,
                                   VideoState)
from clipfactory.moments_choice import ChoiceError, choose
from clipfactory.queue import utcnow
from clipfactory.shutdown import STOP

log = logging.getLogger("clipfactory.agent")
ACTIVE = ("analyzing", "scheduling")
DEADLINE_ERROR = "échéance de la passe"
FAILED_ERROR = "passe de l'agent en échec"


class AgentBusy(Exception):
    """Une passe est déjà en cours (analyse ou programmation)."""


def next_deadline(now: datetime, cfg: AgentConfig) -> datetime:
    """Prochaine heure d'échéance (`cfg.deadline`, heure locale) après `now`, en UTC."""
    zone, h = ZoneInfo(cfg.timezone), time.fromisoformat(cfg.deadline)
    local = now.astimezone(zone)
    at = datetime.combine(local.date(), h, tzinfo=zone)
    if at <= local:
        at = datetime.combine(local.date() + timedelta(days=1), h, tzinfo=zone)
    return at.astimezone(timezone.utc)


def start(s: Session, now: datetime, *, dry_run: bool = False, cfg: AgentConfig | None = None, twitch=None,
          probe: Callable[[str], dict] | None = None) -> AgentRun:
    """Nouvelle passe : découverte des rediffusions, validée. Sans rediffusion, elle passe droit à la programmation
    (qui alerte : aucun clip)."""
    if s.scalar(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).limit(1)) is not None:
        raise AgentBusy("une passe de l'agent est déjà en cours")
    cfg = cfg or config.load()
    if twitch is None:
        from clipfactory.moments.twitch_api import TwitchApi
        from clipfactory.settings import get_settings
        st = get_settings()
        twitch = TwitchApi(st.twitch_client_id, st.twitch_client_secret)
    if probe is None:
        from clipfactory.api.videos import probe_url as probe
    run = AgentRun(started_at=now, deadline_at=next_deadline(now, cfg), dry_run=dry_run, summary={})
    s.add(run)
    s.flush()
    videos = discover(s, run, cfg, twitch, probe, now)
    vods = {st.login: sum(1 for v in videos if (v.channel or "").casefold() == st.login.casefold())
            for st in cfg.streamers}
    run.summary = {**(run.summary or {}), "vods": vods}
    if not videos:
        run.state = "scheduling"
    s.commit()
    log.info("agent : passe %s lancée, %d rediffusion(s)", run.id, len(videos))
    return run


def _run_videos(run: AgentRun):
    return select(Video.id).where(Video.agent_run_id == run.id)


def _open_tasks(run: AgentRun):
    vids = _run_videos(run)
    clips = select(Clip.id).where(Clip.video_id.in_(vids))
    return select(Task).where(Task.state.in_(OPEN_TASK_STATES), or_(Task.video_id.in_(vids), Task.clip_id.in_(clips)))


def close_open_tasks(s: Session, run: AgentRun, now: datetime, reason: str) -> int:
    """Tâches encore ouvertes de la passe : échec définitif (comme une tâche abandonnée), leurs vidéos en échec.
    Un worker qui finirait l'une d'elles perd son bail et n'écrit rien (queue.lock_if_owned)."""
    tasks = s.scalars(_open_tasks(run).order_by(Task.id).with_for_update()).all()
    video_ids = set()
    for task in tasks:
        task.state, task.error, task.finished_at = TaskState.FAILED.value, reason, now
        task.lease_until, task.progress = None, None
        video_ids.add(task.video_id if task.video_id is not None else s.get(Clip, task.clip_id).video_id)
    for video in s.scalars(select(Video).where(Video.id.in_(video_ids))):
        if video.state not in (VideoState.DONE, VideoState.NO_CLIPS, VideoState.DUPLICATE):
            video.state, video.error = VideoState.FAILED, reason
    return len(tasks)


def _analyze(s: Session, run: AgentRun, cfg: AgentConfig, now: datetime) -> None:
    owner = s.scalar(select(AppUser).where(AppUser.email == cfg.owner_email))
    if owner is None:
        raise AgentConfigError(f"compte propriétaire introuvable : {cfg.owner_email}")
    run_id = run.id
    parents = s.scalars(select(Video).where(Video.agent_run_id == run_id, Video.passage.is_(False),
                                            Video.state == VideoState.CHOOSING).order_by(Video.id)).all()
    for video in parents:
        vid = video.id
        proposals = s.scalars(select(Moment).where(Moment.video_id == vid, Moment.proposal.is_(True))).all()
        span = (video.range_start_s or 0.0, video.range_end_s or video.duration_s or float("inf"))
        ids = pick_moments(proposals, span, cfg.moments_per_vod)
        if not ids:
            video.state = VideoState.DONE            # rien dans le passage du jeu : pas de passage
        else:
            try:
                choose(s, video, owner, ids)
            except ChoiceError as e:                 # 402 : choose a déjà annulé la transaction
                s.rollback()
                video = s.get(Video, vid)
                video.state, video.error = VideoState.FAILED, f"choix des moments refusé : {e.code}"
        s.commit()                                   # une rediffusion à la fois : un échec suivant ne défait rien
        owner = s.get(AppUser, owner.id)
    run = s.get(AgentRun, run_id)
    if now >= run.deadline_at:
        closed = close_open_tasks(s, run, now, DEADLINE_ERROR)
        if closed:
            run.summary = {**(run.summary or {}), "closed_tasks": closed}
        run.state = "scheduling"
    elif s.scalar(_open_tasks(run).limit(1)) is None:
        run.state = "scheduling"


def _fail(s: Session, run_id: int, error: Exception, now: datetime) -> None:
    run = s.get(AgentRun, run_id)
    run.state, run.error, run.finished_at = "failed", (str(error) or repr(error))[:4000], now
    close_open_tasks(s, run, now, FAILED_ERROR)      # rien d'ouvert ne doit survivre à la passe
    pilotage.notify(s, f"🤖❌ Agent Clipy : passe {run_id} en échec — {run.error[:300]}")
    s.commit()


def tick(s: Session, now: datetime, *, cfg: AgentConfig | None = None) -> None:
    """Fait avancer chaque passe active ; une passe en erreur passe en `failed` sans toucher aux autres."""
    ids = s.scalars(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).order_by(AgentRun.id)).all()
    s.commit()
    for run_id in ids:
        try:
            cfg = cfg or config.load()
            run = s.get(AgentRun, run_id, populate_existing=True)
            if run.state == "analyzing":
                _analyze(s, run, cfg, now)
                run = s.get(AgentRun, run_id)
            if run.state == "scheduling":
                schedule.schedule(s, run, cfg, now)
            s.commit()
        except Exception as e:
            log.exception("agent : passe %s", run_id)
            s.rollback()
            try:
                _fail(s, run_id, e, now)
            except Exception:
                log.exception("agent : échec de la passe %s non enregistré", run_id)
                s.rollback()


def loop(sf: sessionmaker[Session], interval_s: float = 300) -> None:
    """Boucle du worker-io : avancement des passes toutes les `interval_s` secondes."""
    while not STOP.is_set():
        try:
            with sf() as s:
                tick(s, utcnow())
        except Exception:
            log.exception("agent du compte Clipy")
        STOP.wait(interval_s)
