import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.layout import choose_layout
from clipfactory.pipeline.analyze.tracking import Cand, Track

P = FramingParams()
CROP_WN = 1080 * 9 / 16 / 1920  # ≈ 0.316


def track(x, frames, area=0.1):
    side = area ** 0.5
    return Track(pts={i: Cand(x, 0.2, 0.06, (x - side / 2, 0.0, x + side / 2, side), True) for i in frames}, last=max(frames))


def layout(t0, t1, n):
    xs = [np.full(n, t0.mean_x()), np.full(n, t1.mean_x())]
    return choose_layout([t0, t1], xs, 0, n, 25.0, CROP_WN, P)


def test_far_apart_comparable_is_stack():
    assert set(layout(track(0.2, range(100)), track(0.8, range(100)), 100)) == {"STACK"}


def test_close_together_is_duo():
    assert set(layout(track(0.45, range(100)), track(0.55, range(100)), 100)) == {"DUO"}


def test_lost_person_leaves_only_the_other():
    labels = layout(track(0.2, range(100)), track(0.8, range(40)), 100)
    assert labels[:30] == ["STACK"] * 30
    assert labels[-40:] == ["S0"] * 40  # la personne de droite a disparu


def test_dominant_person_is_shown_alone():
    labels = layout(track(0.2, range(100), area=0.01), track(0.8, range(100), area=0.3), 100)
    assert set(labels) == {"S1"}


def test_dominance_hysteresis_holds_between_thresholds():
    big = Track(pts={}, last=99)
    for i in range(100):  # rapport qui oscille entre 2.0 et 3.0 : on reste en dominance une fois entrés
        area = 0.3 if i < 30 else (0.2 if (i // 10) % 2 else 0.3)
        side = area ** 0.5
        big.pts[i] = Cand(0.8, 0.2, 0.06, (0.8 - side / 2, 0, 0.8 + side / 2, side), True)
    labels = layout(track(0.2, range(100), area=0.1), big, 100)
    assert set(labels) == {"S1"}


def test_short_blip_is_absorbed():
    left = track(0.2, range(100))
    right = track(0.8, [i for i in range(100) if not 50 <= i < 70])  # 20 images de trou, présence lissée ±6
    labels = layout(left, right, 100)
    runs = [labels[0]] + [labels[i] for i in range(1, 100) if labels[i] != labels[i - 1]]
    assert all(labels.count(L) >= int(P.min_run_s * 25) for L in set(labels))
    assert runs[0] == "STACK"


def test_presence_window_bridges_short_gaps_only():
    p = P.model_copy(update={"min_run_s": 0})  # sans absorption, pour isoler l'effet de la fenêtre de présence
    left = track(0.2, range(100))
    short_gap = track(0.8, [i for i in range(100) if not 50 <= i < 60])  # 10 images < 2 × 6 : comblé
    xs = [np.full(100, 0.2), np.full(100, 0.8)]
    assert set(choose_layout([left, short_gap], xs, 0, 100, 25.0, CROP_WN, p)) == {"STACK"}
    long_gap = track(0.8, [i for i in range(100) if not 40 <= i < 70])  # 30 images : le centre du trou est vide
    labels = choose_layout([left, long_gap], xs, 0, 100, 25.0, CROP_WN, p)
    assert labels[55] == "S0" and labels[30] == "STACK" and labels[80] == "STACK"
