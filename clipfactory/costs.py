"""Coût de chaque tâche terminée : durée, GPU (RunPod : temps facturé × CF_RUNPOD_EUR_PER_SECOND ; PC :
durée × CF_LOCAL_GPU_EUR_PER_HOUR, 0 par défaut), cerveau (jetons × tarifs de config/costs.yaml). Une ligne
usage_cost par tâche, écrite dans la transaction qui la termine."""
import logging
from collections import Counter
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_BILLED_KINDS, BrainCall, Clip, Task, TaskKind, UsageCost, Video
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)

class ModelRate(BaseModel):
    input_usd_per_mtok: float
    output_usd_per_mtok: float


class Costs(BaseModel):
    usd_eur: float = 0.86
    brain: dict[str, ModelRate] = {}


@lru_cache(maxsize=4)
def load_costs(config_dir: Path) -> Costs:
    path = config_dir / "costs.yaml"
    if not path.exists():
        log.warning("%s absent : coût du cerveau compté à 0", path)
        return Costs()
    try:
        return Costs.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("%s invalide, coût du cerveau compté à 0 : %s", path, e)
        return Costs()


def brain_eur(costs: Costs, model: str | None, input_tokens: int | None, output_tokens: int | None) -> float:
    rate = costs.brain.get(model or "")
    if rate is None:
        if model:
            log.warning("tarif inconnu pour le modèle %s : coût compté à 0", model)
        return 0.0
    usd = ((input_tokens or 0) * rate.input_usd_per_mtok + (output_tokens or 0) * rate.output_usd_per_mtok) / 1e6
    return usd * costs.usd_eur


def gpu_cost(kind: str, duration_ms: int, worker: str, billed_ms: int | None) -> float:
    """Coût GPU d'une tâche : RunPod = temps facturé (executionTime) × tarif à la seconde ; PC = durée × tarif à
    l'heure (électricité) ; étapes du worker io : 0."""
    if TaskKind(kind) not in GPU_BILLED_KINDS:
        return 0.0
    settings = get_settings()
    if worker == "runpod":
        return (billed_ms or 0) / 1000 * settings.runpod_eur_per_second
    return duration_ms / 3_600_000 * settings.local_gpu_eur_per_hour


def record_usage(s: Session, task: Task, duration_ms: int, *, worker: str = "local",
                 billed_ms: int | None = None) -> UsageCost:
    settings = get_settings()
    costs = load_costs(settings.config_dir)
    video_id = task.video_id
    if video_id is None and task.clip_id is not None:
        clip = s.get(Clip, task.clip_id)
        video_id = clip.video_id if clip is not None else None
    video = s.get(Video, video_id) if video_id is not None else None
    calls = s.scalars(select(BrainCall).where(BrainCall.task_id == task.id)).all()
    row = UsageCost(
        task_id=task.id, user_id=video.owner_id if video is not None else None, video_id=video_id,
        clip_id=task.clip_id, kind=task.kind, duration_ms=duration_ms, worker=worker, billed_ms=billed_ms,
        gpu_eur=gpu_cost(task.kind, duration_ms, worker, billed_ms),
        brain_model=Counter(c.model for c in calls).most_common(1)[0][0] if calls else None,
        brain_input_tokens=sum(c.input_tokens or 0 for c in calls),
        brain_output_tokens=sum(c.output_tokens or 0 for c in calls),
        brain_eur=sum(brain_eur(costs, c.model, c.input_tokens, c.output_tokens) for c in calls))
    s.add(row)
    s.flush()
    return row
