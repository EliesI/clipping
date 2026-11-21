"""Répartiteur RunPod (spec D2 §3), fil du worker-io : selon le mode GPU, réserve les tâches GPU prêtes et les envoie
au point d'accès RunPod Serverless (au plus CF_RUNPOD_MAX_INFLIGHT en vol), suit leur statut, renouvelle leur bail,
puis applique le résultat (même logique que POST /workers/complete) ou l'échec (reprises 1, 5, 25 min).

Modes : runpod = tout part sur RunPod ; local = rien (le PC tire ses tâches) ; hybride = RunPod seulement si le PC
n'a pas donné signe de vie depuis 60 s, ou en renfort au-delà de 3 tâches GPU prêtes (sans les tâches réservées au
PC ni les REFINE au résultat immédiat, voir gpu_state.ready_count). Jamais de téléchargement YouTube ni de tâche
`pc_only` (YouTube bloque les IP de datacenter). Les tâches en vol sont dans la table gpu_job : un worker-io
redémarré reprend leur suivi.
"""
import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import gpu_jobs, gpu_state
from clipfactory.alerts import admin_alert
from clipfactory.db.models import GpuJob
from clipfactory.pipeline.steps import RUNPOD_KINDS
from clipfactory.queue import utcnow
from clipfactory.runpod_api import RunPodClient, RunPodNotFound, RunPodUnavailable, from_settings
from clipfactory.settings import get_settings
from clipfactory.shutdown import STOP

log = logging.getLogger("clipfactory.gpu_dispatch")
HYBRID_BACKLOG = 3                       # hybride : au-delà, RunPod vient en renfort du PC
DOWN_RETRY = timedelta(seconds=60)       # RunPod injoignable : nouvel envoi au plus tôt 60 s après
DOWN_ALERT = timedelta(minutes=5)        # mode runpod : alerte si RunPod reste injoignable 5 min
BILLING_EVERY = timedelta(hours=1)       # relecture de la facture RunPod
RUNNING = ("IN_QUEUE", "IN_PROGRESS")
ENDED_BADLY = ("FAILED", "CANCELLED", "TIMED_OUT")
# délai d'exécution RunPod par type (sinon CF_RUNPOD_EXECUTION_TIMEOUT_S) : une pré-analyse de rediff de plusieurs
# heures (audio HLS, Whisper, Opus) peut dépasser 30 min
EXECUTION_TIMEOUT_S = {"preanalyze": 7200}      # 2 h : une rediff de 8 h et plus


def execution_timeout_s(kind: str) -> int:
    return EXECUTION_TIMEOUT_S.get(kind, get_settings().runpod_execution_timeout_s)


def should_send(mode: str, local_alive: bool, backlog: int) -> bool:
    return mode == "runpod" or (mode == "hybride" and (not local_alive or backlog > HYBRID_BACKLOG))


