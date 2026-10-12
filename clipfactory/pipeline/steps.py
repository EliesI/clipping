"""Étapes GPU en trois temps (spec D2 §2) : entrées lues en base par le serveur (`build_inputs`), calcul sans base sur
un worker GPU (`compute`, fichiers par le stockage), application du résultat en base par le serveur (`apply_result`).

Entrées et résultats sont des JSON : le worker local les fait passer par json (`run_local`) pour se comporter
exactement comme un worker distant (PC par l'API des workers, RunPod par le répartiteur). STEPS_VERSION change
quand la forme des entrées ou des résultats change : l'image GPU doit alors être mise à jour.

Résultat immédiat : `build_inputs` peut renvoyer `{"immediate": résultat}` quand aucun calcul GPU n'est nécessaire
(ajustement d'un passage, par exemple) ; le résultat est alors appliqué tout de suite, sans worker GPU.
"""
import importlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from types import SimpleNamespace

from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, Task, TaskKind
from clipfactory.workspace import workspace

STEPS_VERSION = 2

# types qu'une machine RunPod peut calculer : le téléchargement YouTube reste sur le PC (IP de datacenter bloquées),
# comme les pré-analyses marquées `pc_only` (filtrées par queue.claim)
RUNPOD_KINDS: frozenset[TaskKind] = GPU_KINDS - {TaskKind.INGEST_REMOTE}

STEP_MODULES: dict[TaskKind, str] = {
    TaskKind.INGEST_REMOTE: "clipfactory.pipeline.ingest_remote",
    TaskKind.PREANALYZE: "clipfactory.pipeline.preanalyze",
    TaskKind.TRANSCRIBE: "clipfactory.pipeline.transcribe",
    TaskKind.REFINE: "clipfactory.pipeline.refine",
    TaskKind.ANALYZE: "clipfactory.pipeline.analyze.handler",
    TaskKind.RENDER: "clipfactory.pipeline.render.handler",
    TaskKind.QA: "clipfactory.pipeline.qa",
}


@dataclass(frozen=True)
class Step:
    build_inputs: Callable[[Session, Task], dict]
    compute: Callable[..., dict]
    apply_result: Callable[[Session, Task, dict], None]


def step(kind: TaskKind | str) -> Step:
    return _step(TaskKind(kind))


@cache
def _step(kind: TaskKind) -> Step:   # clé normalisée : "refine" et TaskKind.REFINE n'ont pas la même clé de cache
    module = importlib.import_module(STEP_MODULES[kind])
    return Step(module.build_inputs, module.compute, module.apply_result)


def roundtrip(data: dict) -> dict:
    """Copie JSON de ce qui traverse l'API ou RunPod ; échoue tôt sur une valeur non sérialisable."""
    return json.loads(json.dumps(data, ensure_ascii=False))


def run_local(s: Session, task: Task, build_inputs: Callable, compute: Callable, apply_result: Callable,
              **compute_kwargs) -> None:
    """Les trois temps à la suite, dans le worker branché sur la base (développement, tests)."""
    inputs = roundtrip(build_inputs(s, task))
    if "immediate" in inputs:
        apply_result(s, task, inputs["immediate"])
        return
    with workspace(task) as ws:
        result = roundtrip(compute(inputs, ws, **compute_kwargs))
    apply_result(s, task, result)


def compute_job(kind: TaskKind | str, inputs: dict, task_id: int) -> dict:
    """Calcul d'une tâche sur un worker distant : dossier de travail jetable, aucune base."""
    if "immediate" in inputs:
        return inputs["immediate"]
    with workspace(SimpleNamespace(id=task_id)) as ws:
        return step(kind).compute(inputs, ws)
