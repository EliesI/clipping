"""Passe de l'agent du compte Clipy.fr : lancement (découverte des rediffusions), puis jusqu'à l'échéance analyse des
rediffusions par tranches (`AgentVod.cursor_s`, repris d'une passe à l'autre), tous les moments proposés montés, et
récapitulatif Telegram (clipfactory/agent/recap.py). Aucune publication : l'utilisateur trie et programme lui-même.
Boucle du worker-io : `loop`."""
import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import pilotage
from clipfactory.alerts import admin_alert
from clipfactory.agent import config, recap
from clipfactory.agent.config import AgentConfig, AgentConfigError
from clipfactory.agent.discover import discover
from clipfactory.agent.select import chunk, next_cursor, pick_moments
from clipfactory.api.videos import create_video
from clipfactory.db.models import (OPEN_TASK_STATES, AgentRun, AgentVod, AppUser, Clip, Moment, Profile, Task,
                                   TaskState, Video, VideoState)
from clipfactory.moments_choice import ChoiceError, choose
from clipfactory.queue import utcnow
from clipfactory.shutdown import STOP

log = logging.getLogger("clipfactory.agent")
ACTIVE = ("analyzing", "scheduling")   # `scheduling` : passe d'avant les tranches, finie au tour suivant
DEADLINE_ERROR = "échéance de la passe"
FAILED_ERROR = "passe de l'agent en échec"
STALE = timedelta(hours=50)      # passe tous les 2 jours : au-delà, le planificateur du PC n'a rien lancé
START_LOCK = 724_310_001         # verrou consultatif de `start` : deux lancements simultanés ne font qu'une passe
MAX_FAILURES = 3                 # échecs de suite d'une même tranche : elle est sautée (curseur avancé)


class AgentBusy(Exception):
    """Une passe est déjà en cours."""


def next_deadline(now: datetime, cfg: AgentConfig) -> datetime:
    """Prochaine heure d'échéance (`cfg.deadline`, heure locale) au moins `cfg.min_pass_hours` après `now`, en UTC :
    lancée à 01:00, 11:00 le jour même ; à 09:14, 11:00 le lendemain."""
    zone, h = ZoneInfo(cfg.timezone), time.fromisoformat(cfg.deadline)
    earliest = now + timedelta(hours=cfg.min_pass_hours)
    day = now.astimezone(zone).date()
    while (at := datetime.combine(day, h, tzinfo=zone)) < earliest:
        day += timedelta(days=1)
    return at.astimezone(timezone.utc)


def _owner_profile(s: Session, cfg: AgentConfig) -> tuple[AppUser, Profile]:
    owner = s.scalar(select(AppUser).where(AppUser.email == cfg.owner_email))
    if owner is None:
        raise AgentConfigError(f"compte propriétaire introuvable : {cfg.owner_email}")
    profile = s.scalar(select(Profile).where(Profile.name == "twitch"))
    if profile is None:
        raise AgentConfigError("profil « twitch » introuvable")
    return owner, profile


def start(s: Session, now: datetime, *, cfg: AgentConfig | None = None, twitch=None,
          probe: Callable[[str], dict] | None = None) -> AgentRun:
    """Nouvelle passe : découverte des nouvelles rediffusions, premières tranches lancées, validée. Sans rien à
    analyser, elle finit aussitôt (récapitulatif). Un second lancement simultané attend le premier, puis AgentBusy."""
    s.execute(select(func.pg_advisory_xact_lock(START_LOCK)))      # rendu au commit (ou à l'annulation)
    if s.scalar(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).limit(1)) is not None:
        raise AgentBusy("une passe de l'agent est déjà en cours")
    cfg = cfg or config.load()
    _owner_profile(s, cfg)
    if twitch is None:
        from clipfactory.moments.twitch_api import TwitchApi
        from clipfactory.settings import get_settings
        st = get_settings()
        twitch = TwitchApi(st.twitch_client_id, st.twitch_client_secret)
    if probe is None:
        from clipfactory.api import videos

        def probe(url: str) -> dict:     # cookies Twitch du propriétaire : rediffs réservées aux abonnés
            return videos.probe_url(url, twitch_auth=True)
    run = AgentRun(started_at=now, deadline_at=next_deadline(now, cfg), summary={})
    s.add(run)
    s.flush()
    # aucune passe active : une tranche encore notée en cours date d'une passe finie, elle sera refaite
    s.execute(update(AgentVod).where(AgentVod.chunk_video_id.is_not(None)).values(chunk_video_id=None))
    vods = discover(s, run, cfg, twitch, probe, now)
    run.summary = {**(run.summary or {}), "vods": {
        st.login: sum(1 for v in vods if v.streamer.casefold() == st.login.casefold()) for st in cfg.streamers}}
    if _fill(s, run, cfg) == 0:
        _finish(s, run, cfg, now)
    s.commit()
    log.info("agent : passe %s lancée, %d nouvelle(s) rediffusion(s)", run.id, len(vods))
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


