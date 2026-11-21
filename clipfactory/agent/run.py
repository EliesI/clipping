"""Passe de l'agent du compte Clipy.fr : lancement (découverte des rediffusions), avancement (choix des moments,
attente des tâches, échéance), puis programmation et récapitulatif (clipfactory/agent/schedule.py). Boucle du
worker-io : `loop`."""
import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import pilotage
from clipfactory.alerts import admin_alert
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
STALE = timedelta(hours=50)      # passe tous les 2 jours : au-delà, le planificateur du PC n'a rien lancé
START_LOCK = 724_310_001         # verrou consultatif de `start` : deux lancements simultanés ne font qu'une passe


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
    (qui alerte : aucun clip). Un second lancement simultané attend le premier, puis AgentBusy."""
    s.execute(select(func.pg_advisory_xact_lock(START_LOCK)))      # rendu au commit (ou à l'annulation)
    if s.scalar(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).limit(1)) is not None:
        raise AgentBusy("une passe de l'agent est déjà en cours")
    cfg = cfg or config.load()
    if twitch is None:
        from clipfactory.moments.twitch_api import TwitchApi
        from clipfactory.settings import get_settings
        st = get_settings()
        twitch = TwitchApi(st.twitch_client_id, st.twitch_client_secret)
    if probe is None:
        from clipfactory.api import videos

        def probe(url: str) -> dict:     # cookies Twitch du propriétaire : rediffs réservées aux abonnés
            return videos.probe_url(url, twitch_auth=True)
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


def _lock(s: Session, run_id: int, states=ACTIVE) -> AgentRun | None:
    """Passe verrouillée jusqu'au prochain commit ; None si un autre worker-io la tient (ou si elle a changé d'état) :
    deux répliques (pendant un déploiement) n'agissent jamais en même temps sur une passe."""
    return s.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.state.in_(states))
                    .with_for_update(skip_locked=True).execution_options(populate_existing=True))


def _analyze(s: Session, run_id: int, cfg: AgentConfig, now: datetime) -> AgentRun | None:
    """Choix des moments (un commit par rediffusion, passe reverrouillée à chaque fois), puis passage à la
    programmation si plus rien n'est ouvert ou à l'échéance. Renvoie la passe toujours verrouillée, ou None si un autre
    worker l'a prise entre deux rediffusions."""
    owner = s.scalar(select(AppUser).where(AppUser.email == cfg.owner_email))
    if owner is None:
        raise AgentConfigError(f"compte propriétaire introuvable : {cfg.owner_email}")
    owner_id = owner.id
    vids = s.scalars(select(Video.id).where(Video.agent_run_id == run_id, Video.passage.is_(False),
                                            Video.state == VideoState.CHOOSING).order_by(Video.id)).all()
    for vid in vids:
        if _lock(s, run_id, ("analyzing",)) is None:
            return None
        video, owner = s.get(Video, vid), s.get(AppUser, owner_id)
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
                if e.status == 409:                  # déjà choisie ailleurs : rien à écrire
                    continue
                if _lock(s, run_id, ("analyzing",)) is None:
                    return None
                video = s.get(Video, vid)
                video.state, video.error = VideoState.FAILED, f"choix des moments refusé : {e.code}"
        s.commit()                                   # une rediffusion à la fois : un échec suivant ne défait rien
    run = _lock(s, run_id, ("analyzing",))
    if run is None:
        return None
    if now >= run.deadline_at:
        closed = close_open_tasks(s, run, now, DEADLINE_ERROR)
        if closed:
            run.summary = {**(run.summary or {}), "closed_tasks": closed}
        run.state = "scheduling"
    elif s.scalar(_open_tasks(run).limit(1)) is None:
        run.state = "scheduling"
    return run


def _fail(s: Session, run_id: int, error: str, now: datetime) -> None:
    run = _lock(s, run_id)
    if run is None:
        return
    run.state, run.error, run.finished_at = "failed", error, now
    close_open_tasks(s, run, now, FAILED_ERROR)      # rien d'ouvert ne doit survivre à la passe
    pilotage.notify(s, f"🤖❌ Agent Clipy : passe {run_id} en échec — {error[:300]}")
    s.commit()


