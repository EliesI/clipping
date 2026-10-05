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


def build() -> dict:
    return {"single": [{"args": a, "rect": list(single_rect(*a))} for a in CASES["single"]],
            "stack": [{"args": a, "rects": [list(r) for r in stack_rects(*a)]} for a in CASES["stack"]],
            "panels": [{"args": a, "rects": [list(r) for r in panel_rects(*a)]} for a in CASES["panels"]],
            "game": [{"args": a, "rects": [list(r) for r in game_rects(*a)]} for a in CASES["game"]],
            "cam": [{"args": a, "rect": list(cam_rect(tuple(a[0]), *a[1:]))} for a in CASES["cam"]],
            "gamecrop": [{"args": a, "rect": list(game_rect(*a))} for a in CASES["gamecrop"]]}


def test_fixture_up_to_date():
    expected = build()
    if os.environ.get("CF_UPDATE_FIXTURES"):
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(expected, indent=1))
    assert FIXTURE.exists() and json.loads(FIXTURE.read_text()) == expected, \
        "fixture périmée : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"
