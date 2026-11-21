"""Tâches GPU calculées hors de la base (spec D2 §2-3) : réservation avec les entrées de l'étape, bail, application
du résultat côté serveur puis enchaînement (`next_tasks`), dans une transaction.

Servi au PC par l'API des workers (`/workers/*`) et à RunPod par le répartiteur (gpu_dispatch.py). La tentative
(`attempts`) prouve la possession du bail : une machine qui l'a perdu n'écrit plus rien. Les fichiers passent par le
stockage ; ici ne circulent que des JSON.

Résultat immédiat (`{"immediate": …}` renvoyé par `build_inputs`, voir steps.py) : appliqué, terminé et enchaîné
tout de suite sur le serveur, sans machine GPU ; la réservation passe ensuite à la tâche suivante."""
import logging
from datetime import datetime, timezone
import traceback
from collections.abc import Collection
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.blobstore import StorageNotFound
from clipfactory.db.models import Task, TaskKind, TaskState
from clipfactory.errors import PermanentError
from clipfactory.pipeline.graph import next_tasks
from clipfactory.pipeline.steps import RUNPOD_KINDS, STEPS_VERSION, roundtrip, step
from clipfactory.queue import claim, complete, heartbeat, lock_if_owned, release, utcnow
from clipfactory.workers.run import _record_failure, _safe_usage

log = logging.getLogger("clipfactory.gpu_jobs")
Sf = sessionmaker[Session]


class Job(BaseModel):
    """Ce qu'une machine GPU reçoit : la tâche, sa tentative (preuve du bail) et les entrées de l'étape."""
    v: int = STEPS_VERSION
    task_id: int
    attempts: int
    kind: str
    inputs: dict[str, Any]
    lease_s: int


def _error_of(e: Exception) -> tuple[str, bool]:
    """(message, définitif) ; à appeler dans le bloc `except` (trace de la pile en cours)."""
    if isinstance(e, StorageNotFound):
        return f"objet introuvable dans le stockage : {e}", True
    if isinstance(e, PermanentError):
        return str(e), True
    return traceback.format_exc(limit=8), False


def _elapsed_ms(task: Task | None) -> int:
    if task is None or task.started_at is None:
        return 0
    return max(0, int((utcnow() - task.started_at).total_seconds() * 1000))


def claim_job(sf: Sf, kinds: Collection[TaskKind], lease_s: int, *, worker: str,
              runpod: bool = False, youtube_only: bool = False, agent_only: bool = False) -> Job | None:
    """Réserve la prochaine tâche GPU prête (dans l'ordre clip par clip de queue.claim) et calcule ses entrées.

    Une tâche dont les entrées sont impossibles (PermanentError, objet absent) échoue tout de suite ; une tâche au
    résultat immédiat est terminée sur le serveur ; dans les deux cas la réservation passe à la suivante.
    `runpod` : jamais de téléchargement YouTube ni de tâche réservée au PC (`payload.pc_only`)."""
    if runpod:
        kinds = [k for k in kinds if k in RUNPOD_KINDS]
    while True:
        with sf() as s:
            task = claim(s, kinds, lease_s, exclude_pc_only=runpod, youtube_only=youtube_only,
                         agent_only=agent_only)
            if task is None:
                return None
            task_id, attempts, kind = task.id, task.attempts, task.kind
            stage = "entrées impossibles"
            try:
                inputs = roundtrip(step(kind).build_inputs(s, task))
                if "immediate" not in inputs:
                    s.rollback()          # lecture seule : rien à valider
                    return Job(task_id=task_id, attempts=attempts, kind=kind, inputs=inputs, lease_s=lease_s)
                stage = "résultat refusé"
                task = lock_if_owned(s, task_id, attempts)
                if task is None:      # reprise entre-temps (bail très court) : rien à écrire
                    s.rollback()
                    continue
                step(kind).apply_result(s, task, inputs["immediate"])
                complete(s, task, 0)
                _safe_usage(s, task, 0, worker="local")
                next_tasks(s, task)
                s.commit()
                log.info("tâche %s (%s) : résultat immédiat appliqué", task_id, kind)
                continue
            except Exception as e:
                error, permanent = _error_of(e)
                s.rollback()
        log.warning("tâche %s : %s : %s", task_id, stage, error.strip().splitlines()[-1])
        if stage == "résultat refusé":
            error = f"résultat refusé : {error}"
        _record_failure(sf, task_id, attempts, error, permanent=permanent, duration_ms=0,
                        worker="local" if stage == "résultat refusé" else worker)


