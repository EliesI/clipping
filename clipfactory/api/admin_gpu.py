"""Routes d'administration du calcul GPU (ligne de commande `clip`, jeton d'administration) : état et mode,
facture RunPod rapprochée ; banc d'essai (tâche 10)."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from clipfactory import gpu_state, runpod_billing
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.settings import get_settings

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class ModeIn(BaseModel):
    mode: Literal["runpod", "local", "hybride"]


@router.get("/gpu")
def gpu_status(s: SessionDep) -> dict:
    return gpu_state.status(s)


@router.put("/gpu/mode")
def set_gpu_mode(body: ModeIn, s: SessionDep) -> dict:
    settings = get_settings()
    if body.mode != "local" and not (settings.runpod_api_key and settings.runpod_endpoint_id):
        raise HTTPException(409, "RunPod non configuré (CF_RUNPOD_API_KEY, CF_RUNPOD_ENDPOINT_ID)")
    gpu_state.set_mode(s, body.mode)
    s.commit()
    return gpu_state.status(s)


@router.get("/runpod-billing")
def runpod_bill(s: SessionDep, since: date | None = None) -> dict:
    return runpod_billing.report(s, since)
