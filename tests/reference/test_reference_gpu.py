"""Non-régression sur des plans réels validés à l'œil pendant le prototype (spec §13, critère de succès 2)."""
from pathlib import Path

import numpy as np
import pytest

from clipfactory.config import FramingParams
from clipfactory.media import probe, read_frames
from clipfactory.pipeline.analyze.cuts import detect_shots
from clipfactory.pipeline.analyze.detect import Detector
from clipfactory.pipeline.analyze.handler import _ocr
from clipfactory.pipeline.analyze.plan import analysis_size, build_plan

FIXTURES = Path("/app/data/fixtures")
pytestmark = [pytest.mark.gpu, pytest.mark.timeout(1800)]  # OCR sur CPU : plusieurs minutes par vidéo


def plan_of(path):
    info = probe(path)
    aw, ah = analysis_size(info.width, info.height)
    frames = read_frames(path, 0, info.duration, aw, ah)
    dets = Detector(Path("/app/data/models")).detect(frames)
    return build_plan(frames, dets, detect_shots(frames), _ocr(), FramingParams(), src_w=info.width,
                      src_h=info.height, fps=info.fps, fps_str=info.fps_str, start=0, end=info.duration)


def per_frame(plan, attr):
    out = []
    for shot in plan.shots:
        out += getattr(shot, attr)
    return out


@pytest.mark.skipif(not (FIXTURES / "vlog_pullup.mp4").exists(), reason="fixture absente")
def test_pullups_show_one_person_and_conversation_is_split():
    plan = plan_of(FIXTURES / "vlog_pullup.mp4")
    layout = per_frame(plan, "layout")
    fps = plan.fps
    pullups = layout[int(52 * fps):int(71 * fps)]
    assert sum(L in ("S0", "S1") for L in pullups) >= 0.9 * len(pullups)   # Sara seule pendant les tractions
    talk = layout[int(24 * fps):int(34 * fps)]
    assert sum(L == "STACK" for L in talk) >= 0.7 * len(talk)             # écran partagé pendant la discussion
    assert plan.fallback_ratio() < 0.2


@pytest.mark.skipif(not (FIXTURES / "fr_short.mp4").exists(), reason="fixture absente")
def test_burned_in_text_triggers_zoom_only_where_it_appears():
    plan = plan_of(FIXTURES / "fr_short.mp4")
    zoom = np.array(per_frame(plan, "zoom"))
    fps = plan.fps
    during = zoom[int(4.3 * fps):int(6.5 * fps)]     # « lui donner les bonnes instructions »
    assert (during < plan.src_h).mean() >= 0.8
    after = zoom[int(12 * fps):int(20 * fps)]         # plans sans texte incrusté
    assert (after == plan.src_h).mean() >= 0.9
