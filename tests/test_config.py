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
        "rules": {"min_score": 7, "max_clips": 5, "required_hashtags": ["#ad"]}})
    return tmp_path


def test_load_all(cfg):
    templates = load_templates(cfg)
    profiles = load_profiles(cfg, templates)
    assert load_platforms(cfg)["youtube"].max_title == 100
    assert templates["classic"].size == 80 and templates["classic"].words_per_group == 3
    assert profiles["default"].rules.max_clips == 5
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
