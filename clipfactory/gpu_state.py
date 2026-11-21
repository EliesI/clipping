"""Mode GPU (`clip gpu mode`, stocké en base, lu à chaque tour du répartiteur) et présence des workers GPU distants
(dernier signe de vie par l'API des workers). Aucune fonction ne valide : l'appelant valide."""
import socket
from datetime import datetime, timedelta

from sqlalchemy import and_, case, exists, func, not_, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory.db.models import (GPU_KINDS, AppSetting, Clip, GpuJob, GpuWorker, Moment, Task, TaskKind, TaskState,
                                   Video)
from clipfactory.pipeline.steps import RUNPOD_KINDS
from clipfactory.queue import MAX_ATTEMPTS, NOT_PC_ONLY, utcnow
from clipfactory.settings import get_settings

MODES = ("runpod", "local", "hybride")
MODE_KEY = "gpu_mode"
LOCAL_SEEN_S = 60          # PC « présent » s'il a donné signe de vie depuis moins de 60 s
_GPU = [k.value for k in GPU_KINDS]
_RUNPOD = [k.value for k in RUNPOD_KINDS]
# REFINE au résultat immédiat (passage, ou source courte gardée entière) : appliqué sur le serveur à la réservation,
# sans GPU (même règle que refine.build_inputs) ; il n'appelle donc pas de renfort RunPod
IMMEDIATE_REFINE = and_(Task.kind == TaskKind.REFINE.value, exists().where(
    Clip.id == Task.clip_id, Video.id == Clip.video_id, Moment.id == Clip.moment_id,
    Video.fps.is_not(None), Video.duration_s.is_not(None),
    or_(Video.passage, and_(Moment.start_s <= 0.05, Moment.end_s >= Video.duration_s - 0.05))))


def get_mode(s: Session) -> str:
    row = s.get(AppSetting, MODE_KEY)
    return row.value if row is not None and row.value in MODES else get_settings().initial_gpu_mode


def set_mode(s: Session, mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"mode GPU inconnu : {mode}")
    s.execute(insert(AppSetting).values(key=MODE_KEY, value=mode)
              .on_conflict_do_update(index_elements=["key"], set_={"value": mode, "updated_at": func.now()}))


def touch_worker(s: Session, name: str, kind: str, now: datetime | None = None, *, keep_agent: bool = False) -> None:
    """Signe de vie. `kind` : local (PC), agent (PC réservé aux tâches de l'agent), runpod. `keep_agent` (bail, résultat,
    échec : la demande ne dit pas si le PC est réservé à l'agent) : un PC vu `agent` le reste."""
    now = now or utcnow()
    stmt = insert(GpuWorker).values(name=name, kind=kind, last_seen_at=now)
    new_kind = (case((and_(GpuWorker.kind == "agent", stmt.excluded.kind == "local"), "agent"),
                     else_=stmt.excluded.kind) if keep_agent else stmt.excluded.kind)
    s.execute(stmt.on_conflict_do_update(index_elements=["name"], set_={"kind": new_kind, "last_seen_at": now}))


def _alive(s: Session, kind: str, now: datetime | None) -> bool:
    now = now or utcnow()
    last = s.scalar(select(func.max(GpuWorker.last_seen_at)).where(GpuWorker.kind == kind))
    return last is not None and last > now - timedelta(seconds=LOCAL_SEEN_S)


def local_alive(s: Session, now: datetime | None = None) -> bool:
    """PC au service des clients (le PC réservé à l'agent ne compte pas : le mode hybride enverrait sinon les tâches
    des clients au PC, qui ne les prend pas)."""
    return _alive(s, "local", now)


def agent_alive(s: Session, now: datetime | None = None) -> bool:
    """PC réservé aux tâches de l'agent (CF_WORKER_AGENT_ONLY)."""
    return _alive(s, "agent", now)


def _claimable(now: datetime):
    ready = and_(Task.state.in_([TaskState.PENDING, TaskState.WAITING_QUOTA]),
                 or_(Task.not_before.is_(None), Task.not_before <= now))
    abandoned = and_(Task.state == TaskState.RUNNING, Task.lease_until < now, Task.attempts < MAX_ATTEMPTS)
    return or_(ready, abandoned)


def ready_count(s: Session, now: datetime | None = None) -> int:
    """Tâches GPU qu'une machine RunPod pourrait réserver maintenant (même règle que queue.claim) : sans le
    téléchargement YouTube, ni les tâches réservées au PC, ni les REFINE au résultat immédiat, qui n'appellent pas de
    renfort RunPod."""
    now = now or utcnow()
    return s.scalar(select(func.count()).select_from(Task)
                    .where(Task.kind.in_(_RUNPOD), NOT_PC_ONLY, not_(IMMEDIATE_REFINE), _claimable(now)))


def ready_pc_only_count(s: Session, now: datetime | None = None) -> int:
    """Tâches GPU prêtes réservées au PC (téléchargement YouTube, tâches `pc_only`) : elles attendent le PC."""
    now = now or utcnow()
    return s.scalar(select(func.count()).select_from(Task)
                    .where(Task.kind.in_(_GPU), or_(Task.kind == TaskKind.INGEST_REMOTE.value, not_(NOT_PC_ONLY)),
                           _claimable(now)))


def default_worker_name() -> str:
    return (get_settings().worker_name or socket.gethostname())[:40]


def status(s: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    settings = get_settings()
    workers = [{"name": w.name, "kind": w.kind, "seen_s": round((now - w.last_seen_at).total_seconds())}
               for w in s.scalars(select(GpuWorker).order_by(GpuWorker.last_seen_at.desc()))]
    inflight = [{"task_id": j.task_id, "kind": j.kind, "runpod_id": j.runpod_id,
                 "since_s": round((now - j.submitted_at).total_seconds())}
                for j in s.scalars(select(GpuJob).order_by(GpuJob.task_id))]
    running_local = s.scalar(select(func.count()).select_from(Task).where(
        Task.state == TaskState.RUNNING, Task.kind.in_(_GPU), Task.lease_until >= now,
        Task.id.not_in(select(GpuJob.task_id))))
    return {"mode": get_mode(s), "initial_mode": settings.initial_gpu_mode, "ready": ready_count(s, now), "ready_pc_only": ready_pc_only_count(s, now),
            "running_local": running_local, "local_alive": local_alive(s, now),
            "agent_alive": agent_alive(s, now),
            "runpod_configured": bool(settings.runpod_api_key and settings.runpod_endpoint_id),
            "max_inflight": settings.runpod_max_inflight, "workers": workers, "inflight": inflight}
