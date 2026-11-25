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


def test_compact_annotation_keeps_each_sentence_inside_its_seconds():
    segs = [{"start": 0.98, "end": 4.8, "text": "a"}, {"start": 7.2, "end": 10.2, "text": "b"}]
    assert annotate(segs, [], compact=True).splitlines() == ["[0-5] a", "[7-11] b"]


def test_combine_scores_prechecks_and_fills_uncovered_candidates():
    cfg = ProposeCfg(opus_weight=0.5, min_signal=0.5, min_score=3, precheck_min=5)
    cands = [Candidate(100, 130, 0.8, [Peak(115, 0.8, CHAT, "chat ×6")]),
             Candidate(900, 930, 0.6, [Peak(915, 0.6, COMMUNITY, "2 clips de spectateurs (40 vues)")])]
    out = combine([m(95, 140, 8), m(2000, 2050, 4), m(50, 40, 9), m(3500, 3700, 9)], cands, cfg, duration_s=3600)
    assert len(out) == 2
    first, second = out
    assert (first.start, round(first.score, 1), first.prechecked, first.reasons) == (95, 8.0, True, ["chat ×6"])
    assert second.start == 900 and second.title.startswith("Moment à 0:15") and second.prechecked
    # signaux datés gardés pour les repères de rythme de l'éditeur
    assert first.marks == [[115, CHAT, 0.8, "chat ×6", 0.0]] and second.marks[0][0] == 915


def test_without_chat_the_ai_score_weighs_more():
    cfg = ProposeCfg(opus_weight=0.6, opus_weight_no_chat=0.85, min_score=0)
    with_chat = combine([m(100, 140, 8)], [], cfg, duration_s=3600)
    without = combine([m(100, 140, 8)], [], cfg, duration_s=3600, chat=False)
    assert (round(with_chat[0].score, 1), round(without[0].score, 1)) == (4.8, 6.8)   # avis posé, sans rires ni chat


def test_too_long_and_duplicate_moments_are_dropped():
    cfg = ProposeCfg(min_score=0, max_duration_s=90)
    out = combine([m(100, 160, 8), m(105, 165, 6), m(1000, 2200, 9)], [], cfg, duration_s=3600)
    assert [(p.start, p.end) for p in out] == [(100, 160)]


def test_gaming_moments_follow_the_kind_maximum():
    cfg = ProposeCfg(min_score=0, max_duration_s=90)
    out = combine([graded(100, 135), graded(300, 360)], [], cfg, duration_s=3600, kind="gaming")
    assert [(p.start, p.end) for p in out] == [(100, 135)]                 # 60 s > 40 s (× 1,2) : écarté


def test_gaming_prompt_asks_for_the_kind_durations():
    from clipfactory.brain.base import BrainResult
    from clipfactory.moments import propose
    prompts = []

    class Brain:
        def complete_json(self, prompt, schema):
            prompts.append(prompt)
            return BrainResult({"moments": []}, "m", 1, 1, 1)
    segs = [{"start": 0, "end": 10, "text": "a"}]
    propose.ask_opus(segs, [], Brain(), "fr", ProposeCfg(min_duration_s=10, max_duration_s=90), kind="gaming")
    assert "entre 10 et 40 secondes" in prompts[0] and "0 à 4 par heure" in prompts[0]
    assert "dialogue de PNJ" in prompts[0]


def test_empty_transcript_window_is_skipped(monkeypatch):
    from clipfactory.brain.base import BrainResult
    from clipfactory.moments import propose

    class Brain:
        def complete_json(self, prompt, schema):
            return BrainResult({"moments": []}, "m", 1, 1, 1)
    segs = [{"start": 0, "end": 10, "text": "a"}]
    monkeypatch.setattr(propose, "chunk_segments", lambda s, **_: [[], segs])
    assert propose.ask_opus(segs, [], Brain(), "fr", ProposeCfg())[0] == []


def test_reasons_are_summarised_by_kind():
    from clipfactory.moments.propose import summarise
    assert summarise(["son +10 LU", "chat ×3", "son +17 LU", "1 clip de spectateurs (53 vues)", "chat ×5, rires",
                      "1 clip de spectateurs (11 vues)", "« clippez »", "le chat demande un clip", "« clippez »"]) == \
        ["2 clips de spectateurs (64 vues)", "« clippez »", "chat ×5, rires", "le chat demande un clip", "son fort ×2"]


def graded(start, end, flags=(), **c):
    from clipfactory.scoring import Criteria
    base = {"hook": 5, "standalone": 5, "payoff": 5, "emotion": 5, "value": 5, "rhythm": 5}
    return MomentOut(start=start, end=end, hook="h", reason="r", title_idea="T", flags=list(flags),
                     criteria=Criteria(**{**base, **c}))


