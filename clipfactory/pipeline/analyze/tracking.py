"""Suivi des personnes dans un plan : visage si visible, sinon tête estimée d'après le corps ;
trajectoire de caméra lissée hors ligne (sans retard) avec zone morte, comme un cadreur."""
from dataclasses import dataclass, field
from typing import NamedTuple, TypedDict

import numpy as np

from clipfactory.config import FramingParams


class FrameDets(TypedDict, total=False):
    persons: list[list[float]]  # [x0, y0, x1, y1] normalisés
    faces: list[list[float]]    # [cx, cy, w] normalisés
    feats: list[list[float] | None]  # empreinte SFace de chaque visage (calculée une image sur N), sinon None


class Cand(NamedTuple):
    x: float
    y: float
    size: float
    box: tuple[float, float, float, float]
    is_face: bool
    feat: list[float] | None = None


@dataclass
class Track:
    pts: dict[int, Cand] = field(default_factory=dict)
    last: int = -1

    def weight(self) -> float:  # présence × taille : écarte les figurants
        return sum(c.size for c in self.pts.values())

    def face_ratio(self) -> float:
        return sum(c.is_face for c in self.pts.values()) / max(1, len(self.pts))

    def mean_x(self) -> float:
        return float(np.mean([c.x for c in self.pts.values()]))


def anchors(d: FrameDets) -> list[Cand]:
    feats = d.get("feats") or [None] * len(d["faces"])
    cands, used = [], set()
    for x0, y0, x1, y1 in d["persons"]:
        inside = [i for i, f in enumerate(d["faces"])
                  if i not in used and x0 <= f[0] <= x1 and y0 <= f[1] <= y0 + 0.5 * (y1 - y0)]
        if inside:
            i = max(inside, key=lambda i: d["faces"][i][2])
            used.add(i)
            fx, fy, fw = d["faces"][i]
            cands.append(Cand(fx, fy, fw, (x0, y0, x1, y1), True, feats[i]))
        else:  # visage perdu (dos, tête levée, masque) : tête estimée à 12 % du haut du corps
            cands.append(Cand((x0 + x1) / 2, y0 + 0.12 * (y1 - y0), 0.35 * (x1 - x0), (x0, y0, x1, y1), False))
    for i, (fx, fy, fw) in enumerate(d["faces"]):  # gros plans où YOLO ne voit pas de corps
        if i not in used:
            cands.append(Cand(fx, fy, fw, (fx - fw, fy - fw, fx + fw, fy + 3 * fw), True, feats[i]))
    return cands


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def track_shot(dets: list[FrameDets], a: int, b: int, max_lost: int = 12) -> list[Track]:
    tracks: list[Track] = []
    for i in range(a, b):
        cands = anchors(dets[i])
        live = [t for t in tracks if i - t.last <= max_lost]
        pairs = sorted(((iou(t.pts[t.last].box, c.box), ti, ci) for ti, t in enumerate(live)
                        for ci, c in enumerate(cands)), reverse=True)
        took_t, took_c = set(), set()
        for score, ti, ci in pairs:
            if score < 0.2 or ti in took_t or ci in took_c:
                continue
            live[ti].pts[i] = cands[ci]
            live[ti].last = i
            took_t.add(ti)
            took_c.add(ci)
        for ci, c in enumerate(cands):
            if ci not in took_c:
                tracks.append(Track(pts={i: c}, last=i))
    return tracks


def camera_path(track: Track, a: int, b: int, fps: float, key: int = 0, dead_zone: float = 0.035,
                smooth_s: float = 0.35) -> np.ndarray:
    """Coordonnée (0 = x, 1 = y) : trous interpolés, médiane sur 5 images, zone morte, lissage gaussien symétrique."""
    n = b - a
    raw = np.full(n, np.nan)
    for i, c in track.pts.items():
        raw[i - a] = c[key]
    known = np.flatnonzero(~np.isnan(raw))
    raw = np.interp(np.arange(n), known, raw[known])
    raw = np.array([np.median(raw[max(0, k - 2):k + 3]) for k in range(n)])
    cam = np.empty(n)
    cam[0] = raw[0]
    for k in range(1, n):  # on ne rattrape que ce qui dépasse la zone morte
        delta = raw[k] - cam[k - 1]
        cam[k] = cam[k - 1] + np.sign(delta) * max(0.0, abs(delta) - dead_zone)
    sigma = max(smooth_s * fps, 1e-6)
    kx = np.arange(-int(3 * sigma), int(3 * sigma) + 1)
    kern = np.exp(-kx ** 2 / (2 * sigma ** 2))
    kern /= kern.sum()
    return np.convolve(np.pad(cam, len(kx) // 2, mode="edge"), kern, mode="valid")[:n]


def main_people(tracks: list[Track], n: int, p: FramingParams) -> list[Track]:
    """Au plus 2 pistes à cadrer. Une « personne » a un visage vu sur >= 30 % de sa piste ; sans personne,
    la plus grande piste de corps sert de secours (mains, dos, action)."""
    present = sorted((t for t in tracks if len(t.pts) >= p.min_presence * n), key=Track.weight, reverse=True)
    people = [t for t in present if t.face_ratio() >= p.min_face_ratio]
    chosen = people or present[:1]
    if len(chosen) > 1 and chosen[1].weight() < p.secondary_ratio * chosen[0].weight():
        chosen = chosen[:1]
    return chosen[:2]