def heartbeat_job(sf: Sf, task_id: int, attempts: int, lease_s: int) -> bool:
    with sf() as s:
        return heartbeat(s, task_id, lease_s, attempts)


def progress_job(sf: Sf, task_id: int, attempts: int, progress: dict) -> bool:
    """Avancement réel (E3) d'une tâche en cours ; ignoré s'il est mal formé ou si la tâche a été reprise ailleurs
    (autre tentative). `at` est l'heure du serveur à la réception : l'horloge de la machine de calcul (PC sous WSL,
    après une veille) ne fait pas foi."""
    step, pct = progress.get("step"), progress.get("pct")
    if not (isinstance(step, str) and 0 < len(step) <= 30 and isinstance(pct, int) and not isinstance(pct, bool)
            and 0 <= pct <= 100):
        return False
    value = {"step": step, "pct": pct, "at": datetime.now(timezone.utc).isoformat()}
    with sf() as s:
        n = s.execute(update(Task).where(Task.id == task_id, Task.state == TaskState.RUNNING,
                                         Task.attempts == attempts).values(progress=value)).rowcount
        s.commit()
        return n > 0


def complete_job(sf: Sf, task_id: int, attempts: int, result: dict, *, worker: str,
                 billed_ms: int | None = None) -> Literal["done", "already", "lost", "rejected"]:
    """Applique le résultat, termine la tâche, compte son coût et enchaîne, dans une transaction. Rejoué pour une
    tentative déjà terminée : "already", sans effet. Bail perdu : "lost". Résultat inapplicable : "rejected"
    (la tentative échoue et sera réessayée, ou échoue définitivement)."""
    with sf() as s:
        task = lock_if_owned(s, task_id, attempts)
        if task is None:
            current = s.get(Task, task_id)
            done = current is not None and current.state == TaskState.DONE and current.attempts == attempts
            s.rollback()
            return "already" if done else "lost"
        duration_ms = _elapsed_ms(task)
        try:
            step(task.kind).apply_result(s, task, result)
            complete(s, task, duration_ms)
            _safe_usage(s, task, duration_ms, worker=worker, billed_ms=billed_ms)
            next_tasks(s, task)
            s.commit()
            return "done"
        except Exception as e:
            error, permanent = _error_of(e)
            s.rollback()
    log.warning("tâche %s : résultat refusé : %s", task_id, error.strip().splitlines()[-1])
    _record_failure(sf, task_id, attempts, f"résultat refusé : {error}", permanent=permanent,
                    duration_ms=duration_ms, worker=worker, billed_ms=billed_ms)
    return "rejected"


def fail_job(sf: Sf, task_id: int, attempts: int, error: str, permanent: bool, *, worker: str,
             billed_ms: int | None = None) -> Literal["failed", "retry", "lost"]:
    with sf() as s:
        duration_ms = _elapsed_ms(s.get(Task, task_id))
    return _record_failure(sf, task_id, attempts, error[:4000], permanent=permanent, duration_ms=duration_ms,
                           worker=worker, billed_ms=billed_ms)


def release_job(sf: Sf, task_id: int, attempts: int) -> bool:
    """Rend la tâche à la file sans compter de tentative (RunPod injoignable à l'envoi)."""
    with sf() as s:
        task = lock_if_owned(s, task_id, attempts)
        if task is None:
            s.rollback()
            return False
        release(s, task)
        s.commit()
        return True
