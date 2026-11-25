import pytest

from clipfactory import scoring
from clipfactory.scoring import Criteria, calibrate, guess_kind, potential, signal_only


@pytest.fixture(autouse=True)
def raw_scale(monkeypatch):
    """Grille testée sur l'échelle brute ; l'étalement a son propre test."""
    base = scoring.config()
    kinds = {k: v.model_copy(update={"calibration": None}) for k, v in base.kinds.items()}
    cfg = base.model_copy(update={"calibration": {"a": 1.0, "b": 0.0}, "kinds": kinds})
    monkeypatch.setattr(scoring, "config", lambda config_dir=None: cfg)


def test_calibration_spreads_the_raw_scale(monkeypatch):
    monkeypatch.undo()
    assert (calibrate(80), calibrate(68), calibrate(52), calibrate(90)) == (95.0, 77.0, 53.0, 100.0)

FLAT = Criteria(hook=5, standalone=5, payoff=5, emotion=5, value=5, rhythm=5)


def test_criteria_are_clamped_and_tolerant():
    c = Criteria(hook=14, standalone=-2, payoff="7", emotion="?")
    assert (c.hook, c.standalone, c.payoff, c.emotion) == (10, 0, 7, 0)


def test_flat_grid_gives_half_for_every_kind():
    for kind in ("gaming", "discussion", "podcast", "vlog"):
        assert potential(kind, FLAT, duration_s=30)[0] == 50.0


def test_each_kind_values_its_own_criteria():
    take = Criteria(hook=8, standalone=8, payoff=7, emotion=3, value=10, rhythm=7)     # avis tranché, sans rires
    laugh = Criteria(hook=7, standalone=4, payoff=7, emotion=10, value=1, rhythm=7)    # fou rire
    assert potential("podcast", take, duration_s=40)[0] > potential("podcast", laugh, duration_s=40)[0]
    assert potential("gaming", laugh, duration_s=30)[0] > potential("gaming", take, duration_s=30)[0]


def test_without_chat_the_signal_weight_is_shared_not_lost():
    strong = Criteria(hook=8, standalone=8, payoff=8, emotion=8, value=8, rhythm=8)
    no_chat = potential("gaming", strong, duration_s=30, signals=0.0, chat=False)[0]
    silent_chat = potential("gaming", strong, duration_s=30, signals=0.0, chat=True)[0]
    hot_chat = potential("gaming", strong, duration_s=30, signals=1.0, chat=True)[0]
    assert no_chat == 80.0 and silent_chat == 68.0 and hot_chat == 83.0


@pytest.mark.parametrize(("duration", "penalty"), [(40, 0), (80, 5), (95, 10), (120, 15), (15, 5)])
def test_duration_out_of_the_kind_range_costs_points(duration, penalty):
    assert potential("podcast", FLAT, duration_s=duration)[0] == 50 - penalty      # podcast : 25 à 75 s


def test_requested_or_viewer_clipped_moments_have_a_floor():
    assert potential("gaming", FLAT, duration_s=30, floor=True)[0] == 75.0
    assert signal_only(0.5) == 30.0 and signal_only(0.5, floor=True) == 75.0
    assert potential("gaming", FLAT, duration_s=30, floor=85.0)[0] == 85.0 and signal_only(0.5, floor=85.0) == 85.0


def test_badges_are_the_strongest_weighted_criteria():
    c = Criteria(hook=9, standalone=6, payoff=8, emotion=2, value=10, rhythm=7)
    assert potential("podcast", c, duration_s=40)[1] == ["value", "hook", "payoff"]
    assert potential("gaming", c, duration_s=30)[1] == ["payoff", "hook", "rhythm"]   # « valeur » ne compte pas


@pytest.mark.parametrize(("args", "kind"), [
    ({"twitch": True, "title": "RANKED jusqu'au top 500"}, "gaming"),
    ({"twitch": True, "title": "Just Chatting avec vous"}, "discussion"),
    ({"twitch": False, "title": "Jiraya Balance Tout | LOCKIN #17", "category": "24", "duration_s": 8124}, "podcast"),
    ({"twitch": False, "title": "Ma run Elden Ring", "category": "20", "duration_s": 3600}, "gaming"),
    ({"twitch": False, "title": "Une journée à Tokyo", "category": "Travel & Events", "duration_s": 900}, "vlog"),
    ({"twitch": False, "title": "Mon avis", "duration_s": 600}, "vlog"),
    ({"twitch": False, "title": "Mon avis"}, "discussion"),
])
def test_kind_is_guessed_from_source_category_title_and_length(args, kind):
    assert guess_kind(**args) == kind


def test_gaming_has_its_own_scale(monkeypatch):
    monkeypatch.undo()
    from clipfactory.scoring import config
    gaming = config().kinds["gaming"]
    assert calibrate(83, kind=gaming) == pytest.approx(95.9) and calibrate(83) == 99.5   # podcast : 1,5 × − 25


def test_gaming_weighs_reaction_over_loud_signals():
    w = scoring.config().kinds["gaming"].weights
    assert sum(w.values()) == 100 and w["signals"] == 15 and w["emotion"] == 32 and w["payoff"] == 23


def test_gaming_duration_target_and_hard_max():
    assert scoring.config().kinds["gaming"].duration == (18, 35)
    assert scoring.max_duration("gaming") == 40
    assert scoring.max_duration("podcast") is None and scoring.max_duration(None) is None
