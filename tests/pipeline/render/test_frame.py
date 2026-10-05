import numpy as np
import pytest

from clipfactory.pipeline.analyze.plan import ShotPlan
from clipfactory.pipeline.render.frame import compose, crop_single, panel_rects, single_rect

pytestmark = pytest.mark.video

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


# --- mise en page camsplit : webcam en haut, jeu en bas ---

from clipfactory.pipeline.render.frame import CamLayout, cam_rect, game_rect  # noqa: E402

CAM = (16, 266, 304, 168)   # webcam de la vidéo 4 (source 1920×1080)


def stream_frame(w=1920, h=1080, box=CAM, cam_color=(30, 60, 200)):
    frame = np.random.default_rng(1).integers(60, 255, (h, w, 3), dtype=np.uint8)
    x, y, bw, bh = box
    frame[y:y + bh, x:x + bw] = cam_color
    return frame


@pytest.mark.parametrize("w,h", [(1920, 1080), (1280, 720), (3840, 2160)])
def test_camsplit_dimensions(w, h):
    box = (int(CAM[0] * w / 1920), int(CAM[1] * h / 1080), int(CAM[2] * w / 1920), int(CAM[3] * h / 1080))
    out = compose(stream_frame(w, h, box), shot("S0", h=h), 0, 0.28, cam=CamLayout(box))
    assert out.shape == (1920, 1080, 3) and out.dtype == np.uint8


def test_camsplit_top_zone_is_the_webcam():
    out = compose(stream_frame(), shot("S0"), 0, 0.28, cam=CamLayout(CAM))
    top = out[:608].reshape(-1, 3).astype(int)
    assert np.abs(top - (30, 60, 200)).max() <= 2          # rien d'autre que la webcam en haut
    assert np.abs(out[608:].astype(int) - (30, 60, 200)).sum(axis=2).min() > 0  # le jeu en bas


def test_camsplit_has_no_black_band():
    out = compose(stream_frame(), shot("S0"), 0, 0.28, cam=CamLayout(CAM))
    assert out.reshape(1920, -1).mean(axis=1).min() > 40    # aucune ligne noire (fond de 60 à 255)


def test_cam_rect_keeps_output_aspect_inside_the_box():
    x, y, cw, ch = cam_rect(CAM, 1920, 1080, 1080, 608)
    assert CAM[0] <= x and x + cw <= CAM[0] + CAM[2] and CAM[1] <= y and y + ch <= CAM[1] + CAM[3]
    assert abs(cw / ch - 1080 / 608) < 0.02 and cw >= 0.95 * CAM[2]


def test_game_rect_follows_action_and_clamps():
    assert game_rect(1920, 1080, 0.5, 1080, 1312) == (515, 0, 889, 1080)   # 889×1080 centré, comme l'essai
    assert game_rect(1920, 1080, 0.0, 1080, 1312)[0] == 0
    assert game_rect(1920, 1080, 1.0, 1080, 1312)[0] == 1920 - 889


def test_camsplit_game_zone_centered_on_gx():
    frame = np.full((1080, 1920, 3), 100, np.uint8)
    frame[:, 1340:1348] = 255                                   # repère vertical à x ≈ 0,7
    sh = ShotPlan(a=0, b=1, layout=["S0"], x=[0.5], zoom=[1080], gx=[0.7])
    out = compose(frame, sh, 0, 0.28, cam=CamLayout(CAM))
    col = int(np.argmax(out[1200].astype(int).sum(axis=1)))
    assert abs(col - 540) < 20


def test_camsplit_sharpen_zero_is_plain_resize():
    import cv2
    frame = stream_frame()
    out = compose(frame, shot("S0"), 0, 0.28, cam=CamLayout(CAM, sharpen=0))
    x, y, cw, ch = cam_rect(CAM, 1920, 1080, 1080, 608)
    ref = cv2.resize(frame[y:y + ch, x:x + cw], (1080, 608), interpolation=cv2.INTER_LANCZOS4)
    assert np.array_equal(out[:608], ref)


from clipfactory.pipeline.render.frame import GameLayout, compose_game, game_rects  # noqa: E402


def test_game_rects_crop_70_percent_and_fill_the_width():
    src, dst = game_rects(1920, 1080, 0.70, 0.5, 1080, 1920, -80)
    assert src == (288, 0, 1344, 1080)
    assert dst == (0, (1920 - 868) // 2 - 80, 1080, 868)
    assert game_rects(1920, 1080, 0.70, 0.0, 1080, 1920, -80)[0][0] == 0            # bornée à gauche
    assert game_rects(1920, 1080, 0.70, 1.0, 1080, 1920, -80)[0][0] == 1920 - 1344  # bornée à droite


def test_compose_game_is_a_sharp_band_on_a_blurred_background():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[:, 960:] = 255                                     # moitié droite blanche
    out = compose_game(frame, GameLayout(0.70, -80), 0.5)
    assert out.shape == (1920, 1080, 3)
    top = (1920 - 868) // 2 - 80
    band = out[top + 10:top + 858]
    assert band[:, :530].max() == 0 and band[:, 560:].min() == 255   # bande nette : bord franc au milieu
    assert 0 < out[100, 540].mean() < 255                    # fond flou : transition adoucie


def test_compose_uses_game_layout():
    frame = np.full((1080, 1920, 3), 120, np.uint8)
    shot = ShotPlan(a=0, b=1, layout=["GAME"], x=[0.5], zoom=[1080])
    assert compose(frame, shot, 0, 0.28, game=GameLayout(0.7, -80)).shape == (1920, 1080, 3)


def test_manual_vertical_centre_moves_the_crop_down():
    assert single_rect(1920, 1080, 0.5, 540, cy=None)[1] == 0
    assert single_rect(1920, 1080, 0.5, 540, cy=0.5)[1] == 270
    assert single_rect(1920, 1080, 0.5, 540, cy=1.0)[1] == 540
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[540:] = 255                                   # moitié basse blanche
    sh = ShotPlan(a=0, b=1, layout=["S0"], x=[0.5], zoom=[540], y=[1.0])
    assert compose(frame, sh, 0, face_frac=0.28).mean() > 250


def test_split_screen_framed_by_hand_without_people():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[:, 960:] = 255                                # moitié droite blanche
    sh = ShotPlan(a=0, b=1, layout=["STACK"], x=[0.5], zoom=[1080], panels=[[[0.25, 0.5, 0.4], [0.75, 0.5, 0.4]]])
    out = compose(frame, sh, 0, face_frac=0.28)
    assert out.shape == (1920, 1080, 3) and out[:960].mean() < 5 and out[960:].mean() > 250
    x, y, pw, ph = panel_rects(1920, 1080, [[0.75, 0.5, 0.4], [0.0, 0.0, 1.0]])[1]
    assert (x, y) == (0, 0) and ph <= 1080 and abs(pw / ph - 1080 / 960) < 0.01
