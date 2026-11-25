"""Passe de l'agent du compte Clipy.fr : lancement (découverte des rediffusions), puis jusqu'à l'échéance analyse des
rediffusions par tranches (`AgentVod.cursor_s`, repris d'une passe à l'autre), tous les moments proposés montés, et
récapitulatif Telegram (clipfactory/agent/recap.py). Aucune publication : l'utilisateur trie et programme lui-même.
Boucle du worker-io : `loop`."""
import logging
import time as _time
from collections.abc import Callable
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import credits, pilotage
from clipfactory.alerts import admin_alert
from clipfactory.agent import config, recap
from clipfactory.agent.config import AgentConfig, AgentConfigError
from clipfactory.agent.discover import discover
from clipfactory.agent.select import chunk, moment_limit, next_cursor, pick_moments, pick_window
from clipfactory.api.videos import create_video
from clipfactory.db.models import (OPEN_TASK_STATES, AgentRun, AgentVod, AppUser, Clip, Moment, Profile, Task,
                                   TaskState, Video, VideoState)
from clipfactory.moments_choice import ChoiceError, choose
from clipfactory.queue import utcnow
from clipfactory.shutdown import STOP

log = logging.getLogger("clipfactory.agent")
ACTIVE = ("analyzing", "scheduling")   # `scheduling` : passe d'avant les tranches, finie au tour suivant
DEADLINE_ERROR = "échéance de la passe"
STOP_ERROR = "passe arrêtée"
FAILED_ERROR = "passe de l'agent en échec"
STALE = timedelta(hours=50)      # passe tous les 2 jours : au-delà, le planificateur du PC n'a rien lancé
START_LOCK = 724_310_001         # verrou consultatif de `start` : deux lancements simultanés ne font qu'une passe
MAX_FAILURES = 3                 # échecs de suite d'une même tranche : elle est sautée (curseur avancé)
CHUNKED = "chunked"              # marque du résumé des passes par tranches (les autres datent d'avant)
LEGACY_ERROR = "passe d'avant les tranches"
RELEASED_ERROR = "tranche reprise à la passe suivante"
DEFINITIVE = ("vidéo inaccessible", "plage hors de la rediff")     # erreurs de pré-analyse : rediffusion abandonnée
HARVEST = (VideoState.CHOOSING, VideoState.NO_CLIPS, VideoState.DONE, VideoState.FAILED)


class AgentBusy(Exception):
    """Une passe est déjà en cours."""


def next_deadline(now: datetime, cfg: AgentConfig) -> datetime | None:
    """Prochaine heure d'échéance (`cfg.deadline`, heure locale) au moins `cfg.min_pass_hours` après `now`, en UTC :
    lancée à 01:00, 11:00 le jour même ; à 09:14, 11:00 le lendemain. Sans `deadline` (par défaut) : None, la passe
    tourne jusqu'à `arreter` ou jusqu'à ce qu'il ne reste plus rien à faire."""
    if not cfg.deadline:
        return None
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
    run = AgentRun(started_at=now, deadline_at=next_deadline(now, cfg), summary={CHUNKED: True})
    s.add(run)
    s.flush()
    # aucune passe active : une tranche encore notée en cours date d'une passe finie, elle sera refaite
    s.execute(update(AgentVod).where(AgentVod.chunk_video_id.is_not(None)).values(chunk_video_id=None))
    vods = discover(s, run, cfg, twitch, probe, now)
    run.summary = {**(run.summary or {}), "vods": {
        st.login: sum(1 for v in vods if v.streamer.casefold() == st.login.casefold()) for st in cfg.streamers}}
    busy, blocked = _fill(s, run, cfg, now)
    if busy == 0 and not blocked:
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
    """Tranches en cours de la passe abandonnées sans avancer le curseur (refaites à la passe suivante) : vidéos en
    échec, minutes réservées rendues."""
    videos = s.scalars(select(Video).join(AgentVod, AgentVod.chunk_video_id == Video.id)
                       .where(Video.agent_run_id == run.id)).all()
    for video in videos:
        video.state, video.error = VideoState.FAILED, RELEASED_ERROR
        credits.refund(s, video, RELEASED_ERROR)
    if videos:
        s.execute(update(AgentVod).where(AgentVod.chunk_video_id.in_([v.id for v in videos]))
                  .values(chunk_video_id=None).execution_options(synchronize_session="fetch"))


def _lock(s: Session, run_id: int, states=ACTIVE) -> AgentRun | None:
    """Passe verrouillée jusqu'au prochain commit ; None si un autre worker-io la tient (ou si elle a changé d'état) :
    deux répliques (pendant un déploiement) n'agissent jamais en même temps sur une passe."""
    return s.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.state.in_(states))
                    .with_for_update(skip_locked=True).execution_options(populate_existing=True))


