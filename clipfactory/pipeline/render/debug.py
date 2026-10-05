"""Vidéo de debug d'un clip : la source annotée (cadre retenu, haut des visages, cadrage) à côté du rendu final."""
import cv2
import numpy as np

from clipfactory.pipeline.analyze.plan import ShotPlan
from clipfactory.pipeline.render.frame import panel_rects, single_rect, stack_rects

DEBUG_H = 540
GREEN, YELLOW, WHITE, RED = (0, 255, 0), (0, 220, 255), (255, 255, 255), (0, 0, 255)


def debug_size(src_w: int, src_h: int, out_w: int = 1080, out_h: int = 1920) -> tuple[int, int, int]:
    """Largeurs (source annotée, rendu) et hauteur commune de l'image de debug, en nombres pairs."""
    vis_w = int(round(DEBUG_H * src_w / src_h / 2)) * 2
    return vis_w, int(round(DEBUG_H * out_w / out_h / 2)) * 2, DEBUG_H


def crop_rects(shot: ShotPlan, k: int, w: int, h: int, face_frac: float, out_w: int, area_h: int
               ) -> list[tuple[int, int, int, int]]:
    layout = shot.layout[k]
    if layout == "FIT":
        bx, by, bw, bh = shot.box or [0.0, 0.0, 1.0, 1.0]
        return [(int(bx * w), int(by * h), int(bw * w), int(bh * h))]
    if layout == "STACK" and shot.panels and shot.panels[k]:
        return panel_rects(w, h, shot.panels[k], out_w, area_h)
    if layout == "STACK":
        return stack_rects(w, h, [v[k] for v in shot.sx], [v[k] for v in shot.sy], shot.size, face_frac,
                           out_w, area_h)
    return [single_rect(w, h, shot.x[k], shot.zoom[k], out_w, area_h, shot.y[k] if shot.y else None)]


def debug_frame(frame: np.ndarray, out: np.ndarray, shot: ShotPlan, k: int, t: float, face_frac: float,
                band: int, title_zone: tuple[int, int] | None, out_w: int = 1080, out_h: int = 1920) -> np.ndarray:
    """Gauche : source, cadre retenu en vert, haut des visages en jaune. Droite : rendu (sans sous-titres),
    zone du titre en rouge."""
    h, w = frame.shape[:2]
    vis_w, fin_w, H = debug_size(w, h, out_w, out_h)
    sx, sy = vis_w / w, H / h
    vis = cv2.resize(frame, (vis_w, H), interpolation=cv2.INTER_AREA)
    rects = crop_rects(shot, k, w, h, face_frac, out_w, out_h - band)
    for x, y, cw, ch in rects:
        cv2.rectangle(vis, (int(x * sx), int(y * sy)), (int((x + cw) * sx), int((y + ch) * sy)), GREEN, 2)
    if shot.layout[k] != "FIT":
        for j, tops in enumerate(shot.tops or []):
            x, _, cw, _ = rects[min(j, len(rects) - 1)]
            ty = int(tops[k] * H)
            cv2.line(vis, (int(x * sx), ty), (int((x + cw) * sx), ty), YELLOW, 2)
    label = f"{t:6.2f}s  {shot.layout[k]}" + ("  bandeau" if band else "")
    cv2.putText(vis, label, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 4)
    cv2.putText(vis, label, (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, WHITE, 2)
    fin = cv2.resize(out, (fin_w, H), interpolation=cv2.INTER_AREA)
    if title_zone:
        f = H / out_h
        cv2.rectangle(fin, (2, int(title_zone[0] * f)), (fin_w - 3, int(title_zone[1] * f)), RED, 2)
    return np.hstack([vis, fin])
