"""File d'attente dans PostgreSQL : réservation par SELECT … FOR UPDATE SKIP LOCKED, avec bail renouvelable.

claim() et heartbeat() valident leur propre transaction ; les autres fonctions laissent l'appelant valider,
pour que terminer une tâche et créer les suivantes se fasse dans la même transaction.
"""
from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from clipfactory.db.models import Task, TaskKind, TaskState

RETRY_DELAYS_S = (60, 300, 1500)
MAX_ATTEMPTS = 3


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(s: Session, kind: TaskKind, *, video_id: int | None = None, clip_id: int | None = None,
            payload: dict[str, Any] | None = None, not_before: datetime | None = None) -> Task:
    task = Task(kind=kind.value, video_id=video_id, clip_id=clip_id, payload=payload or {},
                state=TaskState.PENDING.value, not_before=not_before)
    s.add(task)
    s.flush()
    return task


def claim(s: Session, kinds: Collection[TaskKind], lease_s: int, now: datetime | None = None) -> Task | None:
    now = now or utcnow()
    ready = and_(Task.state.in_([TaskState.PENDING, TaskState.WAITING_QUOTA]),
                 or_(Task.not_before.is_(None), Task.not_before <= now))
    abandoned = and_(Task.state == TaskState.RUNNING, Task.lease_until < now)  # worker mort : bail expiré
    stmt = (select(Task).where(Task.kind.in_([k.value for k in kinds]), or_(ready, abandoned))
            .order_by(Task.id).limit(1).with_for_update(skip_locked=True))
    task = s.execute(stmt).scalar_one_or_none()
    if task is None:
        s.rollback()
        return None
    task.state = TaskState.RUNNING.value
    task.attempts += 1
    task.lease_until = now + timedelta(seconds=lease_s)
    task.started_at = now
    s.commit()
    return task


def heartbeat(s: Session, task_id: int, lease_s: int) -> None:
    s.execute(update(Task).where(Task.id == task_id, Task.state == TaskState.RUNNING)
              .values(lease_until=utcnow() + timedelta(seconds=lease_s)))
    s.commit()


def complete(s: Session, task: Task, duration_ms: int) -> None:
    task.state = TaskState.DONE.value
    task.finished_at = utcnow()
    task.duration_ms = duration_ms
    task.lease_until = None
    task.error = None


def fail(s: Session, task: Task, error: str, *, permanent: bool, now: datetime | None = None) -> bool:
    """Réessaie après 1, 5 puis 25 min ; échec définitif si `permanent` ou après MAX_ATTEMPTS."""
    now = now or utcnow()
    task.error = error[:4000]
    task.lease_until = None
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
