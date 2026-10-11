import pytest

from clipfactory.api.editor import EDITOR_FONTS
from clipfactory.config import TemplateConfig
from clipfactory.montage.model import Band
from clipfactory.pipeline.render.subtitles import build_ass

pytestmark = pytest.mark.video


def test_bands_become_styles_and_events():
    bands = [Band(text="LA QUESTION", start=12.0, end=14.0, y=1500, font="Montserrat ExtraBold", size=64,
                  color="#FFFFFF", background="#112233", padding=18, full_width=True),
             Band(text="petit", start=13.0, end=15.0, y=300, full_width=False, background="#000000")]
    ass = build_ass([], 10.0, 6.0, None, TemplateConfig(), [], bands=bands)
    assert "Style: Band0,Montserrat ExtraBold,64," in ass and "Style: Band1," in ass
    ev = [l for l in ass.splitlines() if ",Band0," in l]
    assert ev and ev[-1].startswith("Dialogue: 4,0:00:02.00,0:00:04.00,Band0") and ev[-1].endswith("LA QUESTION")
    # pleine largeur : un rectangle dessiné sur toute la largeur, couleur de fond en BGR ASS
    rect = [l for l in ass.splitlines() if "\\p1" in l]
    assert rect and "&H332211&" in rect[0] and "1080" in rect[0]


def test_band_text_cannot_inject_ass():
    b = Band(text="{\\p1}x", start=10.0, end=11.0, y=100)
    ass = build_ass([], 10.0, 2.0, None, TemplateConfig(), [], bands=[b])
    assert "{\\p1}x" not in ass


def test_non_full_width_band_box_is_filled_with_background_color(tmp_path):
    """Vrai rendu libass : la boîte d'une bande non pleine largeur prend la couleur de fond, pas du noir."""
    import subprocess

    from clipfactory.pipeline.render.encode import _filter_path
    b = Band(text="petit", start=0.0, end=1.0, y=300, size=64, color="#FFFFFF", background="#FF0000",
             padding=18, full_width=False)
    ass_path = tmp_path / "band.ass"
    ass_path.write_text(build_ass([], 0.0, 1.0, None, TemplateConfig(), [], bands=[b]), encoding="utf-8")
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=1080x1920:d=1", "-vf",
         f"ass={_filter_path(ass_path)}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True).stdout
    row = 300 + 18 + 32  # milieu vertical du texte, dans la boîte
    line = raw[row * 1080 * 3:(row + 1) * 1080 * 3]
    pixels = [tuple(line[i:i + 3]) for i in range(0, len(line), 3)]
    assert any(r > 200 and g < 60 and bl < 60 for r, g, bl in pixels), "aucun pixel rouge : boîte non colorée"


@pytest.mark.parametrize("font,bold", [(ass, bold) for _, ass, bold in EDITOR_FONTS])
def test_multiline_full_width_band_text_stays_inside_its_background(tmp_path, font, bold):
    """Vrai rendu libass : le fond d'une bande pleine largeur de 2 lignes contient tout le texte (interligne réel)."""
    import subprocess

    import numpy as np

    from clipfactory.pipeline.render.encode import _filter_path
    b = Band(text="Gigantesque jongleur py " * 4, start=0.0, end=1.0, y=600, size=90, font=font, bold=bold, color="#FFFFFF",
             background="#0000FF", padding=10, full_width=True)
    ass = build_ass([], 0.0, 1.0, None, TemplateConfig(), [], bands=[b])
    assert [l for l in ass.splitlines() if l.startswith("Dialogue: 4")][0].count("\\N") >= 1   # au moins 2 lignes
    ass_path = tmp_path / "band.ass"
    ass_path.write_text(ass, encoding="utf-8")
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0x00FF00:s=1080x1920:d=1", "-vf",
         f"ass={_filter_path(ass_path)}", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True).stdout
    img = np.frombuffer(raw, np.uint8).reshape(1920, 1080, 3).astype(int)
    blue = np.where(((img[..., 2] > 200) & (img[..., 1] < 60)).any(axis=1))[0]
    white = np.where(((img > 200).all(axis=2)).any(axis=1))[0]
    top, bottom = blue.min(), blue.max()
    assert white.min() >= top and white.max() <= bottom, (top, bottom, white.min(), white.max())
    assert bottom - white.max() >= b.padding / 2    # la marge du bas reste visible


def test_band_x_and_boxes():
    bands = [Band(text="petit", start=10.0, end=11.0, y=300, x=250, full_width=False, padding=18, size=64),
             Band(text="large", start=10.5, end=12.0, y=1500, x=250, full_width=True, padding=18, size=64)]
    boxes: dict = {}
    ass = build_ass([], 10.0, 3.0, None, TemplateConfig(), [], bands=bands, boxes=boxes)
    assert "Band0,band0,0,0,0,,{\\an8\\pos(250,300)}petit" in ass
    assert "Band1,band1,0,0,0,,{\\an8\\pos(540,1518)}large" in ass        # pleine largeur : toujours centrée
    small, wide = boxes["bands"]
    assert (small["start"], small["end"]) == (0.0, 1.0) and small["box"][1] == 300 - 18
    assert (small["box"][0] + small["box"][2]) / 2 == pytest.approx(250, abs=1)
    assert wide["box"] == [0, 1500, 1080, 1500 + 64 + 36]


def test_band_keeps_typed_line_breaks():
    boxes: dict = {}
    ass = build_ass([], 0.0, 1.0, None, TemplateConfig(), [], boxes=boxes,
                    bands=[Band(text="UN\nDEUX MOTS", start=0.0, end=1.0, y=300, full_width=False, size=64, padding=18)])
    assert "}UN\\NDEUX MOTS" in ass
    box = boxes["bands"][0]["box"]
    assert box[3] - box[1] == 2 * 64 + 36                       # deux lignes


def test_bands_shown_together_do_not_overlap():
    a = Band(text="PREMIER", start=0.0, end=2.0, y=900, full_width=False, size=64, padding=18)
    b = Band(text="DEUXIÈME", start=1.0, end=3.0, y=920, full_width=False, size=64, padding=18)
    later = Band(text="APRÈS", start=2.5, end=3.0, y=900, full_width=False, size=64, padding=18)   # pas en même temps
    boxes: dict = {}
    build_ass([], 0.0, 3.0, None, TemplateConfig(), [], bands=[a, b, later], boxes=boxes)
    first, second, third = (x["box"] for x in boxes["bands"])
    assert second[1] == first[3]                         # descendue juste sous la première
    assert boxes["bands"][1]["req_y"] == 920 and boxes["bands"][1]["y"] == second[1] + 18
    assert third[1] == 900 - 18                          # seule à son moment : à sa place


def test_band_names_keep_their_montage_index():
    b = Band(text="TROISIÈME", start=0.0, end=1.0, y=300, full_width=False)
    boxes: dict = {}
    ass = build_ass([], 0.0, 1.0, None, TemplateConfig(), [], bands=[b], boxes=boxes, band_ids=[2])
    assert "Band2,band2," in ass and boxes["bands"][0]["i"] == 2