def _in_flight(s: Session) -> int:
    return s.scalar(select(func.count()).select_from(AgentVod).where(AgentVod.chunk_video_id.is_not(None)))


def _stats(run: AgentRun, vod: AgentVod, **inc: float) -> None:
    """Compteurs de la passe par streamer (récapitulatif)."""
    sm = dict(run.summary or {})
    per = dict(sm.get("streamers") or {})
    key = vod.streamer.casefold()
    st = {"chunks": 0, "seconds": 0.0, "vods_done": 0, "vods_abandoned": 0, "moments": 0, "launched": 0,
          **(per.get(key) or {})}
    for k, n in inc.items():
        st[k] += n
    per[key] = st
    run.summary = {**sm, "streamers": per}


def _abandon(run: AgentRun, vod: AgentVod, reason: str) -> None:
    vod.done, vod.abandoned, vod.chunk_video_id = True, reason[:500], None
    _stats(run, vod, vods_abandoned=1)


def _credits_alert(s: Session, run: AgentRun) -> None:
    """Crédits du propriétaire épuisés : une alerte par passe ; les tranches attendent, réessayées au tour suivant."""
    if not (run.summary or {}).get("credits_alerted"):
        run.summary = {**(run.summary or {}), "credits_alerted": True}
        pilotage.notify(s, f"🤖⚠️ Agent Clipy : crédits insuffisants, tranches en attente (passe {run.id})")


def _launch(s: Session, run: AgentRun, vod: AgentVod, cfg: AgentConfig, owner: AppUser, profile: Profile) -> str:
    """Tranche suivante de la rediffusion : une vidéo de l'agent bornée à [curseur, curseur + tranche] (recherche des
    moments sur le PC). Renvoie "ok", "credits" (solde insuffisant) ou "error" (comptée une fois par rediffusion)."""
    a, b = chunk(vod.cursor_s, vod.span_end_s, cfg.chunk_minutes * 60)
    whole = a <= 0 and b >= vod.duration_s
    try:
        with s.begin_nested():
            video = create_video(s, owner, profile, source={"url": vod.url}, title=vod.title, channel=vod.streamer,
                                 duration=vod.duration_s, range_start=None if whole else a,
                                 range_end=None if whole else b, url=vod.url, kind="gaming")
            video.agent_run_id, video.language = run.id, vod.lang
            vod.chunk_video_id = video.id
    except credits.InsufficientCredits:
        return "credits"
    except Exception:
        log.exception("agent : tranche de %s non lancée", vod.url)
        failed = list((run.summary or {}).get("launch_failed") or [])
        if vod.id not in failed:
            run.summary = {**(run.summary or {}), "launch_failed": [*failed, vod.id]}
        return "error"
    return "ok"


def _fill(s: Session, run: AgentRun, cfg: AgentConfig, now: datetime) -> tuple[int, bool]:
    """Lance des tranches jusqu'à `parallel_chunks` en cours : tour à tour par streamer (après le dernier servi), la
    rediffusion la plus récente d'abord, une tranche à la fois par rediffusion. Rediffusions trop anciennes
    abandonnées. Renvoie (tranches en cours, bloqué faute de crédits)."""
    owner, profile = _owner_profile(s, cfg)
    too_old = now - timedelta(days=cfg.max_vod_age_days)
    for vod in s.scalars(select(AgentVod).where(
            AgentVod.done.is_(False), AgentVod.chunk_video_id.is_(None),
            func.coalesce(AgentVod.published_at, AgentVod.created_at) < too_old)):
        _abandon(run, vod, f"publiée depuis plus de {cfg.max_vod_age_days:g} jours")
    busy = _in_flight(s)
    logins = [st.login.casefold() for st in cfg.streamers]
    vods = s.scalars(select(AgentVod).where(AgentVod.done.is_(False), AgentVod.chunk_video_id.is_(None),
                                            func.lower(AgentVod.streamer).in_([x.lower() for x in logins]))
                     .order_by(AgentVod.published_at.desc().nulls_last(), AgentVod.id.desc())).all()
    queues = {login: [v for v in vods if v.streamer.casefold() == login] for login in logins}
    last = (run.summary or {}).get("last_streamer")
    i = logins.index(last.casefold()) + 1 if last and last.casefold() in logins else 0
    order = logins[i:] + logins[:i]
    while busy < cfg.parallel_chunks and any(queues.values()):
        for login in order:
            if busy >= cfg.parallel_chunks:
                break
            if not queues[login]:
                continue
            got = _launch(s, run, queues[login].pop(0), cfg, owner, profile)
            if got == "credits":
                _credits_alert(s, run)
                return busy, True
            if got == "ok":
                busy += 1
                run.summary = {**(run.summary or {}), "last_streamer": login}
    return busy, False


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
    _stats(run, vod, chunks=1, seconds=b - a, vods_done=int(vod.done), moments=moments, launched=clips)
    pilotage.notify(s, recap.chunk_line(vod, a, b, moments, clips))


