import numpy as np

import pytest
from clipfactory.config import TemplateConfig, TitleBar
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.render.band import title_band, title_bottom
from clipfactory.pipeline.render.subtitles import build_ass
from clipfactory.pipeline.render.frame import compose, face_top_out

pytestmark = pytest.mark.video

TPL = TemplateConfig()  # titre : margin_v 220, 72 px


def single(tops, layout="S0", n=None):
    n = n or len(tops)
    return ShotPlan(a=0, b=n, layout=[layout] * n, x=[0.5] * n, zoom=[1080] * n, tops=[tops])


def plan(*shots, fps=25.0):
    return ClipPlan(start=0, end=1, fps=fps, fps_str="25/1", src_w=1920, src_h=1080,
                    frames=shots[-1].b, shots=list(shots))


def test_face_top_in_output_pixels():
    assert face_top_out(single([0.2]), 0, 1920, 1080, 0.28) == 0.2 * 1920
    zoomed = ShotPlan(a=0, b=1, layout=["S0"], x=[0.5], zoom=[540], tops=[[0.1]])
    assert face_top_out(zoomed, 0, 1920, 1080, 0.28) == 0.1 * 1080 * 1920 / 540
    assert face_top_out(ShotPlan(a=0, b=1, layout=["S0"], x=[0.5], zoom=[1080]), 0, 1920, 1080, 0.28) is None


def test_face_top_uses_shown_person():
    two = ShotPlan(a=0, b=1, layout=["S1"], x=[0.5], zoom=[1080], tops=[[0.1], [0.4]])
    assert face_top_out(two, 0, 1920, 1080, 0.28) == 0.4 * 1920
    two.layout = ["DUO"]
    assert face_top_out(two, 0, 1920, 1080, 0.28) == 0.1 * 1920


def test_band_only_when_a_face_is_under_the_title():
    title = "Le bouton sans nom qui coûte un procès"
    bottom = title_bottom(title, TPL)
    assert 300 < bottom < 450
    assert title_band(plan(single([0.45] * 50)), title, TPL, 0.28) == 0           # visage bien plus bas
    band = title_band(plan(single([0.15] * 50)), title, TPL, 0.28)
    tb = TPL.title_bar
    assert band == 2 * 72 + 2 * (tb.box_padding + tb.band_padding) and band < bottom  # juste la taille du titre
    assert title_band(plan(single([0.15] * 50)), None, TPL, 0.28) == 0           # pas de titre
    off = TemplateConfig(title_bar=TitleBar(avoid_faces=False))
    assert title_band(plan(single([0.15] * 50)), title, off, 0.28) == 0


def test_brief_overlap_is_tolerated():
    brief = single([0.15] * 5 + [0.45] * 45)  # 0,2 s sous le titre
    assert title_band(plan(brief), "Titre", TPL, 0.28) == 0


def test_screen_capture_never_triggers_band():
    fit = ShotPlan(a=0, b=50, layout=["FIT"] * 50, x=[0.5] * 50, zoom=[1080] * 50)
    assert title_band(plan(fit), "Titre", TPL, 0.28) == 0


def test_compose_with_band_keeps_output_size():
    frame = np.full((1080, 1920, 3), 200, np.uint8)
    for s in (single([0.2]), ShotPlan(a=0, b=1, layout=["STACK"], x=[0.5], zoom=[1080], sx=[[0.2], [0.8]],
                                      sy=[[0.3], [0.3]], size=[0.06, 0.06], tops=[[0.2], [0.2]]),
              ShotPlan(a=0, b=1, layout=["FIT"], x=[0.5], zoom=[1080])):
        out = compose(frame, s, 0, 0.28, band=420)
        assert out.shape == (1920, 1080, 3)
        assert out[:420].mean() < out[420:].mean()  # bandeau assombri au-dessus de l'image


def test_title_centred_in_band():
    ass = build_ass([], 0.0, 1.0, "Le bouton sans nom qui coûte un procès", TPL, [], band=208)
    title = next(l for l in ass.splitlines() if ",Title," in l)
    assert "\\an8\\pos(540,32)}" in title  # (208 - 2 × 72) / 2
