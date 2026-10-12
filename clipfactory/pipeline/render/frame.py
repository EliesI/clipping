"""Composition d'une image de sortie 1080×1920 à partir d'une image source et du plan de cadrage."""
from dataclasses import dataclass

import cv2
import numpy as np

from clipfactory.pipeline.analyze.plan import ShotPlan

Rect = tuple[int, int, int, int]


def _clamp(v: float, lo: float, hi: float) -> int:
    return int(min(max(v, lo), hi))


def single_rect(w: int, h: int, cx: float, ch: float, out_w: int = 1080, out_h: int = 1920,
                cy: float | None = None) -> Rect:
    """Cadre unique centré sur `cx` ; en haut de l'image, ou centré sur `cy` (recadrage manuel) s'il est donné."""
    ch = int(min(ch, h))
    cw = int(round(ch * out_w / out_h))
    if cw > w:  # source étroite ou déjà verticale : on garde toute la largeur
        cw, ch = w, int(round(w * out_h / out_w))
    y = 0 if cy is None else _clamp(cy * h - ch / 2, 0, h - ch)
    return _clamp(cx * w - cw / 2, 0, w - cw), y, cw, ch


def crop_single(frame: np.ndarray, cx: float, ch: float, out_w: int = 1080, out_h: int = 1920,
                cy: float | None = None) -> tuple[np.ndarray, list[Rect]]:
    x, y, cw, ch = single_rect(frame.shape[1], frame.shape[0], cx, ch, out_w, out_h, cy)
    out = cv2.resize(frame[y:y + ch, x:x + cw], (out_w, out_h), interpolation=cv2.INTER_CUBIC)
    return out, [(x, y, cw, ch)]


def stack_rects(w: int, h: int, xs: list[float], ys: list[float], sizes: list[float], face_frac: float,
                out_w: int = 1080, out_h: int = 1920) -> list[Rect]:
    ph_out = out_h // 2
    rects = []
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
        rects.append((x, y, pw, ph))
    return rects


def panel_rects(w: int, h: int, panels: list[list[float]], out_w: int = 1080, out_h: int = 1920) -> list[Rect]:
    """Écran partagé recadré à la main : chaque panneau `[cx, cy, largeur]` (normalisés), au format d'une moitié
    de la sortie, borné à l'image."""
    ph_out = out_h // 2
    rects = []
    for cx, cy, frac in panels:
        pw = min(max(frac * w, 16.0), w)
        ph = pw * ph_out / out_w
        if ph > h:
            ph, pw = h, h * out_w / ph_out
        pw, ph = int(pw), int(ph)
        rects.append((_clamp(cx * w - pw / 2, 0, w - pw), _clamp(cy * h - ph / 2, 0, h - ph), pw, ph))
    return rects


