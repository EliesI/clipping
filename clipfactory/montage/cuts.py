"""Passages coupés à l'intérieur d'un clip (lot B de l'éditeur). Tout reste en temps source ; le rendu saute les
images coupées, raboute le son, et recale sous-titres, bandes, B-roll et musiques sur le temps du clip coupé.

Les coupes sont calées sur les images du plan (même arrondi que slice_plan) : l'aperçu de l'éditeur
(web/src/lib/cuts.ts) fait le même calcul, vérifié par la fixture partagée."""
from collections.abc import Sequence

from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan

Frames = list[tuple[int, int]]


def removed_frames(plan: ClipPlan, cuts: Sequence) -> Frames:
    """Intervalles d'images [a, b) retirés, relatifs au début du plan, triés et fusionnés."""
    spans = []
    for c in cuts:
        a = max(0, min(plan.frames, round((c.start - plan.start) * plan.fps)))
        b = max(0, min(plan.frames, round((c.end - plan.start) * plan.fps)))
        if b > a:
            spans.append((a, b))
    out: Frames = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def out_offset(t: float, start: float, fps: float, removed: Frames) -> float:
    """Instant source `t` → secondes depuis le début du clip coupé (un instant coupé tombe sur la jonction)."""
    rel, gone = t - start, 0.0
    for a, b in removed:
        lo, hi = a / fps, b / fps
        if rel >= hi:
            gone += hi - lo
        elif rel > lo:
            return lo - gone
        else:
            break
    return rel - gone


def kept_spans(frames: int, removed: Frames) -> Frames:
    """Intervalles d'images gardés [a, b)."""
    out, cur = [], 0
    for a, b in removed:
        if a > cur:
            out.append((cur, a))
        cur = max(cur, b)
    if cur < frames:
        out.append((cur, frames))
    return out


def cut_plan(plan: ClipPlan, removed: Frames) -> ClipPlan:
    """Plan du clip coupé : seulement les images gardées, réindexées ; une coupe sépare deux plans."""
    if not removed:
        return plan
    keep = kept_spans(plan.frames, removed)
    shots: list[ShotPlan] = []
    n = 0
    for sh in plan.shots:
        for ka, kb in keep:
            lo, hi = max(sh.a, ka), min(sh.b, kb)
            if hi <= lo:
                continue
            i, j = lo - sh.a, hi - sh.a
            shots.append(sh.model_copy(update={
                "a": n, "b": n + hi - lo, "layout": sh.layout[i:j], "x": sh.x[i:j], "zoom": sh.zoom[i:j],
                "sx": [v[i:j] for v in sh.sx] if sh.sx else None, "sy": [v[i:j] for v in sh.sy] if sh.sy else None,
                "tops": [v[i:j] for v in sh.tops] if sh.tops else None, "gx": sh.gx[i:j] if sh.gx else None,
                "y": sh.y[i:j] if sh.y else None, "panels": sh.panels[i:j] if sh.panels else None,
                "fx": sh.fx[i:j] if sh.fx else None}))
            n += hi - lo
    shots.sort(key=lambda s: s.a)
    return plan.model_copy(update={"frames": n, "end": plan.start + n / plan.fps, "shots": shots})


def in_cut(t: float, start: float, fps: float, removed: Frames) -> bool:
    rel = t - start
    return any(a / fps - 1e-6 <= rel < b / fps - 1e-6 for a, b in removed)


def remap_words(words: list[dict], start: float, fps: float, removed: Frames) -> list[dict]:
    """Mots hors des coupes, aux instants du clip coupé ; `s0`, `e0` : instants source d'origine (éditeur)."""
    if not removed:
        return words
    out = []
    for w in words:
        if in_cut((w["s"] + w["e"]) / 2, start, fps, removed):
            continue
        out.append({**w, "s0": w.get("s0", w["s"]), "e0": w.get("e0", w["e"]),
                    "s": start + out_offset(w["s"], start, fps, removed),
                    "e": start + out_offset(w["e"], start, fps, removed)})
    return out


def remap_span(s: float, e: float, start: float, fps: float, removed: Frames) -> tuple[float, float] | None:
    """Intervalle source → intervalle du clip coupé (instants absolus `start + décalage`) ; None s'il disparaît."""
    a, b = start + out_offset(s, start, fps, removed), start + out_offset(e, start, fps, removed)
    return (a, b) if b - a > 1e-3 else None
