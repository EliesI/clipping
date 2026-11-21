"""File d'attente dans PostgreSQL : réservation par SELECT … FOR UPDATE SKIP LOCKED, avec bail renouvelable.

claim() et heartbeat() valident leur propre transaction ; les autres fonctions laissent l'appelant valider,
pour que terminer une tâche et créer les suivantes se fasse dans la même transaction.
claim() doit être appelé sur une session propre : il valide ou annule la session entière.
Contrôle de propriété : un worker qui a perdu son bail (tentative différente) ne doit plus écrire ;
heartbeat() et lock_if_owned() comparent le numéro de tentative.
"""
from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, case, func, not_, or_, select, update
from sqlalchemy.orm import Session

from clipfactory.db.models import Clip, Task, TaskKind, TaskState, Video

RETRY_DELAYS_S = (60, 300, 1500)
MAX_ATTEMPTS = 4  # 1 tentative + 3 reprises (1, 5, 25 min)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(s: Session, kind: TaskKind, *, video_id: int | None = None, clip_id: int | None = None,
            payload: dict[str, Any] | None = None, not_before: datetime | None = None) -> Task:
    task = Task(kind=kind.value, video_id=video_id, clip_id=clip_id, payload=payload or {},
                state=TaskState.PENDING.value, not_before=not_before)
    s.add(task)
    s.flush()
    return task


# un clip va au bout (analyse → rendu → QA) avant que le suivant commence : chaque clip est utilisable dès qu'il est
# prêt, sans attendre le lot
STAGE_ORDER = case((Task.kind == TaskKind.QA.value, 0), (Task.kind == TaskKind.RENDER.value, 1),
                   (Task.kind == TaskKind.ANALYZE.value, 2), else_=3)


# propriétaire de la tâche (vidéo de la tâche, ou vidéo de son clip) ; sous-requêtes explicitement liées à la tâche
# de la requête englobante : sans correlate(), la plus imbriquée balaye toutes les tâches (plusieurs lignes)
_CLIP_VIDEO = select(Clip.video_id).where(Clip.id == Task.clip_id).correlate(Task).scalar_subquery()
OWNER = (select(Video.owner_id).where(Video.id == func.coalesce(Task.video_id, _CLIP_VIDEO))
         .correlate(Task).scalar_subquery())


def busy_owners(s: Session, now: datetime) -> dict[int, int]:
    """Tâches en cours par utilisateur."""
    rows = s.execute(select(OWNER, func.count()).where(Task.state == TaskState.RUNNING, Task.lease_until >= now)
                     .group_by(OWNER))
    return {owner: n for owner, n in rows if owner is not None}


# tâche d'une vidéo de l'agent (vidéo de la tâche, ou vidéo de son clip) : réservée au PC
AGENT_TASK = (select(Video.agent_run_id.is_not(None)).where(Video.id == func.coalesce(Task.video_id, _CLIP_VIDEO))
              .correlate(Task).scalar_subquery())

# tâche réservée au PC (lien YouTube : les IP de datacenter sont bloquées, ou vidéo de l'agent) ; à écarter pour RunPod
NOT_PC_ONLY = and_(func.coalesce(Task.payload["pc_only"].astext, "") != "true", not_(func.coalesce(AGENT_TASK, False)))


