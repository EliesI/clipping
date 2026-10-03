"""Erreurs qui pilotent la file d'attente : réessayer, abandonner, ou attendre le quota."""
from datetime import datetime


class PermanentError(Exception):
    """Ne pas réessayer : vidéo privée, fichier illisible, réponse du cerveau invalide deux fois."""


class BrainError(Exception):
    """Erreur passagère du cerveau (réseau, délai dépassé, réponse inexploitable)."""


class QuotaExceeded(Exception):
    """Quota ou débit du cerveau atteint : la tâche attend jusqu'à `until`."""

    def __init__(self, until: datetime, message: str = ""):
        super().__init__(message or f"quota atteint jusqu'à {until.isoformat()}")
        self.until = until


class LowDisk(QuotaExceeded):
    """Disque de travail presque plein : la tâche est reportée sans compter de tentative."""


class InvalidBrainResponse(PermanentError):
    """Réponse du cerveau hors schéma, même après la relance."""
