"""Webcam incrustée d'un stream de jeu : un visage petit et immobile sur la plupart des images échantillonnées,
puis le rectangle de l'incrustation trouvé par ses bords persistants (le jeu bouge autour, le bord reste)."""
from collections.abc import Callable, Sequence
from pathlib import Path

import cv2
import numpy as np

Box = tuple[int, int, int, int]          # x, y, largeur, hauteur (pixels)
FaceFn = Callable[[np.ndarray], list[Box]]

SAMPLE_W = 1280          # largeur des images échantillonnées (visage de webcam assez grand pour YuNet)
SAMPLES = 48             # images échantillonnées sur la plage du clip
MIN_MOTION = 6.0         # mouvement médian de l'image (écart type temporel, niveaux de gris) : le jeu doit bouger
STILL_RATIO = 0.35       # sans incrustation nette : la zone du visage doit bouger nettement moins que l'image
LIVE_MOTION = 4.0        # jeu figé (pause, menu) : l'incrustation doit vivre (90e centile du mouvement à l'intérieur)
KNOWN_SHARE = 0.5        # webcam déjà connue (autre passage, même chaîne) : visage dedans sur la moitié des images


def stable_face(faces: Sequence[Sequence[Box]], img_w: int, max_w_frac: float = 0.15, min_share: float = 0.6,
                max_jitter: float = 0.33) -> Box | None:
    """Visage de webcam : plus étroit que `max_w_frac` de l'image, présent au même endroit sur au moins
    `min_share` des échantillons, centre qui bouge peu (écart type robuste < `max_jitter` largeur de visage : un
    streamer qui bouge la tête devant sa webcam monte vers 0,3, quelques images décalées ne comptent pas).
    Renvoie sa boîte médiane, ou None."""
    n = len(faces)
    small = [[f for f in fr if f[2] < max_w_frac * img_w] for fr in faces]
    best: list[Box] = []
    for seed in (f for fr in small for f in fr):     # chaque visage sert de graine : on regroupe ses voisins
        cx, cy = seed[0] + seed[2] / 2, seed[1] + seed[3] / 2
        members = []
        for fr in small:
            near = [g for g in fr if abs(g[0] + g[2] / 2 - cx) < seed[2] and abs(g[1] + g[3] / 2 - cy) < seed[3]]
            if near:
                members.append(min(near, key=lambda g: abs(g[0] + g[2] / 2 - cx) + abs(g[1] + g[3] / 2 - cy)))
        if len(members) > len(best):
            best = members
    if not n or len(best) < min_share * n:
        return None
    arr = np.array(best, dtype=float)
    centers = arr[:, :2] + arr[:, 2:] / 2
    spread = 1.4826 * np.median(np.abs(centers - np.median(centers, axis=0)), axis=0)   # écart type robuste
    if spread.max() > max_jitter * np.median(arr[:, 2]):
        return None
    return tuple(int(round(v)) for v in np.median(arr, axis=0))


def _peaks(profile: np.ndarray, k: int = 8, gap: int = 4) -> list[int]:
    """Indices des `k` plus fortes valeurs, espacées d'au moins `gap`."""
    out: list[int] = []
    for i in np.argsort(profile)[::-1]:
        if all(abs(int(i) - j) >= gap for j in out):
            out.append(int(i))
        if len(out) == k:
            break
    return out