def _retry_later(s: Session, run_id: int, error: str, now: datetime) -> None:
    """Erreur avant l'échéance : notée dans le résumé, la passe est retentée au prochain tour."""
    run = _lock(s, run_id)
    if run is None:
        return
    run.summary = {**(run.summary or {}), "last_error": error, "last_error_at": now.isoformat()}
    s.commit()


def _advance(s: Session, run_id: int, cfg: AgentConfig, now: datetime) -> None:
    run = _lock(s, run_id)
    if run is None:                                  # tenue par un autre worker-io
        s.rollback()
        return
    if run.state == "analyzing":
        s.commit()                                   # _analyze reverrouille rediffusion par rediffusion
        run = _analyze(s, run_id, cfg, now)
        if run is None:
            s.rollback()
            return
    if run.state == "scheduling":
        s.commit()                                   # `scheduling` acquis : une erreur passagère n'y revient pas
        run = _lock(s, run_id, ("scheduling",))
        if run is None:
            s.rollback()
            return
        schedule.schedule(s, run, cfg, now)          # sans commit : la passe reste verrouillée jusqu'au bout
    s.commit()


def tick(s: Session, now: datetime, *, cfg: AgentConfig | None = None) -> None:
    """Fait avancer chaque passe active. Une erreur avant l'échéance (ou passagère pendant la programmation, assez tôt
    avant le premier créneau) est notée et retentée au tour suivant ; sinon, à partir de l'échéance, la passe passe en
    `failed` (tâches closes, alerte). Les autres passes ne sont pas touchées."""
    ids = s.scalars(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).order_by(AgentRun.id)).all()
    s.commit()
    for run_id in ids:
        try:
            cfg = cfg or config.load()
            _advance(s, run_id, cfg, now)
        except schedule.RetrySchedule as e:          # passagère, assez tôt avant le premier créneau
            log.warning("agent : passe %s, programmation retentée : %s", run_id, e)
            s.rollback()
            try:
                _retry_later(s, run_id, str(e)[:4000], now)
            except Exception:
                log.exception("agent : erreur de la passe %s non enregistrée", run_id)
                s.rollback()
        except Exception as e:
            log.exception("agent : passe %s", run_id)
            s.rollback()
            error = (str(e) or repr(e))[:4000]
            try:
                deadline = s.scalar(select(AgentRun.deadline_at).where(AgentRun.id == run_id))
                (_fail if now >= deadline else _retry_later)(s, run_id, error, now)
            except Exception:
                log.exception("agent : erreur de la passe %s non enregistrée", run_id)
                s.rollback()


def check_stale(s: Session, now: datetime, alerted: int | None = None) -> int | None:
    """Aucune passe lancée depuis plus de 50 h (jamais avant la toute première) : panne côté PC (planificateur, SSH,
    worker). Une alerte par dernière passe : renvoie l'id de la passe déjà signalée, à repasser à l'appel suivant."""
    last = s.execute(select(AgentRun.id, AgentRun.started_at).order_by(AgentRun.started_at.desc()).limit(1)).first()
    if last is None or now - last.started_at <= STALE or last.id == alerted:
        return alerted
    hours = int((now - last.started_at).total_seconds() // 3600)
    admin_alert(s, "agent_stale", f"Aucune passe de l'agent lancée depuis {hours} h (dernière : passe {last.id}). "
                                  "Vérifier sur le PC le planificateur Windows et scripts/agent-nuit.sh (docs/agent.md).")
    s.commit()
    return last.id


def loop(sf: sessionmaker[Session], interval_s: float = 300) -> None:
    """Boucle du worker-io : avancement des passes toutes les `interval_s` secondes, alerte si plus aucune passe."""
    alerted = None
    while not STOP.is_set():
        try:
            with sf() as s:
                tick(s, utcnow())
                alerted = check_stale(s, utcnow(), alerted)
        except Exception:
            log.exception("agent du compte Clipy")
        STOP.wait(interval_s)
