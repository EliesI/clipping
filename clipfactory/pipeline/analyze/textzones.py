"""Textes incrustés par le monteur d'origine dans le bas de l'image : on zoomera au-dessus."""
import re
from collections.abc import Callable

import numpy as np

from clipfactory.config import FramingParams

OcrFn = Callable[[np.ndarray], list[tuple[list, str, float]]]


def text_runs(ocr_fn: OcrFn, frames: np.ndarray, a: int, b: int, p: FramingParams) -> list[tuple[int, int, float]]:
    h = frames.shape[1]
    y0 = int(h * p.text_band)
    hits = []
    for i in range(a, b, p.ocr_step):
        tops = [y0 + min(pt[1] for pt in box) for box, text, score in ocr_fn(frames[i, y0:])
                if score > 0.85 and len(re.sub(r"\W", "", text)) >= 4]
        if tops:
            hits.append((i, min(tops) / h))
    runs: list[list] = []
    for i, top in hits:  # élargit d'un pas de chaque côté, fusionne les trous courts
        lo, hi = max(a, i - p.ocr_step), min(b, i + p.ocr_step + 1)
        if runs and lo - runs[-1][1] <= 2 * p.ocr_step:
            runs[-1][1] = hi
            runs[-1][2] = min(runs[-1][2], top)
        else:
            runs.append([lo, hi, top])
    for r in runs:  # colle aux bords du plan : pas de segment dézoomé de quelques images
        if r[0] - a < 8:
            r[0] = a
        if b - r[1] < 8:
            r[1] = b
    return [(lo, hi, top) for lo, hi, top in runs]
