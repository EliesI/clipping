import pytest

from clipfactory import pricing


def test_one_clip_per_clip_created():
    assert pricing.CLIP_CREDITS == 1


@pytest.mark.parametrize("seconds, minutes", [
    (0, 1), (-5, 1), (30, 1), (60, 1), (60.001, 2), (3600, 60), (2 * 3600 + 1, 121), (7200.0000001, 120)])
def test_analysis_minutes_counts_started_minutes(seconds, minutes):
    assert pricing.analysis_minutes(seconds) == minutes
