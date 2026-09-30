"""Plans sans personne : si le contenu utile est entouré de noir (capture d'écran), on le resserre."""
import cv2
import numpy as np


def content_box(frames: np.ndarray, a: int, b: int) -> list[float] | None:
    h, w = frames.shape[1:3]
    brightest = np.max([cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY) for i in range(a, b, 5)], axis=0)
    ys, xs = np.nonzero(brightest > 90)
    if len(xs) == 0:
        return None
    pad = 0.04 * w
    x0 = max(0.0, np.percentile(xs, 2) - pad) / w
    x1 = min(w, np.percentile(xs, 98) + pad) / w
    y0 = max(0.0, np.percentile(ys, 2) - pad) / h
    y1 = min(h, np.percentile(ys, 98) + pad) / h
    if (x1 - x0) * (y1 - y0) > 0.7:
        return None  # contenu plein cadre
    bw = max(x1 - x0, 0.4)  # pas plus de 2.5x d'agrandissement
    x0 = min(max((x0 + x1) / 2 - bw / 2, 0.0), 1.0 - bw)
    return [round(x0, 4), round(y0, 4), round(bw, 4), round(y1 - y0, 4)]
