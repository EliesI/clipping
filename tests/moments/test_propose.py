from clipfactory.moments.config import ProposeCfg
from clipfactory.moments.fuse import Candidate
from clipfactory.moments.peaks import CHAT, COMMUNITY, Peak
from clipfactory.moments.propose import annotate, combine
from clipfactory.pipeline.select import MomentOut


def m(start, end, score, title="T"):
    return MomentOut(start=start, end=end, score=score, hook="h", reason="r", title_idea=title, flags=[])


def test_annotation_marks_the_segment_containing_the_candidate():
    segs = [{"start": 0, "end": 10, "text": "a"}, {"start": 10, "end": 20, "text": "b"}]
    text = annotate(segs, [Candidate(8, 16, 0.7, [Peak(12, 0.7, CHAT, "chat ×5")])])
    assert text.splitlines() == ["[0.0-10.0] a", ">>> SIGNAL vers 12 s : chat ×5", "[10.0-20.0] b"]


def test_combine_scores_prechecks_and_fills_uncovered_candidates():
    cfg = ProposeCfg(opus_weight=0.5, min_signal=0.5, min_score=3, precheck_per_hour=1, precheck_min=5)
    cands = [Candidate(100, 130, 0.8, [Peak(115, 0.8, CHAT, "chat ×6")]),
             Candidate(900, 930, 0.6, [Peak(915, 0.6, COMMUNITY, "2 clips de spectateurs (40 vues)")])]
    out = combine([m(95, 140, 8), m(2000, 2050, 4), m(50, 40, 9), m(3500, 3700, 9)], cands, cfg, duration_s=3600)
    assert len(out) == 2
    first, second = out
    assert (first.start, round(first.score, 1), first.prechecked, first.reasons) == (95, 8.0, True, ["chat ×6"])
    assert second.start == 900 and second.title.startswith("Moment à 0:15") and second.prechecked
