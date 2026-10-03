# tests/pipeline/render/test_broll.py
import cv2
import numpy as np

import pytest
from clipfactory.media import iter_frames
from clipfactory.pipeline.render.broll import BrollLayer
from clipfactory.pipeline.render.encode import render_clip
from tests.helpers import make_test_video
from tests.pipeline.render.test_render import plan_for

pytestmark = pytest.mark.video


def red_image(path, w=400, h=300):
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = (0, 0, 255)
    cv2.imwrite(str(path), img)
    return path


def test_image_cover_fills_output_inside_interval(tmp_path):
    layer = BrollLayer(red_image(tmp_path / "r.png"), 1.0, 2.0, "cover", 0.0, "25/1")
    assert layer.frame_at(0.5) is None and layer.frame_at(2.0) is None
    f = layer.frame_at(1.5)
    assert f.shape == (1920, 1080, 3) and f[960, 540].tolist() == [0, 0, 255]


def test_image_contain_keeps_whole_image_on_blurred_background(tmp_path):
    f = BrollLayer(red_image(tmp_path / "r.png"), 0.0, 1.0, "contain", 0.0, "25/1").frame_at(0.1)
    assert f.shape == (1920, 1080, 3)
    assert f[960, 540].tolist() == [0, 0, 255]          # l'image entière au centre
    assert f[5, 5].tolist() != [0, 0, 255]              # fond flou et assombri autour


def test_video_broll_advances_with_offset(tmp_path):
    src = make_test_video(tmp_path / "b.mp4", seconds=3, size="320x240")
    layer = BrollLayer(src, 0.0, 2.0, "cover", 1.0, "25/1")
    frames = [layer.frame_at(i / 25) for i in range(50)]
    layer.close()
    assert all(f is not None and f.shape == (1920, 1080, 3) for f in frames)
    assert not np.array_equal(frames[0], frames[30])    # la vidéo avance


def test_render_clip_replaces_frames_with_broll(tmp_path):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    layer = BrollLayer(red_image(tmp_path / "r.png"), 1.0, 2.0, "cover", 0.0, "25/1")
    render_clip(src, plan_for(), ass, tmp_path / "out.mp4", "x264", 0.28, broll=[layer])
    frames = list(iter_frames(tmp_path / "out.mp4", None, None, 108, 192))
    assert frames[37][96, 54, 2] > 200 and frames[37][96, 54, 0] < 60      # rouge pendant le B-roll
    assert not (frames[5][96, 54, 2] > 200 and frames[5][96, 54, 0] < 60)  # pas avant


def test_unreadable_image_is_a_permanent_error(tmp_path):
    # un fichier illisible ne se réparera pas : pas de nouvelle tentative
    import pytest

    from clipfactory.errors import PermanentError

    bad = tmp_path / "casse.png"
    bad.write_bytes(b"pas une image")
    with pytest.raises(PermanentError, match="image illisible"):
        BrollLayer(bad, 0.0, 1.0, "cover", 0.0, "25/1")


def test_unreadable_video_is_a_permanent_error(tmp_path):
    import pytest

    from clipfactory.errors import PermanentError

    bad = tmp_path / "casse.mp4"
    bad.write_bytes(b"pas une video")
    with pytest.raises(PermanentError, match="vidéo illisible"):
        BrollLayer(bad, 0.0, 1.0, "cover", 0.0, "25/1")


def test_transparent_image_areas_are_black(tmp_path):
    # zones transparentes d'un PNG : fond noir (comme l'aperçu), quelle que soit la couleur stockée sous l'alpha
    img = np.zeros((300, 400, 4), np.uint8)
    img[:, :200] = (0, 0, 255, 255)           # moitié gauche : rouge opaque
    img[:, 200:] = (255, 255, 255, 0)         # moitié droite : blanc entièrement transparent
    path = tmp_path / "alpha.png"
    cv2.imwrite(str(path), img)
    out = BrollLayer(path, 0.0, 1.0, "cover", 0.0, "25/1").frame_at(0.5)
    assert out[960, 100].tolist() == [0, 0, 255] and out[960, 1000].tolist() == [0, 0, 0]


def test_jpeg_exif_orientation_is_applied(tmp_path):
    # photo de téléphone : pixels en paysage, balise d'orientation 6 → affichée en portrait, comme dans le navigateur
    from PIL import Image
    img = Image.new("RGB", (400, 200), (0, 0, 255))
    img.paste((255, 0, 0), (0, 0, 200, 200))  # moitié gauche rouge
    exif = Image.Exif()
    exif[0x0112] = 6
    path = tmp_path / "phone.jpg"
    img.save(path, exif=exif, quality=95)
    out = BrollLayer(path, 0.0, 1.0, "cover", 0.0, "25/1").frame_at(0.5)
    # rotation de 90° horaire : la moitié gauche (rouge) passe en haut
    top, bottom = out[400, 540].tolist(), out[1500, 540].tolist()
    assert top[2] > 200 and top[0] < 50 and bottom[0] > 200 and bottom[2] < 50
