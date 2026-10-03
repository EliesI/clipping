import cv2
import numpy as np

import pytest
from clipfactory.pipeline.analyze.cuts import detect_shots

pytestmark = pytest.mark.video


def blocks(seed, h=360, w=640):
    """Image en gros pavés gris aléatoires : même histogramme d'une graine à l'autre, pixels très différents."""
    grid = np.random.default_rng(seed).integers(0, 256, (6, 8), dtype=np.uint8)
    gray = np.kron(grid, np.ones((h // 6, w // 8), np.uint8))
    return np.repeat(gray[:, :, None], 3, axis=2)


def solid(bgr, n, h=36, w=64):
    return np.tile(np.array(bgr, np.uint8), (n, h, w, 1))


def test_cut_between_same_colored_shots():
    frames = np.stack([blocks(1)] * 20 + [blocks(2)] * 20)
    assert detect_shots(frames) == [(0, 20), (20, 40)]


def test_cut_on_color_change():
    frames = np.concatenate([solid((0, 0, 255), 10), solid((255, 0, 0), 10)])
    assert detect_shots(frames) == [(0, 10), (10, 20)]


def test_slow_pan_is_not_a_cut():
    grad = np.tile(np.linspace(0, 255, 800, dtype=np.float32), (360, 1))
    frames = np.stack([np.repeat(grad[:, i * 2:i * 2 + 640, None], 3, axis=2).astype(np.uint8) for i in range(30)])
    assert detect_shots(frames) == [(0, 30)]


def test_short_last_shot_is_merged():
    frames = np.concatenate([solid((0, 0, 255), 10), solid((255, 0, 0), 3)])
    assert detect_shots(frames) == [(0, 13)]


def test_empty():
    assert detect_shots(np.zeros((0, 36, 64, 3), np.uint8)) == []


def test_fast_pan_no_cut_with_diff_ratio():
    """La clause diff_ratio protège contre les vraies différences de pixels sans coupe.
    Pavés aléatoires à chaque frame : chaque diff > 18 (pixels très différents),
    mais histogramme identique (même distribution). Sans diff_ratio, couperait tous les 6 frames."""
    # Chaque frame a des pavés aléatoires différents (graine différente)
    # → pixels très différents d'une frame à l'autre (diff >> 18)
    # → mais histogramme reste identique (même grille aléatoire)
    frames = np.stack([blocks(100 + i) for i in range(25)])
    # Doit être un seul shot : diff > 18 seul n'est pas suffisant sans diff_ratio
    assert detect_shots(frames) == [(0, 25)]


def test_cut_on_hue_change_same_luminance():
    """La clause histogramme détecte les changements de teinte à luminance égale.
    Rouge (0, 0, 255) et vert (0, 130, 0) en BGR ont le même gris (76) : l'écart de pixels est nul,
    seule la teinte (0 contre 60) distingue les deux plans."""
    red, green = (0, 0, 255), (0, 130, 0)
    gray = [int(cv2.cvtColor(np.array([[c]], np.uint8), cv2.COLOR_BGR2GRAY)[0, 0]) for c in (red, green)]
    assert abs(gray[0] - gray[1]) < 18  # la clause de saut de pixels ne peut pas voir la coupe
    frames = np.concatenate([solid(red, 10), solid(green, 10)])
    assert detect_shots(frames) == [(0, 10), (10, 20)]


def test_interior_cut_suppressed_by_min_len():
    """La clause min_len supprime les coupes espacées de < 6 frames.
    Rouge 10 frames, Vert 3 frames, Bleu 10 frames : la coupe à 13 est supprimée."""
    frames = np.concatenate([
        solid((0, 0, 255), 10),        # Rouge
        solid((0, 255, 0), 3),         # Vert (3 frames seulement)
        solid((255, 0, 0), 10)         # Bleu
    ])
    # Sans min_len, aurait deux coupes à 10 et 13 : [(0,10), (10,13), (13,23)]
    # Avec min_len=6, la coupe à 13 est supprimée : [(0,10), (10,23)]
    assert detect_shots(frames) == [(0, 10), (10, 23)]