class Dispatcher:
    def __init__(self, sf: sessionmaker[Session], client: RunPodClient):
        self.sf, self.client = sf, client
        # deux états de panne séparés : un /status qui répond ne dit rien de /run (point d'accès faux, file pleine…)
        self.down_since: datetime | None = None          # /run injoignable depuis
        self.retry_at: datetime | None = None            # /run : prochain essai
        self.status_down_since: datetime | None = None   # /status injoignable depuis
        self.last_billing: datetime | None = None

    def tick(self, now: datetime | None = None) -> int:
        """Un tour : suivi des tâches en vol, puis envois selon le mode. Renvoie le nombre de tâches envoyées."""
        now = now or utcnow()
        with self.sf() as s:
            mode = gpu_state.get_mode(s)
        self.poll(mode, now)
        with self.sf() as s:
            alive = gpu_state.local_alive(s, now)
            backlog = gpu_state.ready_count(s, now)
            inflight = s.scalar(select(func.count()).select_from(GpuJob))
        sent = 0
        if should_send(mode, alive, backlog) and (self.retry_at is None or now >= self.retry_at):
            sent = self.send(inflight, mode, now)
        self.sync_billing(now)
        return sent

    def send(self, inflight: int, mode: str, now: datetime) -> int:
        settings = get_settings()
        sent = 0
        while inflight + sent < settings.runpod_max_inflight:
            job = gpu_jobs.claim_job(self.sf, RUNPOD_KINDS, settings.lease_seconds, worker="runpod", runpod=True)
            if job is None:
                break
            try:
                runpod_id = self.client.run(job.model_dump(), execution_timeout_s(job.kind))
            except (RunPodUnavailable, RunPodNotFound, ValueError) as e:
                # injoignable, point d'accès inconnu (CF_RUNPOD_ENDPOINT_ID faux : 404) ou réponse non JSON
                gpu_jobs.release_job(self.sf, job.task_id, job.attempts)   # sans compter de tentative
                self._down(mode, f"{type(e).__name__} : {e}", now)
                break
            with self.sf() as s:
                s.add(GpuJob(task_id=job.task_id, attempts=job.attempts, kind=job.kind, runpod_id=runpod_id))
                s.commit()
            log.info("tâche %s (%s) envoyée à RunPod : %s", job.task_id, job.kind, runpod_id)
            self._run_up()
            sent += 1
        return sent

    def poll(self, mode: str, now: datetime) -> None:
        lease_s = get_settings().lease_seconds
        with self.sf() as s:
            rows = [(j.task_id, j.attempts, j.runpod_id) for j in s.scalars(select(GpuJob).order_by(GpuJob.task_id))]
        for task_id, attempts, runpod_id in rows:
            try:
                st = self.client.status(runpod_id)
            except RunPodNotFound:
                gpu_jobs.fail_job(self.sf, task_id, attempts, "RunPod : travail introuvable (résultat expiré ?)",
                                  False, worker="runpod")
                self._forget(task_id)
                continue
            except RunPodUnavailable as e:
                gpu_jobs.heartbeat_job(self.sf, task_id, attempts, lease_s)    # la machine travaille peut-être
                self._status_down(mode, str(e), now)
                continue
            self.status_down_since = None
            status, billed = st.get("status"), st.get("executionTime")
            if status in RUNNING:
                if not gpu_jobs.heartbeat_job(self.sf, task_id, attempts, lease_s):
                    log.warning("tâche %s reprise ailleurs : travail RunPod %s annulé", task_id, runpod_id)
                    self._cancel(runpod_id)
                    self._forget(task_id)
                elif isinstance(st.get("output"), dict) and "step" in st["output"]:   # progress_update (E3)
                    gpu_jobs.progress_job(self.sf, task_id, attempts, st["output"])
            elif status == "COMPLETED":
                out = st.get("output") or {}
                if out.get("ok"):
                    gpu_jobs.complete_job(self.sf, task_id, attempts, out.get("result") or {}, worker="runpod",
                                          billed_ms=billed)
                else:
                    gpu_jobs.fail_job(self.sf, task_id, attempts, out.get("message") or "RunPod : réponse sans "
                                      "résultat", bool(out.get("permanent")), worker="runpod", billed_ms=billed)
                self._forget(task_id)
            elif status in ENDED_BADLY:
                gpu_jobs.fail_job(self.sf, task_id, attempts, f"RunPod {status} : {st.get('error') or 'sans détail'}",
                                  False, worker="runpod", billed_ms=billed)
                self._forget(task_id)

    def sync_billing(self, now: datetime) -> None:
        """Relit la facture RunPod au plus une fois par heure (rapprochement de `clip usage --runpod`)."""
        if self.last_billing is not None and now - self.last_billing < BILLING_EVERY:
            return
        self.last_billing = now
        from clipfactory import runpod_billing
        try:
            runpod_billing.sync(self.sf, self.client, now)
        except Exception:      # API de facturation en panne ou format changé : le calcul continue
            log.exception("facture RunPod non relue")

    def _forget(self, task_id: int) -> None:
        with self.sf() as s:
            s.execute(delete(GpuJob).where(GpuJob.task_id == task_id))
            s.commit()

    def _cancel(self, runpod_id: str) -> None:
        try:
            self.client.cancel(runpod_id)
        except (RunPodUnavailable, RunPodNotFound):
            pass

    def _run_up(self) -> None:
        """Seul un /run réussi remet l'envoi en service (un /status qui répond ne prouve rien pour /run)."""
        if self.down_since is not None:
            log.info("RunPod de nouveau joignable")
        self.down_since = self.retry_at = None

    def _down(self, mode: str, error: str, now: datetime) -> None:
        """/run en échec : nouvel envoi au plus tôt dans 60 s."""
        if self.down_since is None:
            self.down_since = now
            log.warning("RunPod injoignable : %s", error)
        self.retry_at = now + DOWN_RETRY
        self._alert(mode, self.down_since, error, now)

    def _status_down(self, mode: str, error: str, now: datetime) -> None:
        if self.status_down_since is None:
            self.status_down_since = now
            log.warning("RunPod injoignable (suivi) : %s", error)
        self._alert(mode, self.status_down_since, error, now)

    def _alert(self, mode: str, since: datetime, error: str, now: datetime) -> None:
        if mode == "runpod" and now - since >= DOWN_ALERT:
            minutes = int((now - since).total_seconds() // 60)
            with self.sf() as s:
                if gpu_state.agent_alive(s, now):      # PC réservé à l'agent : il ne prendrait pas les tâches clients
                    fallback = ("Le worker du PC ne sert que l'agent (CF_WORKER_AGENT_ONLY) : pas de bascule possible "
                                "sur le PC tant qu'il tourne ainsi.")
                else:
                    fallback = "Bascule possible sur le PC : docker compose exec api clip gpu mode local (ou hybride)."
                admin_alert(s, "runpod_down", f"RunPod injoignable depuis {minutes} min ({error[:500]}). Les tâches "
                                              f"GPU attendent. {fallback}")
                s.commit()


def loop(sf: sessionmaker[Session], interval_s: float | None = None) -> None:
    settings = get_settings()
    client = from_settings()
    if client is None:
        log.info("RunPod non configuré (CF_RUNPOD_API_KEY, CF_RUNPOD_ENDPOINT_ID) : seul le PC calcule")
        return
    dispatcher = Dispatcher(sf, client)
    log.info("répartiteur RunPod prêt (point d'accès %s)", client.endpoint_id)
    while not STOP.is_set():       # arrêt du worker : le nouveau worker reprend les tâches en vol (table gpu_job)
        try:
            dispatcher.tick()
        except Exception:   # base pas encore migrée, connexion perdue… : on retente au tour suivant
            log.exception("répartiteur GPU")
        STOP.wait(interval_s or settings.dispatch_interval_s)
