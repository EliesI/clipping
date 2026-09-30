import numpy as np
import pytest

from clipfactory.pipeline.analyze.plan import ShotPlan
from clipfactory.pipeline.render.frame import compose, crop_single

SIZES = [(1920, 1080), (1280, 720), (3840, 2160), (1080, 1920), (1080, 1080)]


def shot(layout, n=2, h=1080):
    return ShotPlan(a=0, b=n, layout=[layout] * n, x=[0.5] * n, zoom=[h] * n,
                    sx=[[0.2] * n, [0.8] * n], sy=[[0.3] * n, [0.3] * n], size=[0.06, 0.06],
                    box=[0.2, 0.3, 0.6, 0.4])


@pytest.mark.parametrize("w,h", SIZES)
@pytest.mark.parametrize("layout", ["S0", "DUO", "STACK", "FIT"])
def test_compose_any_source_size(w, h, layout):
    frame = np.random.default_rng(0).integers(0, 255, (h, w, 3), dtype=np.uint8)
    out = compose(frame, shot(layout, h=h), 0, face_frac=0.28)
    assert out.shape == (1920, 1080, 3) and out.dtype == np.uint8


def test_zoomed_single_crop():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    out = compose(frame, ShotPlan(a=0, b=1, layout=["S0"], x=[0.5], zoom=[800]), 0, face_frac=0.28)
    assert out.shape == (1920, 1080, 3)


def test_crop_single_follows_center_and_clamps():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    _, [(x_left, _, w, h)] = crop_single(frame, 0.0, 1080)
    _, [(x_mid, _, _, _)] = crop_single(frame, 0.5, 1080)
    _, [(x_right, _, _, _)] = crop_single(frame, 1.0, 1080)
    assert (w, h) == (608, 1080) and x_left == 0 and x_right == 1920 - 608 and x_mid == 656


def test_fit_without_box_shows_whole_frame():
    # image entière mise à la largeur 1080, centrée (un peu au-dessus du milieu) sur le fond flou
    frame = np.full((1080, 1920, 3), 200, np.uint8)
    frame[:, :40] = frame[:, -40:] = 0  # bords sombres : doivent rester visibles
    out = compose(frame, ShotPlan(a=0, b=1, layout=["FIT"], x=[0.5], zoom=[1080]), 0, face_frac=0.28)
    assert out.shape == (1920, 1080, 3)
    fg_h = int(1080 * 1080 / 1920)
    top = (1920 - fg_h) // 2 - 80
    mid = top + fg_h // 2
    assert out[mid, :5].max() < 30 and out[mid, -5:].max() < 30 and out[mid, 540].min() > 190