def overlay_rect(grays: np.ndarray, face: Box, min_aspect: float = 1.25, max_aspect: float = 2.4,
                 motion_ref: float | None = None, still: bool = False) -> Box | None:
    """Rectangle de l'incrustation autour du visage. Chaque côté doit être un bord persistant (médiane temporelle
    du gradient) sur toute sa longueur, avec du mouvement juste à l'extérieur (le jeu) : une arête immobile de la
    pièce filmée, dans la webcam, n'a que la pièce immobile de l'autre côté. Un côté posé sur le bord de l'image
    n'a ni bord ni extérieur : il est accepté avec une note réduite. `grays` : images en niveaux de gris (n, h, w).
    `still` : jeu figé (pause, menu) : c'est l'inverse, l'extérieur d'un vrai côté est immobile alors qu'une arête
    de la pièce a souvent le streamer qui bouge de l'autre côté. Rapport largeur/hauteur au moins `min_aspect` : les
    webcams sont en 4:3 à 16:9, un cadre presque carré coupe souvent la pièce par une arête intérieure."""
    _, h, w = grays.shape
    fx, fy, fw, fh = face
    x0, x1 = max(0, fx - 10 * fw), min(w, fx + 11 * fw)    # webcam jusqu'à ~10 largeurs de visage
    y0, y1 = max(0, fy - 7 * fh), min(h, fy + 8 * fh)
    win = grays[:, y0:y1, x0:x1].astype(np.float32)
    ev = np.median(np.abs(np.stack([cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) for g in win])), axis=0)
    eh = np.median(np.abs(np.stack([cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) for g in win])), axis=0)
    motion = win.std(axis=0)
    wh, ww = ev.shape
    lx, ly = fx - x0, fy - y0
    # bandes de recherche des côtés : un peu plus larges que le visage (au-dessus d'une tête, le mur de la pièce
    # peut ressembler au ciel du jeu sur quelques pixels)
    rows = slice(max(0, ly - fh // 2), min(wh, ly + fh + fh // 2))
    cols = slice(max(0, lx - fw), min(ww, lx + 2 * fw))
    mx, my = max(2, fw // 4), max(2, fh // 4)
    lefts = _peaks(ev[rows, :max(1, lx - mx)].mean(axis=0))
    rights = [lx + fw + mx + i for i in _peaks(ev[rows, lx + fw + mx:].mean(axis=0))]
    tops = _peaks(eh[:max(1, ly - my), cols].mean(axis=1))
    bottoms = [ly + fh + my + i for i in _peaks(eh[ly + fh + my:, cols].mean(axis=1))]
    # côtés sur le bord de l'image (webcam collée au bord)
    lefts += [0] if x0 == 0 else []
    rights += [ww] if x1 == w else []
    tops += [0] if y0 == 0 else []
    bottoms += [wh] if y1 == h else []
    noise = float(np.median(np.concatenate([ev.ravel(), eh.ravel()])))
    # mouvement de référence : celui de l'image entière (le jeu), sinon celui de la fenêtre
    out_ref = (motion_ref if motion_ref is not None else float(np.median(motion))) + 1.0

    def side(edge: np.ndarray, outside: np.ndarray) -> float:
        """Force d'un côté : bord persistant × mouvement à l'extérieur (borné à celui de la fenêtre), ou × calme à
        l'extérieur si le jeu est figé."""
        if not edge.size or not outside.size:
            return 0.0
        move = float(outside.mean())
        return float(edge.mean()) * (1 / (1 + move / LIVE_MOTION) if still else min(1.0, move / out_ref))

    best, best_score, best_edge = None, 0.0, 0.0
    for L in lefts:
        for R in rights:
            for T in tops:
                for B in bottoms:
                    bw, bh = R - L, B - T
                    if bw <= 0 or bh <= 0 or not min_aspect <= bw / bh <= max_aspect:
                        continue
                    sides, edges = [], []
                    if L > 0:
                        sides.append(side(ev[T:B, L], motion[T:B, max(0, L - 8):max(0, L - 2)]))
                        edges.append(float(ev[T:B, L].mean()))
                    if R < ww:
                        sides.append(side(ev[T:B, R], motion[T:B, R + 2:R + 8]))
                        edges.append(float(ev[T:B, R].mean()))
                    if T > 0:
                        sides.append(side(eh[T, L:R], motion[max(0, T - 8):max(0, T - 2), L:R]))
                        edges.append(float(eh[T, L:R].mean()))
                    if B < wh:
                        sides.append(side(eh[B, L:R], motion[B + 2:B + 8, L:R]))
                        edges.append(float(eh[B, L:R].mean()))
                    if len(sides) < 2:
                        continue
                    # côté sur le bord de l'image : un peu moins bien noté qu'un vrai bord, pour qu'un bord net
                    # à quelques pixels du bord de l'image l'emporte
                    # le côté le plus faible décide (tous doivent être des bords), la moyenne départage (un côté
                    # bordé d'interface immobile, partagé par plusieurs candidats, ne suffit pas à trancher)
                    score = (min(sides) + sum(sides) / len(sides)) / 2 * (0.6 if len(sides) < 4 else 1.0)
                    if score > best_score:
                        best, best_score, best_edge = (L, T, bw, bh), score, min(edges)
    # bord trop faible par rapport au reste de la fenêtre : pas d'incrustation nette
    if best is None or best_edge < 2 * noise + 4:
        return None
    L, T, bw, bh = best
    return x0 + L, y0 + T, bw, bh


def face_box_16_9(face: Box, img_w: int, img_h: int, scale: float = 3.0) -> Box:
    """Repli : boîte 16:9 centrée sur le visage (largeur `scale` × visage), bornée à l'image."""
    fx, fy, fw, fh = face
    bw = min(img_w, int(round(fw * scale)))
    bh = min(img_h, int(round(bw * 9 / 16)))
    bw = min(bw, int(round(bh * 16 / 9)))
    x = int(min(max(fx + fw / 2 - bw / 2, 0), img_w - bw))
    y = int(min(max(fy + fh / 2 - bh / 2, 0), img_h - bh))
    return x, y, bw, bh


def motion_map(grays: np.ndarray, scale: int = 4) -> np.ndarray:
    """Écart type temporel par pixel, sur des images réduites `scale` fois (mémoire et vitesse)."""
    n, h, w = grays.shape
    small = np.stack([cv2.resize(g, (max(1, w // scale), max(1, h // scale)), interpolation=cv2.INTER_AREA)
                      for g in grays]).astype(np.float32)
    return small.std(axis=0)


def _webcam(frames: Sequence[np.ndarray], faces: list[list[Box]]) -> Box | None:
    """Webcam en pixels de l'image échantillonnée (voir `find_cam_box`), ou None."""
    h, w = frames[0].shape[:2]
    face = stable_face(faces, w)
    if face is None:
        return None
    grays = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames])
    motion, scale = motion_map(grays), 4
    overall = float(np.median(motion))
    box = overlay_rect(grays, face, motion_ref=overall, still=overall < MIN_MOTION)
    if box is not None:
        if overall >= MIN_MOTION:
            return box
        # jeu presque figé (pause, menu, écran flou) : le rectangle net suffit si l'incrustation vit (le streamer
        # bouge) ; une image entièrement figée n'est pas une webcam, même avec un cadre net
        x, y, bw, bh = (v // scale for v in box)
        inside = motion[y:y + max(1, bh), x:x + max(1, bw)]
        return box if float(np.percentile(inside, 90)) >= LIVE_MOTION else None
    if overall < MIN_MOTION:
        return None
    x, y, bw, bh = (v // scale for v in face_box_16_9(face, w, h))
    if float(np.median(motion[y:y + max(1, bh), x:x + max(1, bw)])) > STILL_RATIO * overall:
        return None
    return face_box_16_9(face, w, h)


def known_box(faces: Sequence[Sequence[Box]], candidates: Sequence[Sequence[int]], sx: float, sy: float,
              min_share: float = KNOWN_SHARE, face_frac: tuple[float, float] = (0.08, 0.35)) -> list[int] | None:
    """Webcam déjà connue (pixels source, `sx`/`sy` : source → échantillon) qui contient un visage sur au moins
    `min_share` des images, visage médian entre `face_frac` de sa largeur (webcams justes : 0,09 à 0,13 ; une boîte
    trop large qui déborde sur le jeu descend vers 0,06). Parmi les valides, la plus serrée ; sinon None."""
    n, valid = len(faces), []
    for cand in candidates:
        if len(cand) != 4 or cand[2] <= 0 or cand[3] <= 0:
            continue
        x, y, bw, bh = cand[0] * sx, cand[1] * sy, cand[2] * sx, cand[3] * sy
        widths = []
        for fr in faces:
            inside = [f[2] for f in fr if x <= f[0] + f[2] / 2 <= x + bw and y <= f[1] + f[3] / 2 <= y + bh]
            if inside:
                widths.append(max(inside))
        if n and len(widths) >= min_share * n and face_frac[0] <= float(np.median(widths)) / bw <= face_frac[1]:
            valid.append(cand)
    return [int(v) for v in min(valid, key=lambda c: c[2] * c[3])] if valid else None


def find_cam_box(frames: Sequence[np.ndarray], face_fn: FaceFn, src_w: int, src_h: int,
                 candidates: Sequence[Sequence[int]] = ()) -> list[int] | None:
    """Rectangle [x, y, w, h] de la webcam en pixels source, ou None. Il faut un visage petit et immobile, et soit
    un rectangle d'incrustation net autour du visage (le jeu bouge, ou l'incrustation vit si le jeu est figé), soit
    une image qui bouge avec une zone autour du visage nettement plus immobile (alors boîte 16:9 centrée sur le
    visage). Une scène fixe filmée de loin, un podcast en plan fixe ou un portrait dans une image qui bouge partout
    ne sont pas des webcams. Sinon, première des `candidates` (webcams déjà connues, pixels source) qui contient un
    visage sur assez d'images."""
    if not len(frames):
        return None
    h, w = frames[0].shape[:2]
    faces = [face_fn(f) for f in frames]
    box = _webcam(frames, faces)
    if box is None:
        return known_box(faces, candidates, w / src_w, h / src_h)
    sx, sy = src_w / w, src_h / h
    x, y = int(round(box[0] * sx)), int(round(box[1] * sy))
    bw, bh = min(src_w - x, int(round(box[2] * sx))), min(src_h - y, int(round(box[3] * sy)))
    return [x, y, bw, bh]


def yunet_faces(yunet_path: Path, min_w_frac: float = 0.015) -> FaceFn:
    """Détecteur de visages YuNet (OpenCV, sans GPU) qui garde aussi les petits visages."""
    det = None

    def faces(frame: np.ndarray) -> list[Box]:
        nonlocal det
        h, w = frame.shape[:2]
        if det is None:
            det = cv2.FaceDetectorYN.create(str(yunet_path), "", (w, h), 0.7)
        det.setInputSize((w, h))
        _, found = det.detect(frame)
        if found is None:
            return []
        return [tuple(int(round(v)) for v in row[:4]) for row in found if row[-1] > 0.7 and row[2] > w * min_w_frac]

    return faces


def sample_size(src_w: int, src_h: int) -> tuple[int, int]:
    scale = min(1.0, SAMPLE_W / src_w)
    return int(round(src_w * scale / 2)) * 2, int(round(src_h * scale / 2)) * 2


def detect_cam_box(src: Path, start: float, end: float, src_w: int, src_h: int, models_dir: Path,
                   candidates: Sequence[Sequence[int]] = ()) -> list[int] | None:
    """Webcam d'une vidéo, cherchée sur `SAMPLES` images réparties entre `start` et `end` (puis parmi les
    `candidates` déjà connues)."""
    from clipfactory.media import iter_frames
    from clipfactory.pipeline.analyze.detect import YUNET_URL, ensure_model

    w, h = sample_size(src_w, src_h)
    rate = f"{SAMPLES / max(end - start, 1e-3):.6f}"
    frames = list(iter_frames(src, start, end, w, h, rate))
    return find_cam_box(frames, yunet_faces(ensure_model(models_dir / "yunet.onnx", YUNET_URL)), src_w, src_h,
                        candidates)
