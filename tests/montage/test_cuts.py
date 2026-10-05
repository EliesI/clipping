import pytest

from clipfactory.montage.cuts import cut_plan, kept_spans, out_offset, remap_span, remap_words, removed_frames
from clipfactory.montage.model import Cut, Montage, check_montage
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan


def plan(n=100, fps=10.0):
    half = n // 2
    return ClipPlan(start=100.0, end=100 + n / fps, fps=fps, fps_str="10/1", src_w=1920, src_h=1080, frames=n, shots=[
        ShotPlan(a=0, b=half, layout=["S0"] * half, x=[0.3] * half, zoom=[1080] * half),
        ShotPlan(a=half, b=n, layout=["FIT"] * (n - half), x=[0.5] * (n - half), zoom=[1080] * (n - half))])


def test_removed_frames_snap_merge_and_clamp():
    cuts = [Cut(start=103.0, end=104.0), Cut(start=103.5, end=104.52), Cut(start=99.0, end=100.2), Cut(start=120, end=130)]
    assert removed_frames(plan(), cuts) == [(0, 2), (30, 45)]
    assert kept_spans(100, [(0, 2), (30, 45)]) == [(2, 30), (45, 100)]


def test_out_offset_skips_cut_time_and_lands_on_the_join():
    rem = [(20, 30)]                        # 102–103 s coupées
    assert out_offset(101.0, 100.0, 10.0, rem) == pytest.approx(1.0)
    assert out_offset(102.5, 100.0, 10.0, rem) == pytest.approx(2.0)     # dans la coupe : la jonction
    assert out_offset(104.0, 100.0, 10.0, rem) == pytest.approx(3.0)
    assert remap_span(102.2, 102.8, 100.0, 10.0, rem) is None
    assert remap_span(101.5, 103.5, 100.0, 10.0, rem) == pytest.approx((101.5, 102.5))


def test_cut_plan_keeps_only_kept_frames_and_splits_shots():
    p = cut_plan(plan(), [(20, 30), (45, 55)])
    assert p.frames == 80 and p.end == pytest.approx(108.0)
    assert [(s.a, s.b) for s in p.shots] == [(0, 20), (20, 35), (35, 80)]
    assert p.shots[2].layout[0] == "FIT" and len(p.shots[2].x) == 45
    assert cut_plan(plan(), []) == plan()


def test_words_in_cuts_disappear_others_shift_and_keep_source_times():
    words = [{"w": " a", "s": 101.0, "e": 101.4, "i": 7}, {"w": " euh", "s": 102.2, "e": 102.6, "i": 8},
             {"w": " b", "s": 103.5, "e": 103.9, "i": 9}]
    out = remap_words(words, 100.0, 10.0, [(20, 30)])
    assert [w["i"] for w in out] == [7, 9]
    assert out[1]["s"] == pytest.approx(102.5) and out[1]["s0"] == 103.5


def base(**over):
    data = {"trim": {"start": 100.0, "end": 112.0}, "style": {"template": "classic"}}
    data.update(over)
    return Montage.model_validate(data)


def check(m):
    return check_montage(m, clip_start=100.0, clip_end=112.0, source_duration=600.0, stack_spans=[],
                         templates={"classic": {}}, assets=set())


def test_cuts_inside_trim_no_overlap_and_kept_duration_counts():
    assert check(base(cuts=[{"start": 101, "end": 103}])) == []
    assert any("hors des bornes" in e for e in check(base(cuts=[{"start": 99, "end": 101}])))
    assert any("chevauchent" in e for e in check(base(cuts=[{"start": 101, "end": 103}, {"start": 102, "end": 104}])))
    assert any("5 et 180" in e for e in check(base(cuts=[{"start": 101, "end": 109}])))   # 4 s gardées
