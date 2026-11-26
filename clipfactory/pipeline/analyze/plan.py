"""Plan de cadrage d'un clip : pour chaque image, quel cadrage et où. Ne dépend pas du style (spec §5.2)."""
import numpy as np
from pydantic import BaseModel

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.layout import choose_layout
from clipfactory.pipeline.analyze.screens import content_box
from clipfactory.pipeline.analyze.speakers import is_speaker
from clipfactory.pipeline.analyze.textzones import OcrFn, text_runs
from clipfactory.pipeline.analyze.tracking import FrameDets, Track, camera_path, main_people, track_shot

PLAN_VERSION = "plan/v1"


class ShotPlan(BaseModel):
    a: int
    b: int
    layout: list[str]                  # par image : S0, S1, DUO, STACK, FIT
    x: list[float]                     # centre horizontal du cadre unique (normalisé)
    zoom: list[int]                    # hauteur de recadrage en pixels source (cadre unique)
    sx: list[list[float]] | None = None
    sy: list[list[float]] | None = None
    size: list[float] | None = None
    box: list[float] | None = None     # zone utile d'une capture d'écran (FIT)
    tops: list[list[float]] | None = None  # par personne (ordre de sx) et par image : haut du visage (normalisé)
    fallback: bool = False             # ancien cadrage centré par défaut (gardé pour les anciens plans)
    gx: list[float] | None = None      # mise en page camsplit : centre horizontal de la zone jeu (normalisé)
    # recadrage manuel de l'éditeur (jamais écrit par l'analyse) : centre vertical du cadre unique (None : en haut)
    # et cadres de l'écran partagé ([cx, cy, largeur] normalisés par panneau, None : automatiques), par image
    y: list[float | None] | None = None
    panels: list[list[list[float]] | None] | None = None
    fx: list[float | None] | None = None   # centre horizontal de la personne suivie (clic de l'éditeur), par image
    # mise en page réglée à la main dans l'éditeur (jamais écrite par l'analyse), par image : zones (dicts ZoneSlot)
    # et fond hors des zones ; None : mise en page automatique
    zones: list[list[dict] | None] | None = None
    bg: list[str | None] | None = None


class ClipPlan(BaseModel):
    version: str = PLAN_VERSION
    start: float
    end: float
    fps: float
    fps_str: str
    src_w: int
    src_h: int
    frames: int
    shots: list[ShotPlan]
    # suivis demandés dans l'éditeur, calculés dans ce plan : [début, fin, instant, x, y] (temps source)
    follows: list[list[float]] = []

    def locate(self, i: int) -> tuple[ShotPlan, int]:
        for shot in self.shots:
            if i < shot.b:
                return shot, max(0, i - shot.a)
        last = self.shots[-1]
        return last, last.b - last.a - 1

    def seams(self) -> list[tuple[float, float]]:
        """Intervalles (s, relatifs au début du clip) en écran partagé : les sous-titres passent sur la jonction."""
        spans = []
        for shot in self.shots:
            k = 0
            while k < len(shot.layout):
                if shot.layout[k] != "STACK":
                    k += 1
                    continue
                j = k
                while j < len(shot.layout) and shot.layout[j] == "STACK":
                    j += 1
                spans.append((round((shot.a + k) / self.fps, 3), round((shot.a + j) / self.fps, 3)))
                k = j
        return spans

    def fallback_ratio(self) -> float:
        return sum(s.b - s.a for s in self.shots if s.fallback) / max(1, self.frames)


def analysis_size(w: int, h: int, longest: int = 640) -> tuple[int, int]:
    scale = longest / max(w, h)
    return int(round(w * scale / 2)) * 2, int(round(h * scale / 2)) * 2


def face_tops(track: Track, a: int, b: int, aspect: float, side: float = -0.6) -> list[float]:
    """Haut du visage par image (y normalisé) : centre moins 0,6 hauteur de visage (visage ≈ carré en pixels),
    trous interpolés, médiane sur 5 images pour ignorer les détections isolées. `side` = +0,6 : le bas."""
    n = b - a
    raw = np.full(n, np.nan)
    for i, c in track.pts.items():
        raw[i - a] = c.y + side * c.size * aspect
    known = np.flatnonzero(~np.isnan(raw))
    raw = np.interp(np.arange(n), known, raw[known])
    return [round(float(np.median(raw[max(0, k - 2):k + 3])), 4) for k in range(n)]


def _inside(x: float, y: float, box: tuple[float, float, float, float], pad: float = 0.1) -> bool:
    bx, by, bw, bh = box
    return bx - pad * bw <= x <= bx + (1 + pad) * bw and by - pad * bh <= y <= by + (1 + pad) * bh


def game_path(dets: list[FrameDets], a: int, b: int, fps: float, cam: tuple[float, float, float, float],
              p: FramingParams) -> list[float]:
    """Centre horizontal de la zone jeu (mise en page camsplit), par image : le corps le plus présent hors de la
    webcam (`cam` normalisée x, y, w, h), lissé comme le cadrage ; centre de l'image sans personne."""
    n = b - a
    game: list[FrameDets] = [{"persons": [], "faces": []} for _ in range(a)]
    for d in dets[a:b]:
        game.append({"persons": [q for q in d["persons"] if not _inside((q[0] + q[2]) / 2, (q[1] + q[3]) / 2, cam)],
                     "faces": [f for f in d["faces"] if not _inside(f[0], f[1], cam)]})
    present = sorted((t for t in track_shot(game, a, b) if len(t.pts) >= p.min_presence * n),
                     key=lambda t: len(t.pts), reverse=True)
    if not present:
        return [0.5] * n
    return [round(float(v), 4) for v in camera_path(present[0], a, b, fps, 0, p.dead_zone, p.smooth_s)]