def crop_stack(frame: np.ndarray, xs: list[float], ys: list[float], sizes: list[float], face_frac: float,
               out_w: int = 1080, out_h: int = 1920, panels: list[list[float]] | None = None
               ) -> tuple[np.ndarray, list[Rect]]:
    """Écran partagé : personne de gauche en haut ; visage ≈ `face_frac` de la largeur du panneau.
    `panels` : cadres choisis à la main (prioritaires)."""
    rects = (panel_rects(frame.shape[1], frame.shape[0], panels, out_w, out_h) if panels
             else stack_rects(frame.shape[1], frame.shape[0], xs, ys, sizes, face_frac, out_w, out_h))
    out = [cv2.resize(frame[y:y + ph, x:x + pw], (out_w, out_h // 2), interpolation=cv2.INTER_CUBIC)
           for x, y, pw, ph in rects]
    return np.vstack(out), rects


def face_top_out(shot: ShotPlan, k: int, w: int, h: int, face_frac: float, out_w: int = 1080,
                 out_h: int = 1920) -> float | None:
    """Ordonnée en sortie du plus haut visage visible à l'image k (None : pas de visage connu, ou capture)."""
    layout = shot.layout[k]
    if not shot.tops or layout in ("FIT", "GAME"):
        return None
    if layout == "STACK" and (not shot.sx or (shot.panels and shot.panels[k])):
        return None    # écran partagé recadré à la main : les visages suivis ne sont plus forcément dans les panneaux
    if layout == "STACK":  # seul le panneau du haut peut passer sous le titre
        x, y, pw, ph = stack_rects(w, h, [v[k] for v in shot.sx], [v[k] for v in shot.sy], shot.size,
                                   face_frac, out_w, out_h)[0]
        return (shot.tops[0][k] * h - y) * (out_h // 2) / ph
    shown = {"S0": shot.tops[:1], "S1": shot.tops[-1:]}.get(layout, shot.tops)
    _, y, _, ch = single_rect(w, h, shot.x[k], shot.zoom[k], out_w, out_h, shot.y[k] if shot.y else None)
    return (min(t[k] for t in shown) * h - y) * out_h / ch


def band_background(frame: np.ndarray, out_w: int, band: int) -> np.ndarray:
    """Fond du bandeau titre : l'image source floutée et assombrie."""
    h, w = frame.shape[:2]
    scale = max(out_w / w, band / h)
    small = cv2.resize(frame, (max(1, int(w * scale) // 8), max(1, int(h * scale) // 8)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 4)
    y0, x0 = (small.shape[0] - band // 8) // 2, (small.shape[1] - out_w // 8) // 2
    small = small[max(0, y0):max(0, y0) + max(1, band // 8), max(0, x0):max(0, x0) + out_w // 8]
    return (cv2.resize(small, (out_w, band), interpolation=cv2.INTER_LINEAR) * 0.6).astype(np.uint8)


def blurred_cover(frame: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    """Fond : l'image entière agrandie pour couvrir la sortie, floutée et un peu assombrie."""
    h, w = frame.shape[:2]
    scale = max(out_w / w, out_h / h)
    cover = cv2.resize(frame, (int(np.ceil(w * scale)), int(np.ceil(h * scale))), interpolation=cv2.INTER_AREA)
    y0, x0 = (cover.shape[0] - out_h) // 2, (cover.shape[1] - out_w) // 2
    bg = cover[y0:y0 + out_h, x0:x0 + out_w]
    small = cv2.resize(bg, (out_w // 8, out_h // 8), interpolation=cv2.INTER_AREA)
    bg = cv2.resize(cv2.GaussianBlur(small, (0, 0), 5), (out_w, out_h), interpolation=cv2.INTER_LINEAR)
    return (bg * 0.85).astype(np.uint8)


def fit_box(frame: np.ndarray, box: list[float] | None, out_w: int = 1080, out_h: int = 1920) -> np.ndarray:
    """Capture d'écran : zone utile agrandie (60 % de la hauteur au plus) sur un fond flou de l'image entière."""
    h, w = frame.shape[:2]
    bg = blurred_cover(frame, out_w, out_h)
    bx, by, bw, bh = box or [0.0, 0.0, 1.0, 1.0]
    crop = frame[int(by * h):int((by + bh) * h), int(bx * w):int((bx + bw) * w)]
    fs = min(out_w / crop.shape[1], out_h * 0.6 / crop.shape[0])
    fg = cv2.resize(crop, (max(1, int(crop.shape[1] * fs)), max(1, int(crop.shape[0] * fs))),
                    interpolation=cv2.INTER_CUBIC)
    top = max(0, (out_h - fg.shape[0]) // 2 - 80)
    left = (out_w - fg.shape[1]) // 2
    bg[top:top + fg.shape[0], left:left + fg.shape[1]] = fg
    return bg


@dataclass(frozen=True)
class GameLayout:
    """Jeu sur fond flou : bande nette gardant `frac` de la largeur du jeu, sur toute la largeur de sortie, centrée
    verticalement puis décalée de `offset_y` px ; fond = même image floutée."""
    frac: float = 0.70
    offset_y: int = -80


def game_rects(w: int, h: int, frac: float, x: float, out_w: int, out_h: int, offset_y: int) -> tuple[Rect, Rect]:
    """(recadrage source, destination `(left, top, dw, dh)`) de la bande de jeu ; recadrage centré sur `x`, borné."""
    cw = max(2, min(w, int(round(frac * w))))
    cx = _clamp(x * w - cw / 2, 0, w - cw)
    dh = min(out_h, int(round(out_w * h / cw)))
    top = max(0, min(out_h - dh, (out_h - dh) // 2 + offset_y))
    return (cx, 0, cw, h), (0, top, out_w, dh)


def compose_game(frame: np.ndarray, game: GameLayout, x: float, out_w: int = 1080, out_h: int = 1920) -> np.ndarray:
    h, w = frame.shape[:2]
    (sx, sy, sw, sh), (left, top, dw, dh) = game_rects(w, h, game.frac, x, out_w, out_h, game.offset_y)
    bg = blurred_cover(frame, out_w, out_h)
    bg[top:top + dh, left:left + dw] = cv2.resize(frame[sy:sy + sh, sx:sx + sw], (dw, dh),
                                                   interpolation=cv2.INTER_CUBIC)
    return bg


@dataclass(frozen=True)
class CamLayout:
    """Mise en page camsplit : webcam `box` (x, y, w, h en pixels source) agrandie sur les `cam_h` px du haut,
    jeu recadré en dessous."""
    box: tuple[int, int, int, int]
    cam_h: int = 608
    sharpen: float = 0.8


def cam_rect(box: tuple[int, int, int, int], w: int, h: int, out_w: int, cam_h: int,
             inset: float = 0.01) -> Rect:
    """Recadrage de la webcam au format de la zone haute, à l'intérieur de l'incrustation (légèrement rentré
    pour ne pas montrer son liseré)."""
    bx, by, bw, bh = box
    bx, by = max(0, bx), max(0, by)
    bw, bh = max(2, min(bw, w - bx)), max(2, min(bh, h - by))
    dx, dy = int(round(bw * inset)), int(round(bh * inset))
    bx, by, bw, bh = bx + dx, by + dy, bw - 2 * dx, bh - 2 * dy
    target = out_w / cam_h
    cw, ch = (bw, int(round(bw / target))) if bw / bh <= target else (int(round(bh * target)), bh)
    cw, ch = min(cw, bw), min(ch, bh)
    return bx + (bw - cw) // 2, by + (bh - ch) // 2, cw, ch


def game_rect(w: int, h: int, gx: float, out_w: int, game_h: int) -> Rect:
    """Recadrage du jeu au format de la zone basse, toute la hauteur, centré sur `gx` et borné à l'image."""
    gw = min(w, int(round(h * out_w / game_h)))
    gh = h if gw < w else min(h, int(round(w * game_h / out_w)))
    return _clamp(gx * w - gw / 2, 0, w - gw), (h - gh) // 2, gw, gh


def sharpen(img: np.ndarray, amount: float) -> np.ndarray:
    """Masque flou 5×5 (comme unsharp=5:5 de ffmpeg) : img + amount × (img − flou)."""
    if amount <= 0:
        return img
    blur = cv2.GaussianBlur(img, (5, 5), 0)
    return cv2.addWeighted(img, 1 + amount, blur, -amount, 0)


def compose_camsplit(frame: np.ndarray, cam: CamLayout, gx: float, out_w: int = 1080,
                     out_h: int = 1920) -> np.ndarray:
    h, w = frame.shape[:2]
    x, y, cw, ch = cam_rect(cam.box, w, h, out_w, cam.cam_h)
    top = sharpen(cv2.resize(frame[y:y + ch, x:x + cw], (out_w, cam.cam_h), interpolation=cv2.INTER_LANCZOS4),
                  cam.sharpen)
    gx0, gy0, gw, gh = game_rect(w, h, gx, out_w, out_h - cam.cam_h)
    bottom = cv2.resize(frame[gy0:gy0 + gh, gx0:gx0 + gw], (out_w, out_h - cam.cam_h),
                        interpolation=cv2.INTER_CUBIC)
    return np.vstack([top, bottom])


# --- zones (spec 2026-10-12) : chaque mise en page = zones source → destination, réglables dans l'éditeur ---------

@dataclass(frozen=True)
class Placement:
    role: str            # main, p0, p1, image, game, cam
    src: Rect            # pixels source
    dst: Rect            # pixels de sortie
    sharp: float = 0.0   # netteté (webcam)


@dataclass(frozen=True)
class Scene:
    placements: list[Placement]
    blur: Rect | None = None     # zone de sortie couverte par le fond flou (image entière floutée), None : noir


def cover_rect(r: Rect, aspect: float) -> Rect:
    """Recadrage centré de `r` au format `aspect` (largeur / hauteur), sans étirement."""
    x, y, w, h = r
    if w / h > aspect:
        cw = max(1, int(round(h * aspect)))
        return x + (w - cw) // 2, y, cw, h
    ch = max(1, int(round(w / aspect)))
    return x, y + (h - ch) // 2, w, ch


def norm_rect(r: list[float], w: int, h: int) -> Rect:
    """Rectangle normalisé → pixels source, borné à l'image (au moins 2 px)."""
    x, y = _clamp(r[0] * w, 0, w - 2), _clamp(r[1] * h, 0, h - 2)
    return x, y, max(2, min(int(round(r[2] * w)), w - x)), max(2, min(int(round(r[3] * h)), h - y))


def fit_rects(w: int, h: int, box: list[float] | None, out_w: int, out_h: int) -> tuple[Rect, Rect]:
    """Image entière (capture) : (source, destination) comme `fit_box`."""
    bx, by, bw, bh = box or [0.0, 0.0, 1.0, 1.0]
    x0, y0, x1, y1 = int(bx * w), int(by * h), int((bx + bw) * w), int((by + bh) * h)
    cw, ch = x1 - x0, y1 - y0
    fs = min(out_w / cw, out_h * 0.6 / ch)
    fw, fh = max(1, int(cw * fs)), max(1, int(ch * fs))
    return (x0, y0, cw, ch), ((out_w - fw) // 2, max(0, (out_h - fh) // 2 - 80), fw, fh)


def scene(w: int, h: int, shot: ShotPlan, k: int, face_frac: float, out_w: int = 1080, out_h: int = 1920,
          band: int = 0, cam: CamLayout | None = None, game: GameLayout | None = None) -> Scene:
    """Zones de la mise en page automatique de l'image k (rendu identique à l'ancienne composition)."""
    if cam is not None:
        gx = shot.gx[k] if shot.gx else 0.5
        return Scene([Placement("cam", cam_rect(cam.box, w, h, out_w, cam.cam_h), (0, 0, out_w, cam.cam_h),
                                cam.sharpen),
                      Placement("game", game_rect(w, h, gx, out_w, out_h - cam.cam_h),
                                (0, cam.cam_h, out_w, out_h - cam.cam_h))])
    top, ch = band, out_h - band
    layout = shot.layout[k]
    if layout == "STACK":
        panels = shot.panels[k] if shot.panels else None
        rects = (panel_rects(w, h, panels, out_w, ch) if panels else
                 stack_rects(w, h, [x[k] for x in shot.sx], [y[k] for y in shot.sy], shot.size, face_frac, out_w, ch))
        ph = ch // 2
        return Scene([Placement(f"p{i}", r, (0, top + i * ph, out_w, ph)) for i, r in enumerate(rects)])
    if layout == "FIT":
        src, (x, y, dw, dh) = fit_rects(w, h, shot.box, out_w, ch)
        return Scene([Placement("image", src, (x, top + y, dw, dh))], blur=(0, top, out_w, ch))
    if layout == "GAME":
        g = game or GameLayout()
        src, (x, y, dw, dh) = game_rects(w, h, g.frac, shot.x[k], out_w, ch, g.offset_y)
        return Scene([Placement("game", src, (x, top + y, dw, dh))], blur=(0, top, out_w, ch))
    return Scene([Placement("main", single_rect(w, h, shot.x[k], shot.zoom[k], out_w, ch,
                                                shot.y[k] if shot.y else None), (0, top, out_w, ch))])


def auto_src(role: str, w: int, h: int, shot: ShotPlan, k: int, face_frac: float, dw: int, dh: int,
             base: Scene, cam: CamLayout | None) -> Rect:
    """Source automatique d'une zone de rôle `role` au format de sa destination `dw` × `dh` (suit l'analyse)."""
    single = single_rect(w, h, shot.x[k], shot.zoom[k], dw, dh, shot.y[k] if shot.y else None)
    if role == "cam" and cam is not None:
        return cam_rect(cam.box, w, h, dw, dh)
    if role == "game" and cam is not None:
        return game_rect(w, h, shot.gx[k] if shot.gx else 0.5, dw, dh)
    if role in ("p0", "p1") and shot.layout[k] == "STACK":
        i = int(role[1])
        panels = shot.panels[k] if shot.panels else None
        if panels or shot.sx:
            rects = (panel_rects(w, h, panels, dw, 2 * dh) if panels else
                     stack_rects(w, h, [x[k] for x in shot.sx], [y[k] for y in shot.sy], shot.size, face_frac,
                                 dw, 2 * dh))
            if i < len(rects):
                return rects[i]
    same = next((p for p in base.placements if p.role == role), None)
    if same is not None and role in ("image", "game"):
        return cover_rect(same.src, dw / dh)
    return single


def zone_scene(w: int, h: int, shot: ShotPlan, k: int, face_frac: float, out_w: int, out_h: int, band: int,
               cam: CamLayout | None, game: GameLayout | None) -> Scene:
    """Mise en page de l'image k : réglée à la main (zones du segment) ou automatique."""
    base = scene(w, h, shot, k, face_frac, out_w, out_h, band, cam, game)
    slots = shot.zones[k] if shot.zones else None
    if slots is None:
        return base
    out = []
    for z in slots:
        x, y, dw, dh = z["dst"]
        src = (cover_rect(norm_rect(z["src"], w, h), dw / dh) if z.get("src")
               else auto_src(z["role"], w, h, shot, k, face_frac, dw, dh, base, cam))
        out.append(Placement(z["role"], src, (x, y, dw, dh), cam.sharpen if (cam and z["role"] == "cam") else 0.0))
    black = (shot.bg[k] if shot.bg else None) == "black"
    return Scene(out, None if black else (0, 0, out_w, out_h))


def paste(out: np.ndarray, frame: np.ndarray, src: Rect, dst: Rect, sharp: float = 0.0) -> None:
    """Colle `frame[src]` redimensionné dans `out[dst]` (borné à la sortie)."""
    sx, sy, sw, sh = src
    x, y, dw, dh = dst
    if dw <= 0 or dh <= 0 or sw <= 0 or sh <= 0:
        return
    img = cv2.resize(frame[sy:sy + sh, sx:sx + sw], (dw, dh),
                     interpolation=cv2.INTER_LANCZOS4 if sharp else cv2.INTER_CUBIC)
    if sharp:
        img = sharpen(img, sharp)
    H, W = out.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + dw), min(H, y + dh)
    if x1 > x0 and y1 > y0:
        out[y0:y1, x0:x1] = img[y0 - y:y1 - y, x0 - x:x1 - x]


def paint(frame: np.ndarray, sc: Scene, out_w: int, out_h: int, band: int = 0) -> np.ndarray:
    out = np.zeros((out_h, out_w, 3), dtype=np.uint8)
    if sc.blur is not None:
        x, y, bw, bh = sc.blur
        out[y:y + bh, x:x + bw] = blurred_cover(frame, bw, bh)
    if band:
        out[:band] = band_background(frame, out_w, band)
    for p in sc.placements:
        paste(out, frame, p.src, p.dst, p.sharp)
    return out


def overlay_alpha(ov: dict, t: float) -> float:
    """Opacité d'une incrustation à l'instant source `t` : 0 hors de sa plage, fondu linéaire d'entrée et de sortie."""
    start, end = ov["start"], ov["end"]
    if not start - 1e-6 <= t < end - 1e-6:
        return 0.0
    fade = min(float(ov.get("fade") or 0.0), (end - start) / 2)
    if fade <= 0:
        return 1.0
    return max(0.0, min(1.0, (t - start) / fade, (end - t) / fade))


_IMAGES: dict[str, np.ndarray] = {}


def overlay_image(path: str) -> np.ndarray:
    """Image importée (BGR ou BGRA si transparente), lue une fois par rendu."""
    if path not in _IMAGES:
        img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
        if img is None:
            raise ValueError(f"image illisible : {path}")
        if img.ndim == 2:
            img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        _IMAGES[path] = img
    return _IMAGES[path]


def blend(out: np.ndarray, img: np.ndarray, dst: Rect, alpha: float) -> None:
    """Colle `img` (BGR ou BGRA, déjà à la taille de `dst`) sur `out` avec l'opacité `alpha` (× son canal alpha)."""
    x, y, dw, dh = dst
    H, W = out.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + dw), min(H, y + dh)
    if x1 <= x0 or y1 <= y0:
        return
    part = img[y0 - y:y1 - y, x0 - x:x1 - x]
    if part.shape[2] == 4:
        a = part[:, :, 3:4].astype(np.float32) / 255 * alpha
        part = part[:, :, :3]
    elif alpha >= 1:
        out[y0:y1, x0:x1] = part
        return
    else:
        a = np.float32(alpha)
    base = out[y0:y1, x0:x1].astype(np.float32)
    out[y0:y1, x0:x1] = (base + (part.astype(np.float32) - base) * a).astype(np.uint8)


def paint_overlays(out: np.ndarray, frame: np.ndarray, overlays, t: float) -> None:
    """Incrustations actives à l'instant source `t`, dans l'ordre (la dernière devant) : rectangle de la source, ou
    d'une image importée (`path`), recadré au format de la destination, avec son fondu."""
    for ov in overlays:
        alpha = overlay_alpha(ov, t)
        if alpha <= 0:
            continue
        x, y, dw, dh = ov["dst"]
        img = overlay_image(ov["path"]) if ov.get("path") else frame
        h, w = img.shape[:2]
        sx, sy, sw, sh = cover_rect(norm_rect(ov["src"], w, h), dw / dh)
        part = cv2.resize(img[sy:sy + sh, sx:sx + sw], (dw, dh), interpolation=cv2.INTER_CUBIC)
        blend(out, part, (x, y, dw, dh), alpha)


def compose(frame: np.ndarray, shot: ShotPlan, k: int, face_frac: float, out_w: int = 1080,
            out_h: int = 1920, band: int = 0, cam: CamLayout | None = None,
            game: GameLayout | None = None) -> np.ndarray:
    """`band` > 0 : bandeau de cette hauteur en haut pour le titre, l'image cadrée est placée en dessous.
    `cam` : mise en page camsplit pour toute l'image (le cadrage du plan est ignoré, sauf le centre du jeu).
    Zones réglées dans l'éditeur (`shot.zones[k]`) : fond, puis zones dans l'ordre."""
    if shot.zones and shot.zones[k] is not None:
        h, w = frame.shape[:2]
        return paint(frame, zone_scene(w, h, shot, k, face_frac, out_w, out_h, 0 if cam else band, cam, game),
                     out_w, out_h, 0 if cam else band)
    if cam is not None:
        return compose_camsplit(frame, cam, shot.gx[k] if shot.gx else 0.5, out_w, out_h)
    if band:
        return np.vstack([band_background(frame, out_w, band),
                          compose(frame, shot, k, face_frac, out_w, out_h - band, game=game)])
    layout = shot.layout[k]
    if layout == "STACK":
        panels = shot.panels[k] if shot.panels else None
        if panels:
            return crop_stack(frame, [], [], [], face_frac, out_w, out_h, panels)[0]
        return crop_stack(frame, [x[k] for x in shot.sx], [y[k] for y in shot.sy], shot.size, face_frac,
                          out_w, out_h)[0]
    if layout == "FIT":
        return fit_box(frame, shot.box, out_w, out_h)
    if layout == "GAME":
        return compose_game(frame, game or GameLayout(), shot.x[k], out_w, out_h)
    return crop_single(frame, shot.x[k], shot.zoom[k], out_w, out_h, shot.y[k] if shot.y else None)[0]
