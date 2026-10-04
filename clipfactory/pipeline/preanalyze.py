"""Étape preanalyze : vidéo longue → moments proposés pour l'écran de choix (détection E1). Implémentée en tâche 5."""
from sqlalchemy.orm import Session

from clipfactory.db.models import Task
from clipfactory.errors import PermanentError


def preanalyze(s: Session, task: Task) -> None:
    raise PermanentError("pré-analyse pas encore disponible")
