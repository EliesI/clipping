"""Appels au cerveau depuis une tâche : débit maximum, journal brain_call, validation avec une seule relance."""
from datetime import datetime, timedelta

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.db.models import BrainCall, Task
from clipfactory.errors import InvalidBrainResponse, QuotaExceeded
from clipfactory.queue import utcnow


def check_rate(s: Session, limit_per_hour: int, now: datetime | None = None) -> None:
    """Garde du quota pour l'usage interactif : au plus `limit_per_hour` appels sur une heure glissante."""
    now = now or utcnow()
    recent = s.scalars(select(BrainCall.created_at).where(BrainCall.created_at >= now - timedelta(hours=1))
                       .order_by(BrainCall.created_at)).all()
    if len(recent) >= limit_per_hour:
        # plafond à 0 sans appel récent : on attend une heure, comme pour un plafond atteint
        raise QuotaExceeded((recent[0] if recent else now) + timedelta(hours=1), "débit maximum du cerveau atteint")


def _log(s: Session, row: BrainCall) -> None:
    """Journal dans sa propre session, validé aussitôt : survit au rollback de la tâche et compte dans le débit."""
    with Session(s.get_bind(), expire_on_commit=False) as log:
        log.add(row)
        log.commit()


def _call(s: Session, task: Task | None, brain: Brain, stage: str, prompt: str, prompt_version: str,
          schema: dict) -> dict:
    try:
        r = brain.complete_json(prompt, schema)
    except Exception as e:
        _log(s, BrainCall(task_id=task.id if task else None, stage=stage, backend=brain.backend, model=brain.model,
                          prompt_version=prompt_version, duration_ms=0, ok=False, error=str(e)[:2000]))
        raise
    _log(s, BrainCall(task_id=task.id if task else None, stage=stage, backend=brain.backend, model=r.model,
                      prompt_version=prompt_version, duration_ms=r.duration_ms, input_tokens=r.input_tokens,
                      output_tokens=r.output_tokens, ok=True))
    return r.data


def ask_validated[M: BaseModel](s: Session, task: Task | None, brain: Brain, *, stage: str, prompt: str,
                                prompt_version: str, model: type[M], limit_per_hour: int,
                                schema: dict | None = None) -> M:
    """`schema` (celui de `model` par défaut) est celui demandé au cerveau ; `model` valide la réponse. `task` : None pour
    un appel hors tâche (bouton du site)."""
    schema = schema or model.model_json_schema()
    check_rate(s, limit_per_hour)
    data = _call(s, task, brain, stage, prompt, prompt_version, schema)
    try:
        return model.model_validate(data)
    except ValidationError as first:
        retry = (f"{prompt}\n\nTa réponse précédente était invalide :\n{first}\n"
                 "Renvoie une réponse complète qui respecte exactement le schéma demandé.")
        check_rate(s, limit_per_hour)
        data = _call(s, task, brain, stage, retry, prompt_version, schema)
        try:
            return model.model_validate(data)
        except ValidationError as second:
            raise InvalidBrainResponse(f"réponse du cerveau invalide deux fois : {second}") from second