def _release(s: Session, run: AgentRun) -> None:
    """Tranches en cours de la passe abandonnées sans avancer le curseur : refaites à la passe suivante."""
    s.execute(update(AgentVod).where(AgentVod.chunk_video_id.in_(_run_videos(run))).values(chunk_video_id=None)
              .execution_options(synchronize_session="fetch"))


def _lock(s: Session, run_id: int, states=ACTIVE) -> AgentRun | None:
    """Passe verrouillée jusqu'au prochain commit ; None si un autre worker-io la tient (ou si elle a changé d'état) :
    deux répliques (pendant un déploiement) n'agissent jamais en même temps sur une passe."""
    return s.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.state.in_(states))
                    .with_for_update(skip_locked=True).execution_options(populate_existing=True))


def _in_flight(s: Session) -> int:
    return s.scalar(select(func.count()).select_from(AgentVod).where(AgentVod.chunk_video_id.is_not(None)))


def _launch(s: Session, run: AgentRun, vod: AgentVod, cfg: AgentConfig, owner: AppUser, profile: Profile) -> bool:
    """Tranche suivante de la rediffusion : une vidéo de l'agent bornée à [curseur, curseur + tranche] (recherche des
    moments sur le PC). False (erreur comptée) si elle n'a pas pu être créée."""
    a, b = chunk(vod.cursor_s, vod.span_end_s, cfg.chunk_minutes * 60)
    whole = a <= 0 and b >= vod.duration_s
    try:
        with s.begin_nested():
            video = create_video(s, owner, profile, source={"url": vod.url}, title=vod.title, channel=vod.streamer,
                                 duration=vod.duration_s, range_start=None if whole else a,
                                 range_end=None if whole else b, url=vod.url, kind="gaming")
            video.agent_run_id, video.language = run.id, vod.lang
            vod.chunk_video_id = video.id
    except Exception:    # dont credits.InsufficientCredits
        log.exception("agent : tranche de %s non lancée", vod.url)
        run.summary = {**(run.summary or {}), "launch_errors": (run.summary or {}).get("launch_errors", 0) + 1}
        return False
    return True


def _fill(s: Session, run: AgentRun, cfg: AgentConfig) -> int:
    """Lance des tranches jusqu'à `parallel_chunks` en cours : tour à tour par streamer (après le dernier servi), la
    rediffusion la plus récente d'abord, une tranche à la fois par rediffusion. Renvoie le nombre de tranches en
    cours."""
    owner, profile = _owner_profile(s, cfg)
    busy = _in_flight(s)
    logins = [st.login for st in cfg.streamers]
    vods = s.scalars(select(AgentVod).where(AgentVod.done.is_(False), AgentVod.chunk_video_id.is_(None),
                                            AgentVod.streamer.in_(logins))
                     .order_by(AgentVod.published_at.desc().nulls_last(), AgentVod.id.desc())).all()
    queues = {login: [v for v in vods if v.streamer == login] for login in logins}
    last = (run.summary or {}).get("last_streamer")
    i = logins.index(last) + 1 if last in logins else 0
    order = logins[i:] + logins[:i]
    while busy < cfg.parallel_chunks and any(queues.values()):
        for login in order:
            if busy >= cfg.parallel_chunks:
                break
            if queues[login] and _launch(s, run, queues[login].pop(0), cfg, owner, profile):
                busy += 1
                run.summary = {**(run.summary or {}), "last_streamer": login}
    return busy


