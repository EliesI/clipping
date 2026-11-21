"""Boucle des workers : réserve une tâche, exécute son handler, enchaîne les suivantes.

Rôle "gpu" : une tâche à la fois. Rôle "io" : plusieurs boucles en parallèle (téléchargements, cerveau).
Un worker qui a perdu son bail (tâche reprise par un autre) n'écrit plus rien : voir lock_if_owned().
"""
import logging
import os
import signal
import sys
import threading
import time
import traceback
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor, wait

from sqlalchemy.orm import Session, sessionmaker

from clipfactory.db.models import GPU_KINDS, IO_KINDS, Task, TaskKind
from clipfactory.alerts import watch
from clipfactory import progress
from clipfactory.blobstore import StorageNotFound
from clipfactory.costs import record_usage
from clipfactory.errors import PermanentError, QuotaExceeded
from clipfactory.pipeline.graph import next_tasks, on_final_failure
from clipfactory.pipeline.registry import Handler, handlers_for
from clipfactory.shutdown import STOP
from clipfactory.queue import claim, complete, fail, heartbeat, lock_if_owned, reap_abandoned, wait_quota

log = logging.getLogger("clipfactory.worker")
BACKGROUND_LOOPS = 6      # boucles de fond du worker-io, hors boucles des tâches (voir main)


class Heartbeat:
    """Renouvelle le bail de la tâche tant qu'elle tourne (tous les tiers de bail)."""

    def __init__(self, sf: sessionmaker[Session], task_id: int, attempts: int, lease_s: int):
        self.sf, self.task_id, self.attempts, self.lease_s = sf, task_id, attempts, lease_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self.lease_s / 3):
            try:
                with self.sf() as s:
                    if not heartbeat(s, self.task_id, self.lease_s, self.attempts):
                        log.warning("tâche %s reprise par un autre worker : arrêt du heartbeat", self.task_id)
                        return
            except Exception:  # un raté de bail ne doit pas tuer la tâche
                log.exception("heartbeat")

    def __enter__(self) -> "Heartbeat":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


def _safe_usage(s: Session, task: Task, duration_ms: int, *, worker: str = "local",
                billed_ms: int | None = None) -> None:
    """Coût de la tâche ; une erreur ici (tarifs illisibles…) est journalisée sans faire échouer la tâche
    (point de sauvegarde : la transaction de la tâche reste valide)."""
    try:
        with s.begin_nested():
            record_usage(s, task, duration_ms, worker=worker, billed_ms=billed_ms)
    except Exception:
        log.exception("tâche %s : coût non enregistré", task.id)


def process_one(sf: sessionmaker[Session], kinds: Collection[TaskKind], handlers: dict[TaskKind, Handler],
                lease_s: int) -> bool:
    with sf() as s:  # tâches abandonnées ayant épuisé leurs tentatives : échec définitif
        for abandoned in reap_abandoned(s):
            on_final_failure(s, abandoned)
        s.commit()
    progress.use(None)               # aucun avancement hors d'une tâche
    with sf() as s:
        claimed = claim(s, kinds, lease_s)
    if claimed is None:
        return False
    task_id, attempts = claimed.id, claimed.attempts
    t0 = time.monotonic()
    with Heartbeat(sf, task_id, attempts, lease_s):
        try:
            # avancement réel (E3) : écrit en base par une session courte, au plus toutes les 5 s
            from clipfactory.gpu_jobs import progress_job    # import local : gpu_jobs importe ce module
            progress.use(lambda p: progress_job(sf, task_id, attempts, p))
            with sf() as s:
                task = s.get(Task, task_id)
                handlers[TaskKind(task.kind)](s, task)
                if lock_if_owned(s, task_id, attempts) is None:
                    s.rollback()
                    log.warning("tâche %s : bail perdu, résultat abandonné", task_id)
                    return True
                duration_ms = int((time.monotonic() - t0) * 1000)
                complete(s, task, duration_ms)
                _safe_usage(s, task, duration_ms)
                next_tasks(s, task)
                s.commit()
            return True
        except QuotaExceeded as e:
            log.warning("tâche %s reportée jusqu'à %s : %s", task_id, e.until.isoformat(), e)
            with sf() as s:
                task = lock_if_owned(s, task_id, attempts)
                if task is None:
                    s.rollback()
                    log.warning("tâche %s : bail perdu, mise en attente de quota abandonnée", task_id)
                else:
                    wait_quota(s, task, e.until)
                    s.commit()
        except PermanentError as e:
            _record_failure(sf, task_id, attempts, str(e), permanent=True,
                            duration_ms=int((time.monotonic() - t0) * 1000))
        except StorageNotFound as e:   # objet supprimé (source expirée…) : inutile de réessayer
            _record_failure(sf, task_id, attempts, f"objet introuvable dans le stockage : {e}", permanent=True,
                            duration_ms=int((time.monotonic() - t0) * 1000))
        except Exception:
            _record_failure(sf, task_id, attempts, traceback.format_exc(limit=8), permanent=False,
                            duration_ms=int((time.monotonic() - t0) * 1000))
    return True


