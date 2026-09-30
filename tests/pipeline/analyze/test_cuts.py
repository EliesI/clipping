import numpy as np

from clipfactory.pipeline.analyze.cuts import detect_shots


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
