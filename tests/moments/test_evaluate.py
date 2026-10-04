from clipfactory.moments.detect import Detection
from clipfactory.moments.evaluate import diff, score_vod, summary
from clipfactory.moments.propose import Proposal
from clipfactory.moments.twitch_api import ClipGroup


def test_recall_weighted_by_views_and_volume():
    ref = [ClipGroup(100, 3, 900, ["a"]), ClipGroup(2000, 1, 100, ["b"])]
    det = Detection(7200, [Proposal(110, 150, 8, "t", "r", prechecked=True), Proposal(5000, 5050, 5, "t", "r")])
    s = score_vod("1", "vladede", det, ref)
    assert (s.recall_views, s.recall_count, s.recall_prechecked) == (0.9, 0.5, 0.9)
    assert (s.per_hour, s.prechecked_per_hour) == (1.0, 0.5)


def test_vod_without_any_clip_counts_for_volume_only():
    s = score_vod("2", "poach", Detection(3600, [Proposal(10, 40, 5, "t", "r")]), [])
    total = summary([s])
    assert total["recall_views"] is None and total["per_hour"] == 1.0


def test_diff_reports_change():
    assert diff({"recall_views": 0.8, "per_hour": 10.0}, {"recall_views": 0.7, "per_hour": 12.0}) == \
        ["rappel (vues) : 70% → 80%", "moments/heure : 12.0 → 10.0"]
