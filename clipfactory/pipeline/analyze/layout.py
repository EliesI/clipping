"""Cadrage image par image pour deux personnes (spec §7), validé sur le clip des tractions :
une seule personne si l'autre est perdue ou si l'une domine l'image, écran partagé si elles sont trop éloignées."""
import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.tracking import Track


def _areas(track: Track, a: int, n: int) -> np.ndarray:
    raw = np.full(n, np.nan)
    for i, c in track.pts.items():
        x0, y0, x1, y1 = c.box
        raw[i - a] = (x1 - x0) * (y1 - y0)
    known = np.flatnonzero(~np.isnan(raw))
    return np.interp(np.arange(n), known, raw[known])


def _absorb_short_runs(labels: list[str], min_run: int) -> list[str]:
    """Un cadrage plus court que `min_run` images prend le cadrage précédent (le suivant en début de plan)."""
    n = len(labels)
    while True:
        runs, start = [], 0
        for k in range(1, n + 1):
            if k == n or labels[k] != labels[start]:
                runs.append((start, k))
                start = k
        short = next((r for r, (lo, hi) in enumerate(runs) if hi - lo < min_run), None)
        if len(runs) == 1 or short is None:
            return labels
        lo, hi = runs[short]
        fill = labels[runs[short - 1][0]] if short > 0 else labels[runs[short + 1][0]]
        labels[lo:hi] = [fill] * (hi - lo)


def choose_layout(tracks: list[Track], xs: list[np.ndarray], a: int, b: int, fps: float, crop_wn: float,
                  p: FramingParams) -> list[str]:
    n = b - a
    window = np.ones(2 * p.presence_window + 1)
    present = [np.convolve([a + k in t.pts for k in range(n)], window, mode="same") > 0 for t in tracks]
    areas = [_areas(t, a, n) for t in tracks]
    log_r = np.log(np.maximum(areas[0], 1e-6) / np.maximum(areas[1], 1e-6))
    half = int(p.dominance_smooth_s / 2 * fps)
    log_r = np.array([np.median(log_r[max(0, k - half):k + half + 1]) for k in range(n)])
    size = max(float(np.median([c.size for c in t.pts.values()])) for t in tracks)
    labels: list[str] = []
    dominant: str | None = None
    for k in range(n):
        if dominant is None and abs(log_r[k]) >= np.log(p.dominance):
            dominant = "S0" if log_r[k] > 0 else "S1"
        elif dominant is not None and abs(log_r[k]) < np.log(p.dominance_exit):
            dominant = None
        p0, p1 = present[0][k], present[1][k]
        if p0 and p1:
            if dominant:
                labels.append(dominant)
            elif abs(xs[0][k] - xs[1][k]) + size > p.fit_ratio * crop_wn:
                labels.append("STACK")
            else:
                labels.append("DUO")
        elif p0 or p1:
            labels.append("S0" if p0 else "S1")
        else:
            labels.append(labels[-1] if labels else ("S0" if areas[0][0] >= areas[1][0] else "S1"))
    return _absorb_short_runs(labels, int(p.min_run_s * fps))