def claim(s: Session, kinds: Collection[TaskKind], lease_s: int, now: datetime | None = None, *,
          exclude_pc_only: bool = False, youtube_only: bool = False, agent_only: bool = False) -> Task | None:
    now = now or utcnow()
    ready = and_(Task.state.in_([TaskState.PENDING, TaskState.WAITING_QUOTA]),
                 or_(Task.not_before.is_(None), Task.not_before <= now))
    abandoned = and_(Task.state == TaskState.RUNNING, Task.lease_until < now,
                     Task.attempts < MAX_ATTEMPTS)  # worker mort : bail expiré (sinon voir reap_abandoned)
    stmt = select(Task).where(Task.kind.in_([k.value for k in kinds]), or_(ready, abandoned))
    if exclude_pc_only:
        stmt = stmt.where(NOT_PC_ONLY)
    if youtube_only:    # PC en mode runpod : seulement ce que RunPod ne peut pas faire (YouTube)
        stmt = stmt.where(or_(Task.kind == TaskKind.INGEST_REMOTE.value, not_(NOT_PC_ONLY)))
    if agent_only:      # worker de l'agent : seulement les vidéos de l'agent
        stmt = stmt.where(func.coalesce(AGENT_TASK, False))
    # partage équitable : d'abord l'utilisateur qui a le moins de tâches en cours (un gros lot ne bloque pas les
    # autres), puis clip par clip
    busy = busy_owners(s, now)
    fair = [case(busy, value=OWNER, else_=0)] if busy else []
    stmt = (stmt.order_by(*fair, STAGE_ORDER, Task.id).limit(1).with_for_update(skip_locked=True))
    task = s.execute(stmt).scalar_one_or_none()
    if task is None:
        s.rollback()
        return None
    task.state = TaskState.RUNNING.value
    task.attempts += 1
    task.lease_until = now + timedelta(seconds=lease_s)
    task.started_at = now
    task.progress = None
    s.commit()
    return task


def heartbeat(s: Session, task_id: int, lease_s: int, attempts: int) -> bool:
    """Renouvelle le bail ; False si la tâche a été reprise par un autre worker (tentative différente)."""
    res = s.execute(update(Task).where(Task.id == task_id, Task.state == TaskState.RUNNING,
                                       Task.attempts == attempts)
                    .values(lease_until=utcnow() + timedelta(seconds=lease_s)))
    s.commit()
    return res.rowcount > 0


def lock_if_owned(s: Session, task_id: int, attempts: int) -> Task | None:
    """Verrouille la tâche et la renvoie seulement si ce worker en est toujours propriétaire (pas de commit)."""
    task = s.execute(select(Task).where(Task.id == task_id).with_for_update()
                       .execution_options(populate_existing=True)).scalar_one_or_none()
    if task is None or task.state != TaskState.RUNNING or task.attempts != attempts:
        return None
    return task


def reap_abandoned(s: Session, now: datetime | None = None) -> list[Task]:
    """Passe en FAILED les tâches au bail expiré ayant épuisé leurs tentatives (pas de commit)."""
    now = now or utcnow()
    stmt = (select(Task).where(Task.state == TaskState.RUNNING, Task.lease_until < now,
                               Task.attempts >= MAX_ATTEMPTS).order_by(Task.id).with_for_update(skip_locked=True))
    tasks = list(s.execute(stmt).scalars())
    for task in tasks:
        task.state = TaskState.FAILED.value
        task.finished_at = now
        task.lease_until = None
        task.error = f"abandonnée après {task.attempts} tentatives : worker arrêté pendant la tâche"
    return tasks


def complete(s: Session, task: Task, duration_ms: int) -> None:
    task.state = TaskState.DONE.value
    task.finished_at = utcnow()
    task.duration_ms = duration_ms
    task.lease_until = None
    task.error = None
    task.progress = None


def fail(s: Session, task: Task, error: str, *, permanent: bool, now: datetime | None = None) -> bool:
    """Réessaie après 1, 5 puis 25 min ; échec définitif si `permanent` ou après MAX_ATTEMPTS."""
    now = now or utcnow()
    task.error = error[:4000]
    task.lease_until = None
    task.progress = None
    from clipfactory import youtube_auth
    if youtube_auth.is_blocked(error):
        youtube_auth.alert(s, error)
    if permanent or task.attempts >= MAX_ATTEMPTS:
        task.state = TaskState.FAILED.value
        task.finished_at = now
        return True
    task.state = TaskState.PENDING.value
    task.not_before = now + timedelta(seconds=RETRY_DELAYS_S[task.attempts - 1])
    return False


def wait_quota(s: Session, task: Task, until: datetime) -> None:
    """Met la tâche en attente du quota ; ce passage ne compte pas comme une tentative."""
    task.state = TaskState.WAITING_QUOTA.value
    task.not_before = until
    task.lease_until = None
    task.attempts = max(0, task.attempts - 1)


def release(s: Session, task: Task) -> None:
    """Rend une tâche réservée à la file sans compter de tentative (machine distante injoignable à l'envoi)."""
    task.state = TaskState.PENDING.value
    task.lease_until = None
    task.attempts = max(0, task.attempts - 1)
