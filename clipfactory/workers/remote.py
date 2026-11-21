"""Worker GPU distant (spec D2) : calcule les étapes GPU sans accès à la base.

Le PC tire ses tâches par l'API des workers (CF_API_URL, jeton CF_WORKER_TOKEN) ; une machine RunPod reçoit les
siennes du répartiteur (gpu_dispatch.py) et passe aussi par `execute`. Les fichiers vont et viennent par le stockage
(clé R2 « workers »). Pendant un calcul, un signe de vie part toutes les BEAT_S secondes : il renouvelle le bail et
dit au mode hybride que le PC est là.
"""
import logging
import threading
import time
import traceback
from collections.abc import Callable, Collection

import httpx

from clipfactory import progress
from clipfactory.blobstore import StorageNotFound
from clipfactory.db.models import GPU_KINDS
from clipfactory.errors import PermanentError
from clipfactory.pipeline.steps import STEPS_VERSION, compute_job, roundtrip
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.remote")
BEAT_S = 20.0       # < 60 s : le mode hybride voit le PC présent pendant un long calcul
POLL_S = 5.0        # attente quand il n'y a rien à faire
SEND_TRIES = 5      # résultat déjà dans le stockage : on insiste avant d'abandonner


def execute(job: dict) -> dict:
    """Calcule une tâche reçue (`Job` de gpu_jobs) ; ne lève jamais."""
    if job.get("v") != STEPS_VERSION:
        return {"ok": False, "permanent": False,
                "message": f"tâche au format {job.get('v')}, image GPU au format {STEPS_VERSION} : "
                           "mettre à jour l'image GPU (docs/runpod.md)"}
    t0 = time.monotonic()
    try:
        result = roundtrip(compute_job(job["kind"], job["inputs"], job["task_id"]))
        return {"ok": True, "result": result, "compute_ms": int((time.monotonic() - t0) * 1000)}
    except PermanentError as e:
        return {"ok": False, "permanent": True, "message": str(e)}
    except StorageNotFound as e:
        return {"ok": False, "permanent": True, "message": f"objet introuvable dans le stockage : {e}"}
    except Exception:   # QuotaExceeded (Anthropic 429) compris : erreur ordinaire, réessayée par le serveur
        log.exception("tâche %s", job.get("task_id"))
        return {"ok": False, "permanent": False, "message": traceback.format_exc(limit=8)}


class ApiUnavailable(Exception):
    """API injoignable ou en erreur passagère (réseau, 5xx, 429)."""


class ApiRefused(Exception):
    """Jeton de worker refusé (401/403), ou redirection : CF_API_URL doit viser l'adresse canonique
    (https://www.clipy.fr/backend), httpx ne suit pas les redirections et le worker ne les suit pas en silence."""


