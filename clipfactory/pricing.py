"""Tarification (spec 2026-10-12, formules en heures de rediff et en clips) : un clip créé (moment choisi ou vidéo
courte) coûte 1 clip ; la recherche des moments d'une vidéo longue coûte les minutes commencées de la plage analysée."""
from clipfactory.credits import minutes_for

CLIP_CREDITS = 1            # clips débités par clip créé


def analysis_minutes(seconds: float) -> int:
    """Minutes d'analyse débitées pour `seconds` de vidéo (minutes commencées, au moins 1)."""
    return minutes_for(max(0.0, seconds))
