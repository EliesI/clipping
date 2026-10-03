from pathlib import Path

import cv2
import numpy as np
import pytest

from clipfactory.pipeline.analyze.webcam import face_box_16_9, find_cam_box, overlay_rect, stable_face

pytestmark = pytest.mark.video

W, H = 1280, 720
CAM = (10, 177, 203, 112)        # webcam (x, y, w, h) dans l'image échantillonnée


def stream_frames(n=24, cam=CAM, seed=0):
    """Jeu animé (bruit qui change à chaque image) + webcam fixe : fond de pièce immobile, une arête intérieure
    (écran derrière le streamer), une tête qui bouge un peu ; barre d'interface fixe juste sous la webcam."""
    rng = np.random.default_rng(seed)
    x, y, w, h = cam
    room = np.tile(np.linspace(140, 200, w, dtype=np.float32), (h, 1))
    room[:, int(w * 0.7):] -= 50                                      # arête persistante dans la webcam
    frames, faces = [], []
    for i in range(n):
        game = cv2.GaussianBlur(rng.integers(0, 255, (H, W), dtype=np.uint8), (0, 0), 3)
        game = cv2.normalize(game, None, 0, 255, cv2.NORM_MINMAX)
        img = cv2.cvtColor(game, cv2.COLOR_GRAY2BGR)
        img[y + h + 12:y + h + 26, x - 4:x + w + 6] = (60, 200, 60)    # barre de vie (interface fixe)
        cam_img = cv2.cvtColor(room.astype(np.uint8), cv2.COLOR_GRAY2BGR)
        fx, fy = int(w * 0.35 + 3 * np.sin(i)), int(h * 0.3 + 2 * np.cos(i))
        cv2.circle(cam_img, (fx, fy), 12, (80, 120, 200), -1)
        img[y:y + h, x:x + w] = cam_img
        frames.append(img)
        faces.append([(x + fx - 9, y + fy - 12, 19, 24)])
    return frames, faces


def test_stable_small_face_is_the_webcam():
    faces = [[(100 + i % 3, 200, 30, 36)] for i in range(20)]
    assert stable_face(faces, 1280) == (101, 200, 30, 36)


def test_moving_big_or_rare_faces_are_not_a_webcam():
    moving = [[(100 + 40 * i, 200, 30, 36)] for i in range(20)]
    big = [[(400, 200, 300, 360)] for _ in range(20)]
    rare = [[(100, 200, 30, 36)] if i < 5 else [] for i in range(20)]
    assert stable_face(moving, 1280) is None and stable_face(big, 1280) is None
    assert stable_face(rare, 1280) is None and stable_face([], 1280) is None


def test_stable_face_ignores_other_faces():
    faces = [[(100, 200, 30, 36), (300 + 50 * i, 500, 40, 48)] for i in range(10)]
    assert stable_face(faces, 1280) == (100, 200, 30, 36)


def test_overlay_rect_finds_the_inlay_edges():
    frames, faces = stream_frames()
    grays = np.stack([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames])
    box = overlay_rect(grays, stable_face(faces, W))
    assert box is not None and np.abs(np.array(box) - CAM).max() <= 3


def test_find_cam_box_in_source_pixels():
    frames, faces = stream_frames()
    lookup = {id(f): fc for f, fc in zip(frames, faces)}
    box = find_cam_box(frames, lambda f: lookup[id(f)], 1920, 1080)
    assert np.abs(np.array(box) - np.array(CAM) * 1.5).max() <= 5


def test_face_in_a_moving_area_without_inlay_is_not_a_webcam():
    frames, _ = stream_frames()
    face = (600, 300, 30, 36)                           # au milieu du jeu qui bouge : portrait d'interface, etc.
    assert find_cam_box(frames, lambda f: [face], W, H) is None


def test_still_soft_edged_area_falls_back_to_16_9_box_around_face():
    frames, _ = stream_frames()
    face = (600, 300, 30, 36)
    x, y, w, h = face_box_16_9(face, W, H)
    still = cv2.GaussianBlur(np.full((H, W, 3), 150, np.uint8), (0, 0), 1)
    mask = np.zeros((H, W), np.float32)
    mask[y - 20:y + h + 20, x - 20:x + w + 20] = 1
    mask = cv2.GaussianBlur(mask, (0, 0), 25)[..., None]   # bord flou : pas de rectangle net
    soft = [(f * (1 - mask) + still * mask).astype(np.uint8) for f in frames]
    box = find_cam_box(soft, lambda f: [face], W, H)
    assert box == list(face_box_16_9(face, W, H))
    assert abs(box[2] / box[3] - 16 / 9) < 0.02 and box[0] <= 600 and box[0] + box[2] >= 630


def test_still_scene_with_small_face_is_not_a_webcam():
    # podcast en plan fixe, scène filmée de loin : un petit visage immobile, mais rien ne bouge autour
    frames, _ = stream_frames(1)
    still = [frames[0].copy() for _ in range(20)]
    assert find_cam_box(still, lambda f: [(600, 300, 30, 36)], W, H) is None
    x, y, w, h = CAM
    assert find_cam_box(still, lambda f: [(x + 60, y + 20, 19, 24)], W, H) is None   # même avec un cadre net


def test_big_or_moving_face_is_not_a_webcam():
    frames, faces = stream_frames()
    assert find_cam_box(frames, lambda f: [(300, 100, 400, 480)], W, H) is None      # visage plein écran
    moves = iter([(100 + 25 * i, 300 + 7 * i, 30, 36) for i in range(len(frames))])
    assert find_cam_box(frames, lambda f: [next(moves)], W, H) is None              # petit visage qui se déplace


def test_stability_threshold_rejects_a_face_that_drifts():
    drift = [[(100 + 8 * (i % 5), 200, 30, 36)] for i in range(20)]   # ±16 px pour un visage de 30 px
    assert stable_face(drift, 1280) is None


def test_fallback_box_is_clamped_to_the_image():
    x, y, w, h = face_box_16_9((0, 0, 60, 60), 640, 360)
    assert (x, y) == (0, 0) and w <= 640 and h <= 360


def test_no_webcam_without_stable_face():
    frames, _ = stream_frames(10)
    assert find_cam_box(frames, lambda f: [], 1920, 1080) is None


VIDEO4 = Path("/app/data/videos/4/source.mp4")


@pytest.mark.gpu
@pytest.mark.skipif(not VIDEO4.exists(), reason="vidéo 4 locale absente")
def test_finds_the_webcam_of_video_4():
    from clipfactory.pipeline.analyze.webcam import detect_cam_box
    box = detect_cam_box(VIDEO4, 2.25, 27.23, 1920, 1080, Path("/app/data/models"))
    assert box is not None
    for got, (lo, hi) in zip(box, [(16, 19), (264, 268), (298, 304), (167, 171)]):
        assert lo - 12 <= got <= hi + 12
