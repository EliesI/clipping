"""API des workers GPU distants (spec D2 §2) : réserver une tâche avec ses entrées, renouveler le bail, rendre le
résultat ou l'échec. Jeton de worker exigé (Authorization: Bearer …), comparé en temps constant ; un jeton par type
de machine (local : PC, runpod : machine RunPod en mode tirage). Les fichiers ne passent jamais par ici : ils vont
au stockage. En prod : https://www.clipy.fr/backend/workers/*, envoyé par Caddy directement à l'API."""
import hmac
import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import gpu_jobs
from clipfactory.db.models import GPU_KINDS, TaskKind
from clipfactory.gpu_state import get_mode, touch_worker
from clipfactory.pipeline.steps import RUNPOD_KINDS
from clipfactory.settings import get_settings

router = APIRouter(prefix="/workers")


def get_sf() -> sessionmaker[Session]:
    from clipfactory.db.session import session_factory
    return session_factory()


def worker_kind(request: Request) -> str:
    """Type de machine du jeton présenté ; 401 sans jeton valable (FastAPI lit le corps avant de résoudre les dépendances : la taille est limitée par Caddy)."""
    settings = get_settings()
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip().encode()
    found = None
    for kind, token in (("local", settings.worker_token_local), ("runpod", settings.worker_token_runpod)):
        if token and hmac.compare_digest(given, token.encode()):
            found = kind
    if found is None:
        raise HTTPException(401, "jeton de worker requis")
    return found


SfDep = Annotated[sessionmaker, Depends(get_sf)]
KindDep = Annotated[str, Depends(worker_kind)]


def _seen(sf: sessionmaker, request: Request, kind: str, *, keep_agent: bool = True) -> None:
    """Signe de vie ; `keep_agent` : un PC vu réservé à l'agent (à sa dernière réservation) le reste."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "", request.headers.get("x-worker-name", ""))[:40] or kind
    with sf() as s:
        touch_worker(s, name, kind, keep_agent=keep_agent)
        s.commit()


class ClaimIn(BaseModel):
    kinds: list[TaskKind] = Field(default_factory=lambda: sorted(GPU_KINDS))
    agent_only: bool = False        # le PC ne prend que les tâches de l'agent (refusé pour RunPod)

    @field_validator("kinds")
    @classmethod
    def _gpu_only(cls, value: list[TaskKind]) -> list[TaskKind]:
        if not value or not set(value) <= GPU_KINDS:
            raise ValueError("types de tâches GPU seulement : " + ", ".join(sorted(GPU_KINDS)))
        return value


class TaskRef(BaseModel):
    task_id: int
    attempts: int = Field(ge=1)


class HeartbeatIn(TaskRef):
    progress: dict[str, Any] | None = None      # avancement réel de l'étape (E3), facultatif


class CompleteIn(TaskRef):
    result: dict[str, Any]


class FailIn(TaskRef):
    error: str = Field(max_length=20000)
    permanent: bool = False


@router.post("/claim")
def claim(body: ClaimIn, kind: KindDep, request: Request, sf: SfDep):
    # PC réservé à l'agent : vu `agent`, pas `local` (le mode hybride lui enverrait sinon les tâches des clients)
    _seen(sf, request, "agent" if body.agent_only and kind == "local" else kind, keep_agent=False)
    kinds = set(body.kinds)
    runpod = kind == "runpod"
    if runpod and body.agent_only:      # les tâches de l'agent sont réservées au PC
        return Response(status_code=204)
    if runpod:      # RunPod : ni téléchargement YouTube ni tâche réservée au PC
        kinds &= RUNPOD_KINDS
    with sf() as s:     # mode runpod : le PC ne prend que les liens YouTube (le reste part sur RunPod)
        youtube_only = not runpod and get_mode(s) == "runpod"
    job = gpu_jobs.claim_job(sf, kinds, get_settings().remote_lease_s, worker=kind, runpod=runpod,
                             youtube_only=youtube_only, agent_only=body.agent_only)
    if job is None:
        return Response(status_code=204)
    return job.model_dump()


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, kind: KindDep, request: Request, sf: SfDep) -> dict:
    _seen(sf, request, kind)
    lease_s = get_settings().remote_lease_s
    if not gpu_jobs.heartbeat_job(sf, body.task_id, body.attempts, lease_s):
        raise HTTPException(409, "bail perdu : tâche reprise ailleurs")
    if body.progress:
        gpu_jobs.progress_job(sf, body.task_id, body.attempts, body.progress)
    return {"lease_s": lease_s}


@router.post("/complete")
def complete(body: CompleteIn, kind: KindDep, request: Request, sf: SfDep) -> dict:
    _seen(sf, request, kind)
    outcome = gpu_jobs.complete_job(sf, body.task_id, body.attempts, body.result, worker=kind)
    if outcome == "lost":
        raise HTTPException(409, "bail perdu : résultat ignoré")
    return {"status": outcome}


@router.post("/fail")
def fail(body: FailIn, kind: KindDep, request: Request, sf: SfDep) -> dict:
    _seen(sf, request, kind)
    outcome = gpu_jobs.fail_job(sf, body.task_id, body.attempts, body.error, body.permanent, worker=kind)
    if outcome == "lost":
        raise HTTPException(409, "bail perdu : résultat ignoré")
    return {"status": outcome}