def follow_paths(out: list[ShotPlan], dets: list[FrameDets], follows: list[list[float]], start: float, fps: float,
                 p: FramingParams) -> None:
    """Personne cliquée dans l'éditeur : dans chaque plan touché par le segment, la piste (corps ou visage) la plus
    proche du point cliqué, à l'image du clic (ou à l'image du plan la plus proche), suivie comme le cadrage
    automatique ; son centre horizontal va dans `fx` pour les images du segment."""
    n_all = len(dets)
    for s0, s1, t, x, y in follows:
        fa, fb = max(0, round((s0 - start) * fps)), min(n_all, round((s1 - start) * fps))
        ft = min(max(round((t - start) * fps), 0), n_all - 1)
        for sh in out:
            lo, hi = max(sh.a, fa), min(sh.b, fb)
            if hi <= lo:
                continue
            ref = min(max(ft, sh.a), sh.b - 1)
            best, best_d = None, float("inf")
            for tr in track_shot(dets, sh.a, sh.b):
                k = min(tr.pts, key=lambda i: abs(i - ref))
                c = tr.pts[k]
                d = (c.x - x) ** 2 + (c.y - y) ** 2 + (0.02 * abs(k - ref) / max(1.0, fps)) ** 2
                if d < best_d:
                    best, best_d = tr, d
            if best is None:
                continue
            path = camera_path(best, sh.a, sh.b, fps, 0, p.dead_zone, p.smooth_s)
            if sh.fx is None:
                sh.fx = [None] * (sh.b - sh.a)
            for i in range(lo, hi):
                sh.fx[i - sh.a] = round(float(path[i - sh.a]), 4)


def build_plan(frames: np.ndarray, dets: list[FrameDets], shots: list[tuple[int, int]], ocr_fn: OcrFn,
               p: FramingParams, *, src_w: int, src_h: int, fps: float, fps_str: str, start: float,
               end: float, speakers: np.ndarray | None = None, cam_box: list[int] | None = None,
               follows: list[list[float]] | None = None) -> ClipPlan:
    """`speakers` : empreintes des orateurs de la vidéo. Seuls eux sont cadrés ; un plan sans orateur est un
    B-roll montré en entier. None : pas de filtre (toute personne présente est cadrée).
    `cam_box` : webcam incrustée [x, y, w, h] en pixels source ; chaque plan reçoit alors le centre de sa zone jeu."""
    crop_wn = min(1.0, src_h * 9 / 16 / src_w)
    max_zoom_frac = p.zoom_max_h / 1080
    out: list[ShotPlan] = []
    for a, b in shots:
        n = b - a
        tracks = track_shot(dets, a, b)
        if speakers is not None:
            tracks = [t for t in tracks if is_speaker(t, speakers, p.speaker_sim, p.speaker_min_match)]
        people = main_people(tracks, n, p)
        if not people:
            # Personne à suivre (ou B-roll sans orateur) : capture d'écran sombre → zone utile ; sinon l'image
            # entière (FIT sans zone), plutôt qu'un recadrage centré qui couperait du texte au hasard.
            out.append(ShotPlan(a=a, b=b, layout=["FIT"] * n, x=[0.5] * n, zoom=[src_h] * n,
                                box=content_box(frames, a, b)))
            continue
        zoom = np.full(n, src_h, dtype=int)
        bottoms = np.max([face_tops(t, a, b, src_w / src_h, side=0.6) for t in people], axis=0)
        for lo, hi, top in text_runs(ocr_fn, frames, a, b, p):
            frac = min(max_zoom_frac, top - 0.05)
            if bottoms[lo - a:hi - a].max() <= frac:  # sinon le zoom couperait la personne suivie
                zoom[lo - a:hi - a] = int(frac * src_h) // 2 * 2
        people.sort(key=lambda t: t.mean_x())
        xs = [camera_path(t, a, b, fps, 0, p.dead_zone, p.smooth_s) for t in people]
        layout = choose_layout(people, xs, a, b, fps, crop_wn, p) if len(people) == 2 else ["S0"] * n
        x = [float(xs[0][k] if L == "S0" else xs[-1][k] if L == "S1" else (xs[0][k] + xs[-1][k]) / 2)
             for k, L in enumerate(layout)]
        shot = ShotPlan(a=a, b=b, layout=layout, x=x, zoom=zoom.tolist(),
                        tops=[face_tops(t, a, b, src_w / src_h) for t in people])
        if "STACK" in layout:
            shot.sx = [v.tolist() for v in xs]
            shot.sy = [camera_path(t, a, b, fps, 1, p.dead_zone, p.smooth_s).tolist() for t in people]
            shot.size = [float(np.median([c.size for c in t.pts.values()])) for t in people]
        out.append(shot)
    if cam_box is not None:
        cam = (cam_box[0] / src_w, cam_box[1] / src_h, cam_box[2] / src_w, cam_box[3] / src_h)
        for shot in out:
            shot.gx = game_path(dets, shot.a, shot.b, fps, cam, p) if p.game_follow else [0.5] * (shot.b - shot.a)
    follows = sorted(follows or [])
    if follows:
        follow_paths(out, dets, follows, start, fps, p)
    return ClipPlan(start=start, end=end, fps=fps, fps_str=fps_str, src_w=src_w, src_h=src_h,
                    frames=len(frames), shots=out, follows=follows)
