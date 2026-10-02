"""Garde l'aperçu de l'éditeur aligné sur le moteur : les mêmes entrées donnent les mêmes rectangles.
Régénérer la fixture : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"""
import json
import os
from pathlib import Path

from clipfactory.pipeline.render.frame import single_rect, stack_rects

FIXTURE = Path(__file__).resolve().parents[2] / "web/src/lib/__fixtures__/framing.json"
CASES = {
    "single": [[1920, 1080, cx, ch, 1080, 1920] for cx in (0.0, 0.31, 0.5, 0.97) for ch in (1080, 700)]
              + [[1080, 1920, 0.5, 1920, 1080, 1920], [1080, 1080, 0.5, 1080, 1080, 1708]],
    "stack": [[1920, 1080, [0.2, 0.8], [0.3, 0.35], [0.06, 0.1], 0.28, 1080, 1920],
              [1280, 720, [0.1, 0.95], [0.05, 0.9], [0.2, 0.02], 0.28, 1080, 1500]],
}


def build() -> dict:
    return {"single": [{"args": a, "rect": list(single_rect(*a))} for a in CASES["single"]],
            "stack": [{"args": a, "rects": [list(r) for r in stack_rects(*a)]} for a in CASES["stack"]]}


def test_fixture_up_to_date():
    expected = build()
    if os.environ.get("CF_UPDATE_FIXTURES"):
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(expected, indent=1))
    assert FIXTURE.exists() and json.loads(FIXTURE.read_text()) == expected, \
        "fixture périmée : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"