class ApiClient:
    def __init__(self, http: httpx.Client):
        self.http = http

    @classmethod
    def from_settings(cls) -> "ApiClient":
        from clipfactory.gpu_state import default_worker_name
        settings = get_settings()
        if not settings.worker_token:
            raise SystemExit("CF_WORKER_TOKEN manquant (voir .env.gpu.example)")
        return cls(httpx.Client(base_url=settings.api_url, timeout=60, headers={
            "Authorization": f"Bearer {settings.worker_token}", "X-Worker-Name": default_worker_name()}))

    def _post(self, path: str, body: dict) -> httpx.Response:
        try:
            r = self.http.post(path, json=body)
        except httpx.HTTPError as e:
            raise ApiUnavailable(f"{path} : {e}") from e
        if r.status_code in (401, 403):
            raise ApiRefused(f"{path} : {r.status_code}, jeton refusé (CF_WORKER_TOKEN)")
        if r.is_redirect:
            raise ApiRefused(f"{path} : redirection {r.status_code} vers {r.headers.get('location')}, "
                             "CF_API_URL doit être l'adresse finale (https://www.clipy.fr/backend)")
        if r.status_code >= 500 or r.status_code == 429:
            raise ApiUnavailable(f"{path} : {r.status_code}")
        return r

    def claim(self, kinds: Collection) -> dict | None:
        body: dict = {"kinds": sorted(str(k) for k in kinds)}
        if get_settings().worker_agent_only:
            body["agent_only"] = True
        r = self._post("/workers/claim", body)
        if r.status_code == 204:
            return None
        if 400 <= r.status_code < 500:
            raise ApiRefused(f"/workers/claim : {r.status_code}, vérifier CF_API_URL ({self.http.base_url}), "
                             "attendu https://www.clipy.fr/backend")
        r.raise_for_status()
        return r.json()

    def heartbeat(self, task_id: int, attempts: int, progress: dict | None = None) -> bool:
        body = {"task_id": task_id, "attempts": attempts}
        if progress:
            body["progress"] = progress           # avancement réel de l'étape (E3)
        r = self._post("/workers/heartbeat", body)
        if r.status_code == 409:
            return False
        r.raise_for_status()
        return True

    def complete(self, task_id: int, attempts: int, result: dict) -> str:
        r = self._post("/workers/complete", {"task_id": task_id, "attempts": attempts, "result": result})
        if r.status_code == 409:
            return "lost"
        if 400 <= r.status_code < 500:
            # corps trop gros (413), invalide (422), mauvaise adresse (404) : un recalcul n'y changerait rien
            log.error("tâche %s : résultat refusé par l'API (%s)", task_id, r.status_code)
            return self.fail(task_id, attempts, f"résultat refusé par l'API : {r.status_code}", permanent=True)
        r.raise_for_status()
        return r.json()["status"]

    def fail(self, task_id: int, attempts: int, error: str, permanent: bool) -> str:
        r = self._post("/workers/fail", {"task_id": task_id, "attempts": attempts, "error": error[:20000],
                                         "permanent": permanent})
        if r.status_code == 409:
            return "lost"
        r.raise_for_status()
        return r.json()["status"]


class RemoteBeat:
    """Signe de vie toutes les `every_s` secondes tant que la tâche tourne ; s'arrête si le bail est perdu."""

    def __init__(self, client: ApiClient, task_id: int, attempts: int, every_s: float):
        self.client, self.task_id, self.attempts, self.every_s = client, task_id, attempts, every_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self.every_s):
            try:
                p = progress.last()
                alive = (self.client.heartbeat(self.task_id, self.attempts, p) if p
                         else self.client.heartbeat(self.task_id, self.attempts))
                if not alive:
                    log.warning("tâche %s reprise ailleurs : le résultat sera ignoré", self.task_id)
                    return
            except Exception:  # un raté de signe de vie ne doit pas tuer le calcul
                log.exception("signe de vie")

    def __enter__(self) -> "RemoteBeat":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


def _send(call: Callable[[], str]) -> str | None:
    for attempt in range(SEND_TRIES):
        try:
            return call()
        except ApiUnavailable as e:
            log.warning("envoi du résultat impossible (%s), nouvel essai", e)
            time.sleep(min(60, 5 * 2 ** attempt))
    log.error("résultat non transmis : la tâche sera reprise à l'expiration de son bail")
    return None


def process_remote(client: ApiClient, kinds: Collection = GPU_KINDS, beat_s: float = BEAT_S) -> bool:
    """Une tâche : réserver, calculer (avec signes de vie), rendre le résultat ou l'échec. False s'il n'y avait rien."""
    job = client.claim(kinds)
    if job is None:
        return False
    progress.use(lambda p: None)          # avancement gardé (progress.last) et envoyé avec le signe de vie
    try:
        with RemoteBeat(client, job["task_id"], job["attempts"], beat_s):
            out = execute(job)
    finally:
        progress.use(None)
    if out["ok"]:
        outcome = _send(lambda: client.complete(job["task_id"], job["attempts"], out["result"]))
    else:
        outcome = _send(lambda: client.fail(job["task_id"], job["attempts"], out["message"], out["permanent"]))
    log.info("tâche %s (%s) : %s", job["task_id"], job["kind"], outcome)
    return True


def main() -> None:
    settings = get_settings()
    client = ApiClient.from_settings()
    log.info("worker GPU distant prêt (%s), sans accès à la base", settings.api_url)
    while True:
        try:
            worked = process_remote(client)
        except ApiRefused as e:
            log.error("API refusée : %s ; nouvel essai dans 60 s", e)
            time.sleep(60)
            worked = False
        except ApiUnavailable as e:
            log.warning("API injoignable : %s", e)
            worked = False
        except Exception:
            log.exception("worker distant")
            worked = False
        if not worked:
            time.sleep(POLL_S)
