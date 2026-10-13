import pytest
from pydantic import ValidationError

from clipfactory.montage.model import Montage, check_montage, deep_merge

TEMPLATES = {"classic": {}, "minimal": {"uppercase": False}}


def base(**over):
    data = {"trim": {"start": 100.0, "end": 140.0}, "style": {"template": "classic"}}
    data.update(over)
    return Montage.model_validate(data)


def check(m, **kw):
    args = dict(clip_start=100.0, clip_end=140.0, source_duration=600.0, stack_spans=[(100.0, 110.0)],
                templates=TEMPLATES, assets={"musique.mp3", "plan.mp4"})
    args.update(kw)
    return check_montage(m, **args)


def test_minimal_montage_is_valid():
    assert check(base()) == []


def test_json_word_keys_become_ints():
    m = Montage.model_validate({"trim": {"start": 100, "end": 140}, "style": {"template": "classic"},
                                "words": {"12": {"text": "bonjour"}}})
    assert list(m.words) == [12]


@pytest.mark.parametrize("trim,needle", [
    ({"start": 60.0, "end": 140.0}, "30 s"),        # 40 s avant le début d'origine
    ({"start": 100.0, "end": 103.0}, "5 et 180"),    # trop court
    ({"start": -5.0, "end": 20.0}, "source"),        # avant le début de la vidéo
    ({"start": 590.0, "end": 610.0}, "source"),      # après la fin de la vidéo
])
def test_trim_rules(trim, needle):
    errors = check(base(trim=trim), clip_start=0.0 if trim["start"] < 0 else 100.0,
                   clip_end=20.0 if trim["start"] < 0 else (600.0 if trim["start"] > 500 else 140.0))
    assert any(needle in e for e in errors), errors


def test_items_must_have_positive_duration():
    with pytest.raises(ValidationError):
        base(bands=[{"text": "x", "start": 110, "end": 110, "y": 100}])


def test_overlapping_framing_segments_and_items_outside_trim():
    m = base(framing=[{"start": 100, "end": 120, "layout": "FIT"}, {"start": 115, "end": 130, "x": 0.4}],
             bands=[{"text": "titre", "start": 135, "end": 150, "y": 200}])
    errors = check(m)
    assert any("chevauchent" in e for e in errors) and any("bande 1" in e for e in errors)


def test_stack_only_where_two_people_were_detected():
    ok = base(framing=[{"start": 101, "end": 109, "layout": "STACK"}])
    bad = base(framing=[{"start": 112, "end": 118, "layout": "STACK"}])
    assert check(ok) == [] and any("écran partagé" in e for e in check(bad))


def test_split_screen_framed_by_hand_is_allowed_anywhere():
    seg = {"start": 112, "end": 118, "layout": "STACK", "panels": [[0.25, 0.5, 0.5], [0.75, 0.5, 0.5]]}
    assert check(base(framing=[seg])) == []


@pytest.mark.parametrize("panels", [[[0.2, 0.5, 0.5]], [[0.2, 0.5], [0.7, 0.5, 0.5]], [[0.2, 0.5, 0.0], [0.7, 0.5, 0.5]],
                                    [[1.2, 0.5, 0.5], [0.7, 0.5, 0.5]]])
def test_split_screen_frames_must_be_two_normalised_boxes(panels):
    with pytest.raises(ValidationError):
        base(framing=[{"start": 101, "end": 102, "layout": "STACK", "panels": panels}])
    with pytest.raises(ValidationError):
        base(framing=[{"start": 101, "end": 102, "y": 1.5}])


def test_unknown_template_override_and_asset():
    m = base(style={"template": "nope"})
    assert any("nope" in e for e in check(m))
    m = base(style={"template": "classic", "overrides": {"taille": 3}})
    assert any("taille" in e for e in check(m))
    m = base(style={"template": "classic", "overrides": {"size": "énorme"}})
    assert any("size" in e for e in check(m))
    m = base(music=[{"asset": "absent.mp3", "start": 100, "end": 130}])
    assert any("absent.mp3" in e for e in check(m))


def test_deep_merge_keeps_untouched_nested_fields():
    assert deep_merge({"a": 1, "t": {"x": 1, "y": 2}}, {"t": {"y": 3}}) == {"a": 1, "t": {"x": 1, "y": 3}}


@pytest.mark.parametrize("font", ["Arial,Bold", "Arial\nBold", "Arial\r"])
def test_font_names_cannot_break_the_ass_style_line(font):
    # une virgule ou un saut de ligne dans un nom de police casserait la ligne « Style: » de l'ASS
    with pytest.raises(ValidationError):
        base(bands=[{"text": "x", "start": 1, "end": 2, "y": 100, "font": font}])
    assert check(base(style={"template": "classic", "overrides": {"font": font}})) \
        == ["réglages de style invalides : font"]
    assert check(base(style={"template": "classic", "overrides": {"title_bar": {"font": font}}})) \
        == ["réglages de style invalides : title_bar"]
    assert check(base(style={"template": "classic", "overrides": {"hook": {"glitch_fonts": [font]}}})) \
        == ["réglages de style invalides : hook"]


def test_montage_webcam_zone():
    assert base(cam_box=[16, 266, 304, 168]).cam_box == [16, 266, 304, 168]
    assert base(cam_box=[]).cam_box == [] and base().cam_box is None
    for bad in ([16, 266, 304], [16, 266, 30, 168], [-1, 266, 304, 168]):
        with pytest.raises(ValidationError):
            base(cam_box=bad)
    m = base(cam_box=[1800, 266, 304, 168])
    assert any("webcam" in e for e in check(m, source_size=(1920, 1080)))
    assert not check(m)                                       # taille inconnue : pas de contrôle


def test_clip_split_points_are_kept():
    m = base(splits=[110.5, 120.0])
    assert m.splits == [110.5, 120.0] and Montage.model_validate(m.model_dump()).splits == [110.5, 120.0]
    assert check(m) == []


def test_overlay_rounded_to_hundredths_on_frame_bounds_is_accepted():
    """Bornes d'images (44,0333… s) et incrustation au centième : accepté ; au-delà d'un centième, refusé."""
    trim = {"start": 44.03333333333333, "end": 84.46666666666667}
    kw = dict(clip_start=trim["start"], clip_end=trim["end"])
    ov = {"src": [0, 0, 0.5, 0.5], "dst": [0, 0, 540, 304]}
    assert check(base(trim=trim, overlays=[{**ov, "start": 44.03, "end": 84.47}]), **kw) == []
    assert any("incrustation 1 : hors des bornes" in e
               for e in check(base(trim=trim, overlays=[{**ov, "start": 44.0, "end": 84.46}]), **kw))
