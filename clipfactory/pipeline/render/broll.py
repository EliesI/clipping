# clipfactory/pipeline/render/broll.py
"""Calque B-roll : une image ou une vidéo importée remplace l'image du clip sur son intervalle
(cover : plein écran recadré ; contain : image entière sur fond flou, comme les captures d'écran)."""
from pathlib import Path

import cv2
import numpy as np

from clipfactory.errors import PermanentError
from clipfactory.media import iter_frames, probe
from clipfactory.pipeline.render.frame import fit_box

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def cover(frame: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = max(out_w / w, out_h / h)
    big = cv2.resize(frame, (int(np.ceil(w * scale)), int(np.ceil(h * scale))), interpolation=cv2.INTER_AREA)
    y0, x0 = (big.shape[0] - out_h) // 2, (big.shape[1] - out_w) // 2
    return big[y0:y0 + out_h, x0:x0 + out_w]


def _on_black(img: np.ndarray) -> np.ndarray:
    """Image BGR 8 bits ; les zones transparentes (PNG, WebP) sur fond noir, comme dans l'aperçu."""
    if img.dtype != np.uint8:   # PNG 16 bits
        img = (img / 257).astype(np.uint8)
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        alpha = img[:, :, 3:4].astype(np.float32) / 255
        return (img[:, :, :3].astype(np.float32) * alpha).round().astype(np.uint8)
    return img


class BrollLayer:
    def __init__(self, path: Path, start: float, end: float, fit: str, offset: float, fps_str: str,
                 out_w: int = 1080, out_h: int = 1920):
        self.start, self.end, self.fit, self.out_w, self.out_h = start, end, fit, out_w, out_h
        self._still: np.ndarray | None = None
        self._gen = None
        if path.suffix.lower() in IMAGE_EXT:
            img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if img is None:
                raise PermanentError(f"image illisible : {path.name}")
            if img.ndim == 2 or img.shape[2] == 3:
                # sans alpha : IMREAD_COLOR applique l'orientation EXIF (photos de téléphone), comme le navigateur
                img = cv2.imread(str(path), cv2.IMREAD_COLOR)
            self._still = self._fit(_on_black(img))
        else:
            try:
                info = probe(path)
            except Exception as e:   # fichier abîmé ou sans piste vidéo : une nouvelle tentative n'y changerait rien
                raise PermanentError(f"vidéo illisible : {path.name}") from e
            self._gen = iter_frames(path, offset, offset + (end - start) + 1.0, info.width, info.height, fps_str)
            self._last: np.ndarray | None = None
            self._index = -1
            num, den = (int(v) for v in fps_str.split("/"))
            self._fps = num / den

    def _fit(self, img: np.ndarray) -> np.ndarray:
        return cover(img, self.out_w, self.out_h) if self.fit == "cover" else fit_box(img, None, self.out_w, self.out_h)

    def frame_at(self, t: float) -> np.ndarray | None:
        if not self.start - 1e-6 <= t < self.end - 1e-6:
            return None
        if self._still is not None:
            return self._still
        want = int(round((t - self.start) * self._fps))
        while self._index < want:
            nxt = next(self._gen, None)
            if nxt is None:
                break  # vidéo plus courte que l'intervalle : on garde sa dernière image
            self._last, self._index = self._fit(nxt), self._index + 1
        return self._last

    def close(self) -> None:
        if self._gen is not None:
            self._gen.close()
