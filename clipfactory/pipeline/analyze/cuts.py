"""Coupes franches : histogramme de couleurs OU saut de pixels isolé (l'histogramme seul rate les coupes
entre plans de même couleur, ex. vlog en salle de sport ; un panoramique donne des différences continues, pas un pic)."""
import cv2
import numpy as np


def detect_shots(frames: np.ndarray, hist_thresh: float = 0.55, diff_min: float = 18.0, diff_ratio: float = 3.0,
                 min_len: int = 6) -> list[tuple[int, int]]:
    n = len(frames)
    if n == 0:
        return []
    hists, small = [], []
    for f in frames:
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
        hists.append(cv2.normalize(h, h).flatten())
        gray = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        small.append(cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32))
    diff = np.array([0.0] + [float(np.mean(np.abs(small[i] - small[i - 1]))) for i in range(1, n)])
    cuts = [0]
    for i in range(1, n):
        around = np.r_[diff[max(1, i - 6):i], diff[i + 1:i + 7]]
        neigh = float(np.median(around)) if around.size else 0.0
        is_cut = (cv2.compareHist(hists[i - 1], hists[i], cv2.HISTCMP_CORREL) < hist_thresh
                  or (diff[i] > diff_min and diff[i] > diff_ratio * neigh))
        if is_cut and i - cuts[-1] >= min_len:
            cuts.append(i)
    if len(cuts) > 1 and n - cuts[-1] < min_len:
        cuts.pop()  # dernier plan trop court : fusionné avec le précédent
    return list(zip(cuts, cuts[1:] + [n]))
