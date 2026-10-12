"""Routes d'administration du calcul GPU (ligne de commande `clip`, jeton d'administration) : état et mode,
facture RunPod rapprochée ; banc d'essai (tâche 10)."""
import uuid
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from clipfactory import bench, credits, gpu_state, runpod_billing
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.settings import get_settings
from clipfactory.storage import UPLOAD_EXTS, upload_key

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


class BenchIn(BaseModel):
    email: str = "bench@clipy.fr"
    filename: str = Field(min_length=1, max_length=255)


class BenchStartIn(BaseModel):
    email: str = "bench@clipy.fr"
    upload_key: str = Field(max_length=200)
    duration_s: float = Field(gt=0)
    profile: str = "default"
    title: str | None = Field(None, max_length=255)


@router.post("/bench")
def bench_prepare(body: BenchIn, s: SessionDep) -> dict:
    """Compte technique et clé d'envoi : la commande envoie ensuite le fichier dans le stockage."""
    ext = Path(body.filename).suffix.lower().lstrip(".")
    if ext not in UPLOAD_EXTS:
        raise HTTPException(415, f"format refusé (accepté : {', '.join(UPLOAD_EXTS)})")
    try:
        user = bench.bench_user(s, body.email)
    except bench.BenchRefused as e:
        raise HTTPException(400, str(e)) from None
    s.commit()
    return {"user_id": user.id, "upload_key": upload_key(user.id, f"{uuid.uuid4().hex}.{ext}")}


@router.post("/bench/start", status_code=201)
def bench_start(body: BenchStartIn, s: SessionDep) -> dict:
    """Vidéo créée comme depuis le site : recherche des moments si la source dépasse un clip, sinon clip direct."""
    try:
        video = bench.start(s, body.email, body.upload_key, body.duration_s, body.profile, body.title)
    except bench.BenchRefused as e:
        raise HTTPException(400, str(e)) from None
    except credits.InsufficientCredits as e:      # impossible sur un compte sans limite, gardé par prudence
        raise HTTPException(400, str(e)) from None
    s.commit()
    return {"video_id": video.id, "state": video.state, "credits": video.credits_reserved,
            "minutes": video.minutes_reserved}


@router.post("/bench/{video_id}/choose", status_code=201)
def bench_choose(video_id: int, s: SessionDep) -> dict:
    """Écran de choix simulé : un passage par moment coché d'office."""
    try:
        created = bench.choose_prechecked(s, video_id)
    except bench.BenchRefused as e:
        raise HTTPException(400, str(e)) from None
    s.commit()
    return {"created": created}


@router.get("/bench/{video_id}")
def bench_report(video_id: int, s: SessionDep) -> dict:
    rep = bench.report(s, video_id)
    if rep is None:
        raise HTTPException(404, "vidéo inconnue")
    return rep