def _taken(s: Session, vod: AgentVod, video: Video) -> list[Moment]:
    """Moments déjà choisis dans les autres tranches de la rediffusion (chevauchement des tranches)."""
    return s.scalars(select(Moment).join(Video, Moment.video_id == Video.id)
                     .where(Video.url == vod.url, Video.agent_run_id.is_not(None), Video.passage.is_(False),
                            Video.id != video.id, Moment.proposal.is_(True), Moment.selected.is_(True))).all()


def _span(video: Video) -> tuple[float, float]:
    return video.range_start_s or 0.0, video.range_end_s or video.duration_s or float("inf")


def _done_chunk(s: Session, run: AgentRun, vod: AgentVod, video: Video, cfg: AgentConfig, moments: int,
                clips: int) -> None:
    """Tranche finie (recherche des moments terminée) : curseur avancé, statistiques, ligne Telegram."""
    a, b = _span(video)
    b = min(b, vod.span_end_s)
    vod.cursor_s = next_cursor(b, vod.span_end_s, cfg.chunk_overlap_minutes * 60)
    vod.done = vod.cursor_s >= vod.span_end_s
    vod.failures, vod.chunk_video_id = 0, None
    sm = dict(run.summary or {})
    per = dict(sm.get("streamers") or {})
    key = vod.streamer.casefold()
    st = dict(per.get(key) or {"chunks": 0, "seconds": 0.0, "vods_done": 0, "moments": 0, "launched": 0})
    st["chunks"] += 1
    st["seconds"] += b - a
    st["vods_done"] += int(vod.done)
    st["moments"] += moments
    st["launched"] += clips
    per[key] = st
    run.summary = {**sm, "streamers": per}
    pilotage.notify(s, recap.chunk_line(vod, a, b, moments, clips))


def _failed_chunk(run: AgentRun, vod: AgentVod, cfg: AgentConfig, video: Video) -> None:
    """Tranche en échec : refaite au tour suivant ; après `MAX_FAILURES` échecs de suite, sautée."""
    vod.chunk_video_id = None
    vod.failures += 1
    if vod.failures >= MAX_FAILURES:
        vod.cursor_s = next_cursor(min(_span(video)[1], vod.span_end_s), vod.span_end_s,
                                   cfg.chunk_overlap_minutes * 60)
        vod.done, vod.failures = vod.cursor_s >= vod.span_end_s, 0
        run.summary = {**(run.summary or {}), "skipped_chunks": (run.summary or {}).get("skipped_chunks", 0) + 1}


def _harvest(s: Session, run_id: int, cfg: AgentConfig) -> bool:
    """Tranches finies de la passe : tous les moments proposés choisis (sans doublon avec les tranches voisines),
    passages lancés, curseur avancé. Un commit par tranche, passe reverrouillée à chaque fois. False si un autre
    worker l'a prise entre deux tranches."""
    owner_id = _owner_profile(s, cfg)[0].id
    ids = s.scalars(select(AgentVod.id).join(Video, Video.id == AgentVod.chunk_video_id)
                    .where(Video.agent_run_id == run_id, Video.state != VideoState.PREANALYZING)
                    .order_by(AgentVod.id)).all()
    for vod_id in ids:
        run = _lock(s, run_id, ("analyzing",))
        if run is None:
            return False
        vod = s.get(AgentVod, vod_id, populate_existing=True)
        video = s.get(Video, vod.chunk_video_id) if vod.chunk_video_id else None
        if video is None or video.agent_run_id != run_id or video.state == VideoState.PREANALYZING:
            s.commit()
            continue
        if video.state == VideoState.FAILED:
            _failed_chunk(run, vod, cfg, video)
            s.commit()
            continue
        proposals = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True))).all()
        span = _span(video)
        moments = sum(1 for p in proposals if span[0] <= (p.start_s + p.end_s) / 2 <= span[1])
        clips = 0
        if video.state == VideoState.CHOOSING:
            picked = pick_moments(proposals, span, _taken(s, vod, video))
            if not picked:
                video.state = VideoState.DONE            # rien de nouveau dans la tranche : pas de passage
            else:
                try:
                    clips = len(choose(s, video, s.get(AppUser, owner_id), picked))
                except ChoiceError as e:                 # 402 : choose a déjà annulé la transaction
                    s.rollback()
                    if e.status == 409:                  # déjà choisie ailleurs : finie au tour suivant
                        continue
                    run = _lock(s, run_id, ("analyzing",))
                    if run is None:
                        return False
                    vod, video = s.get(AgentVod, vod_id), s.get(Video, video.id)
                    video.state, video.error = VideoState.FAILED, f"choix des moments refusé : {e.code}"
                    _failed_chunk(run, vod, cfg, video)
                    s.commit()
                    continue
        _done_chunk(s, run, vod, video, cfg, moments, clips)
        s.commit()                                       # une tranche à la fois : un échec suivant ne défait rien
    return True