def _record_failure(sf: sessionmaker[Session], task_id: int, attempts: int, error: str, *, permanent: bool,
                    duration_ms: int, worker: str = "local", billed_ms: int | None = None) -> str:
    """Échec d'une tentative : "retry" (reprise dans 1, 5 ou 25 min), "failed" (définitif) ou "lost" (bail perdu)."""
    with sf() as s:
        task = lock_if_owned(s, task_id, attempts)
        if task is None:
            s.rollback()
            log.warning("tâche %s : bail perdu, échec ignoré", task_id)
            return "lost"
        final = fail(s, task, error, permanent=permanent)
        if final:
            on_final_failure(s, task)
            _safe_usage(s, task, duration_ms, worker=worker, billed_ms=billed_ms)
        s.commit()
        return "failed" if final else "retry"




def _loop(sf: sessionmaker[Session], kinds: Collection[TaskKind], handlers: dict[TaskKind, Handler],
          lease_s: int, poll_s: float) -> None:
    while not STOP.is_set():
        try:
            worked = process_one(sf, kinds, handlers, lease_s)
        except Exception:  # base pas encore migrée, connexion perdue… : on retente plus tard
            log.exception("boucle du worker")
            worked = False
        if not worked:
            STOP.wait(poll_s)


def _stop_on_sigterm() -> None:
    def stop(signum, frame):
        log.info("arrêt demandé : fin des tâches en cours, aucune nouvelle")
        STOP.set()
    signal.signal(signal.SIGTERM, stop)


def main(role: str) -> None:
    from clipfactory.db.session import session_factory
    from clipfactory.settings import get_settings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    if role == "gpu" and settings.worker_remote:
        from clipfactory.workers.remote import main as remote_main
        remote_main()          # PC ou RunPod en mode tirage : aucune connexion à la base
        return
    sf = session_factory()
    handlers = handlers_for(role)
    kinds = GPU_KINDS if role == "gpu" else IO_KINDS
    log.info("worker %s prêt pour %s", role, sorted(k.value for k in handlers))
    _stop_on_sigterm()
    if role == "gpu":
        _loop(sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
        return
    from clipfactory.mailer import deliver_loop
    from clipfactory.pipeline.cleanup import periodic

    from clipfactory.gpu_dispatch import loop as dispatch_loop

    # un thread par boucle, toutes sans fin : 6 boucles de fond (nettoyage, e-mails, alertes, GPU, agent, publications
    # TikTok)
    # + les boucles des tâches. Un thread de moins et la dernière boucle soumise ne démarre jamais.
    pool = ThreadPoolExecutor(settings.io_concurrency + BACKGROUND_LOOPS)
    pool.submit(periodic, sf)
    pool.submit(deliver_loop, sf)            # e-mails de la file (Brevo en prod, journaux ailleurs)
    pool.submit(watch, sf)                   # alertes de l'administrateur et ménage des tables de passage
    pool.submit(dispatch_loop, sf)           # calcul GPU : envoi à RunPod selon le mode (clip gpu mode)
    from clipfactory.agent.run import loop as agent_loop
    pool.submit(agent_loop, sf)              # passes de l'agent du compte Clipy.fr (choix, échéance, programmation)
    from clipfactory.social import loop as social_loop
    loops = [pool.submit(_loop, sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
             for _ in range(settings.io_concurrency)]
    loops.append(pool.submit(social_loop, sf))   # publications TikTok : l'envoi en cours finit avant l'arrêt
    STOP.wait()
    wait(loops)                              # tâches en cours terminées (jobs RunPod en vol : repris par le nouveau)
    log.info("worker %s arrêté proprement", role)
    pool.shutdown(wait=False, cancel_futures=True)
    os._exit(0)                              # boucles de fond en plein appel réseau : pas la peine de les attendre


if __name__ == "__main__":
    main(sys.argv[1])
