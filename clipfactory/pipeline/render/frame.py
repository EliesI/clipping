"""Composition d'une image de sortie 1080×1920 à partir d'une image source et du plan de cadrage."""
import cv2
import numpy as np

from clipfactory.pipeline.analyze.plan import ShotPlan

Rect = tuple[int, int, int, int]


def _clamp(v: float, lo: float, hi: float) -> int:
    return int(min(max(v, lo), hi))


def crop_single(frame: np.ndarray, cx: float, ch: float, out_w: int = 1080, out_h: int = 1920
                ) -> tuple[np.ndarray, list[Rect]]:
    h, w = frame.shape[:2]
    ch = int(min(ch, h))
    cw = int(round(ch * out_w / out_h))
    if cw > w:  # source étroite ou déjà verticale : on garde toute la largeur
        cw, ch = w, int(round(w * out_h / out_w))
    x = _clamp(cx * w - cw / 2, 0, w - cw)
    out = cv2.resize(frame[:ch, x:x + cw], (out_w, out_h), interpolation=cv2.INTER_CUBIC)
    return out, [(x, 0, cw, ch)]


def crop_stack(frame: np.ndarray, xs: list[float], ys: list[float], sizes: list[float], face_frac: float,
               out_w: int = 1080, out_h: int = 1920) -> tuple[np.ndarray, list[Rect]]:
    """Écran partagé : personne de gauche en haut ; visage ≈ `face_frac` de la largeur du panneau."""
    h, w = frame.shape[:2]
    ph_out = out_h // 2
    panels, rects = [], []
    for cx, cy, fw in zip(xs, ys, sizes):
        pw = min(max(fw * w / face_frac, 0.28 * w), 0.625 * w)
        ph = pw * ph_out / out_w
        if ph > h:
            ph, pw = h, h * out_w / ph_out
        if pw > w:
            pw, ph = w, w * ph_out / out_w
        pw, ph = int(pw), int(ph)
        x = _clamp(cx * w - pw / 2, 0, w - pw)
        y = _clamp(cy * h - 0.4 * ph, 0, h - ph)  # visage dans le tiers haut du panneau
        panels.append(cv2.resize(frame[y:y + ph, x:x + pw], (out_w, ph_out), interpolation=cv2.INTER_CUBIC))
        rects.append((x, y, pw, ph))
    return np.vstack(panels), rects


def fit_box(frame: np.ndarray, box: list[float] | None, out_w: int = 1080, out_h: int = 1920) -> np.ndarray:
    """Capture d'écran : zone utile agrandie (60 % de la hauteur au plus) sur un fond flou de l'image entière."""
    h, w = frame.shape[:2]
    scale = max(out_w / w, out_h / h)
    cover = cv2.resize(frame, (int(np.ceil(w * scale)), int(np.ceil(h * scale))), interpolation=cv2.INTER_AREA)
    y0, x0 = (cover.shape[0] - out_h) // 2, (cover.shape[1] - out_w) // 2
    bg = cover[y0:y0 + out_h, x0:x0 + out_w]
    small = cv2.resize(bg, (out_w // 8, out_h // 8), interpolation=cv2.INTER_AREA)
    bg = cv2.resize(cv2.GaussianBlur(small, (0, 0), 5), (out_w, out_h), interpolation=cv2.INTER_LINEAR)
    bg = (bg * 0.85).astype(np.uint8)
    bx, by, bw, bh = box or [0.0, 0.0, 1.0, 1.0]
    crop = frame[int(by * h):int((by + bh) * h), int(bx * w):int((bx + bw) * w)]
    fs = min(out_w / crop.shape[1], out_h * 0.6 / crop.shape[0])
    fg = cv2.resize(crop, (max(1, int(crop.shape[1] * fs)), max(1, int(crop.shape[0] * fs))),
                    interpolation=cv2.INTER_CUBIC)
    top = max(0, (out_h - fg.shape[0]) // 2 - 80)
    left = (out_w - fg.shape[1]) // 2
    bg[top:top + fg.shape[0], left:left + fg.shape[1]] = fg
    return bg


def compose(frame: np.ndarray, shot: ShotPlan, k: int, face_frac: float, out_w: int = 1080,
            out_h: int = 1920) -> np.ndarray:
    layout = shot.layout[k]
    if layout == "STACK":
        return crop_stack(frame, [x[k] for x in shot.sx], [y[k] for y in shot.sy], shot.size, face_frac,
                          out_w, out_h)[0]
    if layout == "FIT":
        return fit_box(frame, shot.box, out_w, out_h)
    return crop_single(frame, shot.x[k], shot.zoom[k], out_w, out_h)[0]