def _failed_chunk(run: AgentRun, vod: AgentVod, cfg: AgentConfig, video: Video) -> None:
    """Tranche en échec : rediffusion inaccessible (supprimée, expirée, réservée aux abonnés…) abandonnée ; sinon
    tranche refaite au tour suivant, et sautée après `MAX_FAILURES` échecs de suite."""
    vod.chunk_video_id = None
    if (video.error or "").startswith(DEFINITIVE):
        _abandon(run, vod, video.error)
        return
    vod.failures += 1
    if vod.failures >= MAX_FAILURES:
        vod.cursor_s = next_cursor(min(_span(video)[1], vod.span_end_s), vod.span_end_s,
                                   cfg.chunk_overlap_minutes * 60)
        vod.done, vod.failures = vod.cursor_s >= vod.span_end_s, 0
        run.summary = {**(run.summary or {}), "skipped_chunks": (run.summary or {}).get("skipped_chunks", 0) + 1}


def _harvest_one(s: Session, run_id: int, vod_id: int, cfg: AgentConfig, owner_id: int) -> str:
    """Une tranche finie : les meilleurs moments proposés dans sa fenêtre choisis (note minimale, nombre par heure,
    sans doublon avec les tranches voisines), passages lancés, curseur avancé, validé. Renvoie "ok", "credits" (402 : la tranche reste à choisir,
    réessayée au tour suivant) ou "lost" (passe prise par un autre worker)."""
    run = _lock(s, run_id, ("analyzing",))
    if run is None:
        return "lost"
    vod = s.get(AgentVod, vod_id, populate_existing=True)
    video = s.get(Video, vod.chunk_video_id) if vod.chunk_video_id else None
    if video is None or video.agent_run_id != run_id or video.state not in HARVEST:
        s.commit()
        return "ok"
    if video.state == VideoState.FAILED:
        _failed_chunk(run, vod, cfg, video)
        s.commit()
        return "ok"
    proposals = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True))).all()
    window = pick_window(_span(video), (vod.span_start_s, vod.span_end_s), cfg.chunk_overlap_minutes * 60)
    moments = sum(1 for p in proposals if window[0] <= (p.start_s + p.end_s) / 2 < window[1])
    clips = 0
    if video.state == VideoState.CHOOSING:
        a, b = _span(video)
        picked = pick_moments(proposals, window, _taken(s, vod, video), min_score=cfg.min_score,
                              limit=moment_limit((a, min(b, vod.span_end_s)), cfg.max_moments_per_hour))
        if not picked:
            video.state = VideoState.DONE                # rien de nouveau dans la tranche : pas de passage
        else:
            try:
                clips = len(choose(s, video, s.get(AppUser, owner_id), picked))
            except ChoiceError as e:                     # 402 : choose a déjà annulé la transaction
                s.rollback()
                if e.status == 409:                      # déjà choisie ailleurs : finie au tour suivant
                    return "ok"
                run = _lock(s, run_id, ("analyzing",))
                if run is None:
                    return "lost"
                if e.status == 402:                      # ni échec ni nouvelle recherche : la tranche attend
                    _credits_alert(s, run)
                    s.commit()
                    return "credits"
                vod, video = s.get(AgentVod, vod_id), s.get(Video, video.id)
                video.state, video.error = VideoState.FAILED, f"choix des moments refusé : {e.code}"
                _failed_chunk(run, vod, cfg, video)
                s.commit()
                return "ok"
    _done_chunk(s, run, vod, video, cfg, moments, clips)
    s.commit()                                           # une tranche à la fois : un échec suivant ne défait rien
    return "ok"


