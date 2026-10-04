"""Associe chaque type de tâche à son handler.

Imports paresseux : l'image légère n'a pas torch, et un module n'est chargé qu'à la première tâche de son type.
Les modules sont créés par les tâches 6 à 19 du plan.
"""
import importlib
from collections.abc import Callable
from functools import cache
from typing import Literal

from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, IO_KINDS, Task, TaskKind

Handler = Callable[[Session, Task], None]

HANDLER_PATHS: dict[TaskKind, str] = {
    TaskKind.INGEST: "clipfactory.pipeline.ingest:ingest",
    TaskKind.INGEST_REMOTE: "clipfactory.pipeline.ingest_remote:ingest_remote",
    TaskKind.PREANALYZE: "clipfactory.pipeline.preanalyze:preanalyze",
    TaskKind.TRANSCRIBE: "clipfactory.pipeline.transcribe:transcribe",
    TaskKind.SELECT: "clipfactory.pipeline.select:select_moments",
    TaskKind.METADATA: "clipfactory.pipeline.metadata:write_metadata",
    TaskKind.REFINE: "clipfactory.pipeline.refine:refine",
    TaskKind.ANALYZE: "clipfactory.pipeline.analyze.handler:analyze",
    TaskKind.RENDER: "clipfactory.pipeline.render.handler:render",
    TaskKind.QA: "clipfactory.pipeline.qa:qa",
    TaskKind.CLEANUP: "clipfactory.pipeline.cleanup:cleanup",
}


@cache
def resolve(path: str) -> Handler:
    module, name = path.split(":")
    return getattr(importlib.import_module(module), name)


def _lazy(path: str) -> Handler:
    def handler(s: Session, task: Task) -> None:
        resolve(path)(s, task)
    return handler


def handlers_for(role: Literal["gpu", "io"]) -> dict[TaskKind, Handler]:
    kinds = GPU_KINDS if role == "gpu" else IO_KINDS
    return {k: _lazy(HANDLER_PATHS[k]) for k in kinds}