def _finish(s: Session, run: AgentRun, cfg: AgentConfig, now: datetime) -> None:
    """Fin de la passe : clips prêts comptés, récapitulatif (envoyé au commit)."""
    run.summary = {**(run.summary or {}), "clips": recap.ready_clips(s, run), "remaining": recap.remaining(s)}
    run.state, run.finished_at = "done", now
    pilotage.notify(s, recap.recap(run, cfg))


def _advance(s: Session, run_id: int, cfg: AgentConfig, now: datetime) -> None:
    run = _lock(s, run_id)
    if run is None:                                  # tenue par un autre worker-io
        s.rollback()
        return
    if run.state == "analyzing" and now < run.deadline_at:
        s.commit()                                   # _harvest reverrouille tranche par tranche
        if not _harvest(s, run_id, cfg):
            s.rollback()
            return
        run = _lock(s, run_id)
        if run is None:
            s.rollback()
            return
    if now >= run.deadline_at or run.state == "scheduling":
        # la tranche en cours est perdue, son curseur n'avance pas : refaite à la passe suivante
        closed = close_open_tasks(s, run, now, DEADLINE_ERROR)
        if closed:
            run.summary = {**(run.summary or {}), "closed_tasks": closed}
        _release(s, run)
        _finish(s, run, cfg, now)
    elif _fill(s, run, cfg) == 0 and s.scalar(_open_tasks(run).limit(1)) is None:
        _finish(s, run, cfg, now)                    # plus rien à analyser ni à monter
    s.commit()


def _fail(s: Session, run_id: int, error: str, now: datetime) -> None:
    run = _lock(s, run_id)
    if run is None:
        return
    run.state, run.error, run.finished_at = "failed", error, now
    close_open_tasks(s, run, now, FAILED_ERROR)      # rien d'ouvert ne doit survivre à la passe
    _release(s, run)
    pilotage.notify(s, f"🤖❌ Agent Clipy : passe {run_id} en échec — {error[:300]}")
    s.commit()


def _retry_later(s: Session, run_id: int, error: str, now: datetime) -> None:
    """Erreur avant l'échéance : notée dans le résumé, la passe est retentée au prochain tour."""
    run = _lock(s, run_id)
    if run is None:
        return
    run.summary = {**(run.summary or {}), "last_error": error, "last_error_at": now.isoformat()}
    s.commit()


def tick(s: Session, now: datetime, *, cfg: AgentConfig | None = None) -> None:
    """Fait avancer chaque passe active. Une erreur avant l'échéance est notée et retentée au tour suivant ; à partir
    de l'échéance, la passe passe en `failed` (tâches closes, alerte). Les autres passes ne sont pas touchées."""
    ids = s.scalars(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).order_by(AgentRun.id)).all()
    s.commit()
    for run_id in ids:
        try:
            cfg = cfg or config.load()
            _advance(s, run_id, cfg, now)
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
