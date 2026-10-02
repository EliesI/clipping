from clipfactory.config import TemplateConfig
from clipfactory.montage.model import Band
from clipfactory.pipeline.render.subtitles import build_ass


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