def test_graded_moments_get_the_type_potential_and_prechecks_follow_the_threshold():
    cfg = ProposeCfg(min_score=5, precheck_min=8.5)
    strong = dict(hook=9, standalone=9, payoff=9, emotion=6, value=10, rhythm=8)
    out = combine([graded(100, 140, **strong), graded(300, 340, **strong), graded(500, 540, ["sensitive"], **strong),
                   graded(700, 740, ["sponsor"], **strong), graded(900, 940, hook=2, standalone=3)],
                  [], cfg, duration_s=3600, chat=False, kind="podcast")
    assert [(p.start, round(p.score, 1), p.prechecked) for p in out] == \
        [(100, 10.0, True), (300, 10.0, True), (500, 10.0, False)]  # tous au-dessus du seuil, sans quota
    assert out[0].grid["badges"] == ["value", "hook", "payoff"] and out[2].flags == ["sensitive"]


def test_viewer_clips_lift_a_graded_moment_to_the_floor():
    cfg = ProposeCfg(min_score=5, precheck_min=7.5)
    cands = [Candidate(100, 130, 0.6, [Peak(115, 0.6, COMMUNITY, "2 clips de spectateurs (40 vues)")])]
    out = combine([graded(95, 130, hook=3, standalone=3)], cands, cfg, duration_s=3600, chat=True, kind="gaming")
    assert round(out[0].score, 1) == 7.5 and out[0].prechecked


def test_proposals_survive_a_json_round_trip_with_numpy_signals():
    import json
    from dataclasses import asdict

    import numpy as np
    cfg = ProposeCfg(min_score=5, precheck_min=7.5)
    cands = [Candidate(100, 130, np.float64(0.9), [Peak(115, 0.9, "game", "triplé")])]
    out = combine([graded(95, 130, hook=9, emotion=9, payoff=9)], cands, cfg, duration_s=3600, chat=True, kind="gaming")
    assert json.loads(json.dumps([asdict(p) for p in out]))[0]["prechecked"] in (True, False)


def test_a_double_kill_is_always_prechecked_even_if_rated_low():
    cfg = ProposeCfg(min_score=5, precheck_min=8.5)
    cands = [Candidate(100, 130, 0.9, [Peak(115, 0.9, "game", "doublé", span=4)]),
             Candidate(300, 330, 0.4, [Peak(315, 0.4, "game", "kill")])]
    out = combine([graded(95, 130, hook=3, standalone=3), graded(295, 330, hook=3, standalone=3)], cands, cfg,
                  duration_s=3600, chat=True, kind="gaming")
    scores = {round(p.start): (round(p.score, 1), p.prechecked) for p in out}
    assert scores[95] == (8.5, True)                         # doublé : plancher des séries, pré-coché
    assert not scores.get(295, (0, False))[1]                # kill simple : pas de plancher (ni pré-coché)


def test_every_player_kill_is_proposed_and_a_double_is_prechecked():
    cfg = ProposeCfg(min_score=5, precheck_min=8.5)
    cands = [Candidate(300, 330, 0.4, [Peak(315, 0.4, "game", "kill")]),                    # kill seul, sans Opus
             Candidate(600, 640, 0.9, [Peak(610, 0.9, "game", "doublé", span=5)])]
    out = combine([graded(0, 30)], cands, cfg, duration_s=3600, chat=True, kind="gaming")
    by_start = {round(p.start): (round(p.score, 1), p.prechecked) for p in out}
    assert by_start[300] == (6.5, False)                    # proposé, pas pré-coché
    assert by_start[600] == (8.5, True)                     # doublé : bon score, pré-coché


def test_a_kill_just_after_an_ai_moment_still_gets_its_own_proposal():
    cfg = ProposeCfg(min_score=5, precheck_min=8.5)
    cands = [Candidate(440, 470, 0.9, [Peak(455, 0.9, "game", "doublé", span=4)])]          # 5 s après le moment
    out = combine([graded(400, 450, hook=8, emotion=8)], cands, cfg, duration_s=3600, chat=True, kind="gaming")
    kill = [p for p in out if any(m[1] == "game" for m in p.marks)]
    assert len(kill) == 1 and kill[0].start == 440 and kill[0].prechecked              # doublé proposé et pré-coché
    assert all(not any(m[1] == "game" for m in p.marks) for p in out if p.start == 400)   # pas compté pour l'autre


def test_an_ai_moment_starting_just_after_its_kill_is_widened_to_show_it():
    cfg = ProposeCfg(min_score=5, precheck_min=8.5)
    cands = [Candidate(3440, 3480, 0.9, [Peak(3458, 0.9, "game", "doublé", span=24)])]
    out = combine([graded(3459.4, 3480, hook=8, emotion=8)], cands, cfg, duration_s=7200, chat=True, kind="gaming")
    p = next(p for p in out if p.opus)
    assert (p.start, p.end) == (3455.0, 3484.0) and p.prechecked       # le doublé entier se voit
