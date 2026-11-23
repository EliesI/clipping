import pytest
import yaml

from clipfactory.config import (
    ConfigError, FramingParams, load_framing, load_platforms, load_profiles, load_templates, profile_config, sync_to_db,
)
from clipfactory.db.models import Profile, Template


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.fixture
def cfg(tmp_path):
    write(tmp_path / "platforms.yaml", {
        "tiktok": {"has_title": False, "max_title": None, "max_description": 4000, "max_hashtags": 5,
                   "hashtags_in_description": True},
        "youtube": {"has_title": True, "max_title": 100, "max_description": 5000, "max_hashtags": 3,
                    "hashtags_in_description": True},
        "instagram": {"has_title": False, "max_title": None, "max_description": 2200, "max_hashtags": 5,
                      "hashtags_in_description": True},
    })
    write(tmp_path / "templates" / "classic.yaml", {"font": "Montserrat Black", "size": 80})
    write(tmp_path / "profiles" / "default.yaml", {
        "template": "classic", "platforms": ["tiktok", "youtube"],
        "rules": {"min_score": 7, "required_hashtags": ["#ad"]}})
    return tmp_path


def test_load_all(cfg):
    templates = load_templates(cfg)
    profiles = load_profiles(cfg, templates)
    assert load_platforms(cfg)["youtube"].max_title == 100
    assert templates["classic"].size == 80 and templates["classic"].words_per_group == 3
    assert profiles["default"].rules.min_score == 7
    assert profiles["default"].rules.max_duration_s == 90  # valeur par défaut


def test_unknown_template_is_an_error(cfg):
    write(cfg / "profiles" / "bad.yaml", {"template": "nope", "platforms": ["tiktok"]})
    with pytest.raises(ConfigError, match="nope"):
        load_profiles(cfg, load_templates(cfg))


def test_unknown_platform_is_an_error(cfg):
    write(cfg / "profiles" / "bad.yaml", {"template": "classic", "platforms": ["myspace"]})
    with pytest.raises(ConfigError):
        load_profiles(cfg, load_templates(cfg))


def test_framing_defaults_and_override(cfg):
    assert load_framing(cfg) == FramingParams()
    write(cfg / "framing.yaml", {"dominance": 3.0})
    assert load_framing(cfg).dominance == 3.0


def test_sync_is_idempotent(session, cfg):
    sync_to_db(session, cfg)
    sync_to_db(session, cfg)
    session.commit()
    assert session.query(Template).count() == 1
    prof = session.query(Profile).one()
    assert prof.platforms == ["tiktok", "youtube"]
    assert profile_config(session, prof.id).rules.required_hashtags == ["#ad"]


def test_template_grade_resolved_from_preset(cfg):
    write(cfg / "grades" / "Moody.yaml", {"saturation": 0.5, "shadows": [0, 0, 0.1], "curve": [[0, 0.05], [1, 0.9]]})
    write(cfg / "templates" / "dark.yaml", {"grade": "Moody"})
    templates = load_templates(cfg)
    assert templates["classic"].grade is None
    assert templates["dark"].grade.saturation == 0.5 and templates["dark"].grade.shadows == (0, 0, 0.1)


def test_unknown_grade_is_an_error(cfg):
    write(cfg / "templates" / "dark.yaml", {"grade": "nope"})
    with pytest.raises(ConfigError, match="nope"):
        load_templates(cfg)


def test_new_template_settings_default_to_previous_behaviour():
    from clipfactory.config import TemplateConfig, TitleBar
    tpl = TemplateConfig()
    assert tpl.subtitles is True and tpl.layout == "auto"
    assert (tpl.camsplit.cam_h, tpl.camsplit.sharpen) == (608, 0.8)
    tb = TitleBar()
    assert (tb.box_color, tb.text_color, tb.box_opacity) == ("#FFFFFF", "#000000", 1.0)


def test_title_colors_must_be_hex(cfg):
    write(cfg / "templates" / "bad.yaml", {"title_bar": {"box_color": "noir"}})
    with pytest.raises(Exception):
        load_templates(cfg)


def test_repository_templates_and_twitch_profile():
    from pathlib import Path
    config_dir = Path(__file__).resolve().parents[1] / "config"
    templates = load_templates(config_dir)
    for name in ("classic", "minimal"):   # inchangés : réglages par défaut
        t = templates[name]
        assert t.subtitles and t.layout == "auto" and t.title_bar.box_color == "#FFFFFF"
        assert t.title_bar.text_color == "#000000" and t.title_bar.box_opacity == 1.0
    g = templates["gaming"]
    assert g.layout == "camsplit" and g.subtitles is True and g.camsplit.cam_h == 608
    assert (g.game_band.frac, g.game_band.offset_y) == (1.0, 0)   # sans webcam : image entière, centrée
    assert (g.title_bar.box_color, g.title_bar.text_color, g.title_bar.size) == ("#000000", "#FFFFFF", 76)
    twitch = load_profiles(config_dir, templates)["twitch"]
    assert twitch.template == "gaming" and twitch.platforms == ["tiktok", "youtube", "instagram"]
    assert (twitch.rules.min_duration_s, twitch.rules.min_score, twitch.rules.max_duration_s) == (10, 3, 90)


def test_shipped_profiles_have_no_clip_cap():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "config"
    profiles = load_profiles(root, load_templates(root))
    assert profiles and all("max_clips" not in p.rules.model_dump() for p in profiles.values())


def test_sync_removes_unused_templates_dropped_from_config(session, tmp_path):
    """Un modèle retiré de config/templates disparaît de la base (et de l'éditeur) s'il ne sert à rien ; un modèle
    encore utilisé par un rendu ou un profil est gardé."""
    from clipfactory.config import sync_to_db
    from clipfactory.db.models import Template
    (tmp_path / "templates").mkdir()
    (tmp_path / "profiles").mkdir()
    (tmp_path / "templates" / "classic.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "profiles" / "default.yaml").write_text("template: classic\nplatforms: [tiktok]\n", encoding="utf-8")
    session.add(Template(name="AncienModele", config={}))
    session.flush()
    sync_to_db(session, tmp_path)
    assert {t.name for t in session.query(Template)} == {"classic"}