def _harvest(s: Session, run_id: int, cfg: AgentConfig) -> tuple[bool, bool]:
    """Tranches finies de la passe, une par une. Une erreur sur une tranche la compte en échec sans bloquer les
    autres. Renvoie (passe toujours tenue, bloquée faute de crédits)."""
    owner_id = _owner_profile(s, cfg)[0].id
    ids = s.scalars(select(AgentVod.id).join(Video, Video.id == AgentVod.chunk_video_id)
                    .where(Video.agent_run_id == run_id, Video.state.in_(HARVEST)).order_by(AgentVod.id)).all()
    blocked = False
    for vod_id in ids:
        try:
            got = _harvest_one(s, run_id, vod_id, cfg, owner_id)
        except Exception as e:
            log.exception("agent : tranche de la rediffusion suivie %s", vod_id)
            s.rollback()
            run = _lock(s, run_id, ("analyzing",))
            if run is None:
                return False, blocked
            vod = s.get(AgentVod, vod_id, populate_existing=True)
            video = s.get(Video, vod.chunk_video_id) if vod.chunk_video_id else None
            if video is not None:
                video.state, video.error = VideoState.FAILED, f"erreur de l'agent : {e}"[:500]
                _failed_chunk(run, vod, cfg, video)
            s.commit()
            continue
        if got == "lost":
            return False, blocked
        blocked = blocked or got == "credits"
    return True, blocked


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
    if run.state == "scheduling" or not (run.summary or {}).get(CHUNKED):
        # passe lancée avant les tranches (déploiement en cours de passe) : finie proprement
        closed = close_open_tasks(s, run, now, LEGACY_ERROR)
        if closed:
            run.summary = {**(run.summary or {}), "closed_tasks": closed}
        _finish(s, run, cfg, now)
        s.commit()
        return
    s.commit()                                       # _harvest reverrouille tranche par tranche
    held, blocked = _harvest(s, run_id, cfg)         # même à l'échéance : une tranche finie fait avancer son curseur
    run = _lock(s, run_id) if held else None
    if run is None:
        s.rollback()
        return
    if _due(run, now):
        _close(s, run, cfg, now, DEADLINE_ERROR)
    elif not blocked:
        busy, blocked = _fill(s, run, cfg, now)
        if busy == 0 and not blocked and s.scalar(_open_tasks(run).limit(1)) is None:
            _finish(s, run, cfg, now)                # plus rien à analyser ni à monter
    s.commit()


def _due(run: AgentRun, now: datetime) -> bool:
    return run.deadline_at is not None and now >= run.deadline_at


def _close(s: Session, run: AgentRun, cfg: AgentConfig, now: datetime, reason: str) -> None:
    """Fin forcée (échéance ou `arreter`) : tâches ouvertes closes, tranches en cours relâchées (curseur pas avancé :
    refaites à la passe suivante), récapitulatif."""
    closed = close_open_tasks(s, run, now, reason)
    if closed:
        run.summary = {**(run.summary or {}), "closed_tasks": closed}
    _release(s, run)
    _finish(s, run, cfg, now)


def stop(s: Session, now: datetime, *, cfg: AgentConfig | None = None, tries: int = 5) -> AgentRun | None:
    """Arrêt propre de la passe active, tout de suite : tranches finies choisies (rien de nouveau lancé), puis en une
    transaction verrouillée tâches closes, tranches en cours relâchées, passe finie, récapitulatif. None si aucune
    passe n'est active (sans effet : arrêt idempotent)."""
    cfg = cfg or config.load()
    for _ in range(tries):
        run_id = s.scalar(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).order_by(AgentRun.id).limit(1))
        if run_id is None:
            s.rollback()
            return None
        # attend la fin du tour du worker-io en cours, puis reprend la passe comme lui
        s.execute(select(AgentRun.id).where(AgentRun.id == run_id).with_for_update())
        s.commit()
        run = _lock(s, run_id)
        if run is not None and (run.state == "scheduling" or not (run.summary or {}).get(CHUNKED)):
            _close(s, run, cfg, now, LEGACY_ERROR)
            s.commit()
            return run
        s.rollback()
        held, _ = _harvest(s, run_id, cfg)
        run = _lock(s, run_id) if held else None
        if run is not None:
            _close(s, run, cfg, now, STOP_ERROR)
            s.commit()
            return run
        s.rollback()
        _time.sleep(1)                               # tenue entre-temps par un tour du worker-io
    raise AgentBusy("passe tenue par le worker-io, réessayer")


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
                late = deadline is not None and now >= deadline
                (_fail if late else _retry_later)(s, run_id, error, now)
            except Exception:
                log.exception("agent : erreur de la passe %s non enregistrée", run_id)
                s.rollback()


def check_stale(s: Session, now: datetime, alerted: int | None = None) -> int | None:
    """Aucune passe lancée depuis plus de 50 h (jamais avant la toute première) : panne côté PC (planificateur, SSH,
    worker). Une alerte par dernière passe : renvoie l'id de la passe déjà signalée, à repasser à l'appel suivant."""
    if s.scalar(select(AgentRun.id).where(AgentRun.state.in_(ACTIVE)).limit(1)) is not None:
        return alerted                               # passe en cours (sans échéance, elle peut durer des jours)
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
