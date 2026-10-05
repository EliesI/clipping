"""Garde l'aperçu de l'éditeur aligné sur le moteur : les mêmes entrées donnent les mêmes rectangles.
Régénérer la fixture : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"""
import json
import os
from pathlib import Path

from clipfactory.pipeline.render.frame import cam_rect, game_rect, game_rects, panel_rects, single_rect, stack_rects

FIXTURE = Path(__file__).resolve().parents[2] / "web/src/lib/__fixtures__/framing.json"
CASES = {
    "single": [[1920, 1080, cx, ch, 1080, 1920] for cx in (0.0, 0.31, 0.5, 0.97) for ch in (1080, 700)]
              + [[1080, 1920, 0.5, 1920, 1080, 1920], [1080, 1080, 0.5, 1080, 1080, 1708]]
              # recadrage manuel : centre vertical
              + [[1920, 1080, 0.4, 600, 1080, 1920, cy] for cy in (0.0, 0.37, 0.5, 1.0)]
              + [[1920, 1080, 0.5, 1080, 1080, 1920, 0.3]],
    # écran partagé recadré à la main : (w, h, panneaux, out_w, out_h)
    "panels": [[1920, 1080, [[0.25, 0.5, 0.5], [0.75, 0.4, 0.3]], 1080, 1920],
               [1920, 1080, [[0.0, 0.0, 1.0], [1.0, 1.0, 0.01]], 1080, 1708],
               [1280, 720, [[0.6, 0.33, 0.45], [0.1, 0.9, 0.2]], 1080, 1920]],
    "stack": [[1920, 1080, [0.2, 0.8], [0.3, 0.35], [0.06, 0.1], 0.28, 1080, 1920],
              [1280, 720, [0.1, 0.95], [0.05, 0.9], [0.2, 0.02], 0.28, 1080, 1500]],
    # jeu sur fond flou : (w, h, frac, x, out_w, out_h, offset_y)
    "game": [[1920, 1080, 0.7, 0.5, 1080, 1920, -80], [1920, 1080, 0.5, 0.0, 1080, 1920, -80],
             [1920, 1080, 1.0, 0.9, 1080, 1708, 0], [1280, 720, 0.85, 0.97, 1080, 1920, 120]],
    # camsplit : webcam (box, w, h, out_w, cam_h) et jeu (w, h, gx, out_w, game_h)
    "cam": [[[16, 266, 304, 168], 1920, 1080, 1080, 608], [[1500, 20, 400, 300], 1920, 1080, 1080, 700]],
    "gamecrop": [[1920, 1080, 0.5, 1080, 1312], [1920, 1080, 0.05, 1080, 1312], [1280, 720, 0.9, 1080, 1220]],
}


# passages coupés : (début du plan, fps, images, bornes du montage, coupes, instants sondés)
CUTS = [[100.0, 25.0, 500, [101.02, 116.0], [[103.0, 104.5], [104.0, 105.02], [110.31, 111.0]],
         [101.5, 103.5, 104.9, 106.0, 110.5, 115.0]],
        [0.0, 29.97, 300, [0.5, 9.5], [[0.4, 1.0], [5.0, 5.5]], [0.6, 1.2, 5.25, 9.0]]]


def _cuts_case(start, fps, frames, trim, cuts, probes):
    from clipfactory.montage.apply import slice_plan
    from clipfactory.montage.cuts import out_offset, removed_frames
    from clipfactory.montage.model import Cut
    from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
    plan = ClipPlan(start=start, end=start + frames / fps, fps=fps, fps_str="x", src_w=1920, src_h=1080, frames=frames,
                    shots=[ShotPlan(a=0, b=frames, layout=["S0"] * frames, x=[0.5] * frames, zoom=[1080] * frames)])
    sp = slice_plan(plan, *trim)
    rem = removed_frames(sp, [Cut(start=a, end=b) for a, b in cuts])
    return {"removed": [list(r) for r in rem], "offsets": [round(out_offset(t, sp.start, fps, rem), 6) for t in probes]}


def build() -> dict:
    return {"single": [{"args": a, "rect": list(single_rect(*a))} for a in CASES["single"]],
            "stack": [{"args": a, "rects": [list(r) for r in stack_rects(*a)]} for a in CASES["stack"]],
            "panels": [{"args": a, "rects": [list(r) for r in panel_rects(*a)]} for a in CASES["panels"]],
            "game": [{"args": a, "rects": [list(r) for r in game_rects(*a)]} for a in CASES["game"]],
            "cam": [{"args": a, "rect": list(cam_rect(tuple(a[0]), *a[1:]))} for a in CASES["cam"]],
            "gamecrop": [{"args": a, "rect": list(game_rect(*a))} for a in CASES["gamecrop"]],
            "cuts": [{"args": a, **_cuts_case(*a)} for a in CUTS]}


def test_fixture_up_to_date():
    expected = build()
    if os.environ.get("CF_UPDATE_FIXTURES"):
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(expected, indent=1))
    assert FIXTURE.exists() and json.loads(FIXTURE.read_text()) == expected, \
        "fixture périmée : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"
