"""Pics horodatés produits par chaque signal, et outils de séries temporelles (une valeur par seconde)."""
from dataclasses import dataclass

import numpy as np

COMMUNITY, CHAT, AUDIO, VOICE = "community_clip", "chat", "audio", "voice"
GAME = "game"           # action de jeu lue à l'écran (moments/kills.py)


@dataclass(frozen=True)
class Peak:
    t: float            # secondes dans la vidéo
    strength: float     # 0–1
    kind: str
    detail: str = ""    # raison affichée (« chat ×8 », « cri »…)
    span: float = 0.0   # durée couverte à partir de `t` (« clippez » : la minute qui précède)


def rolling_median(x: np.ndarray, window: int) -> np.ndarray:
    """Médiane glissante centrée (bords répétés), même longueur que `x`."""
    if len(x) == 0:
        return x.astype(float)
    half = window // 2
    padded = np.pad(x.astype(float), (half, window - 1 - half), mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(padded, window), axis=1)


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Plages contiguës à True : (début inclus, fin exclue)."""
    edges = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(edges == 1).tolist(), np.flatnonzero(edges == -1).tolist()))
