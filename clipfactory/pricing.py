"""Tarification (spec 2026-10-12, formules en heures de rediff et en clips) : un clip créé (moment choisi ou vidéo
courte) coûte 1 clip ; la recherche des moments d'une vidéo longue coûte les minutes commencées de la plage analysée.
Sans assez de minutes, une vidéo de 10 min au plus est montée directement : 1 clip réservé par tranche de 2 min 30,
ceux qui ne sont pas obtenus sont rendus après la sélection (1 clip par clip obtenu)."""
import math

from clipfactory.credits import minutes_for

CLIP_CREDITS = 1            # clips débités par clip créé


def analysis_minutes(seconds: float) -> int:
    """Minutes d'analyse débitées pour `seconds` de vidéo (minutes commencées, au moins 1)."""
    return minutes_for(max(0.0, seconds))

DIRECT_MAX_S = 600          # au plus 10 min : montée directement sans minutes d'analyse
DIRECT_SLICE_S = 150        # 1 clip réservé par tranche de 2 min 30 commencée


def direct_clips(seconds: float) -> int:
    """Clips réservés pour une vidéo montée directement (au moins 1)."""
    return max(1, math.ceil(round(max(0.0, seconds), 3) / DIRECT_SLICE_S))
