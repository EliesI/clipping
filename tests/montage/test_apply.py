from clipfactory.montage.apply import (
    apply_framing, covers, effective_template, effective_title, effective_words, plan_range, slice_plan, stack_spans,
)
from clipfactory.montage.model import FramingSegment, Montage
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan


def plan_100_110():
    # 10 s à 10 im/s : plan A (S0, 4 s) puis plan B (STACK possible, 6 s)
    a = ShotPlan(a=0, b=40, layout=["S0"] * 40, x=[0.3] * 40, zoom=[1080] * 40, tops=[[0.2] * 40])
    b = ShotPlan(a=40, b=100, layout=["S0"] * 60, x=[0.5] * 60, zoom=[1080] * 60,
                 sx=[[0.2] * 60, [0.8] * 60], sy=[[0.3] * 60] * 2, size=[0.1, 0.1], tops=[[0.2] * 60, [0.2] * 60])
    return ClipPlan(start=100.0, end=110.0, fps=10.0, fps_str="10/1", src_w=1920, src_h=1080, frames=100, shots=[a, b])


def m(**over):
    data = {"trim": {"start": 102.0, "end": 108.0}, "style": {"template": "classic"}}
    data.update(over)
    return Montage.model_validate(data)


def test_plan_range_is_union_with_trim():
    assert plan_range(100, 110, None) == (100, 110)
    assert plan_range(100, 110, m(trim={"start": 95, "end": 108})) == (95, 110)


def test_slice_plan_keeps_frames_inside_trim():
    p = slice_plan(plan_100_110(), 102.0, 108.0)
    assert (p.start, p.end, p.frames) == (102.0, 108.0, 60)
    assert [(s.a, s.b) for s in p.shots] == [(0, 20), (20, 60)]
    assert len(p.shots[1].sx[0]) == 40 and len(p.shots[0].tops[0]) == 20
    assert covers(plan_100_110(), 102, 108) and not covers(plan_100_110(), 95, 108)


def test_apply_framing_overrides_only_inside_segment():
    p = apply_framing(slice_plan(plan_100_110(), 102.0, 108.0),
                      [FramingSegment(start=103.0, end=104.0, layout="FIT"), FramingSegment(start=105.0, end=106.0, x=0.9)])
    lay = [l for s in p.shots for l in s.layout]
    xs = [x for s in p.shots for x in s.x]
    assert lay[:10] == ["S0"] * 10 and lay[10:20] == ["FIT"] * 10 and lay[20] == "S0"
    assert xs[30:40] == [0.9] * 10 and xs[40] == 0.5


def test_stack_spans_from_plan():
    assert stack_spans(plan_100_110()) == [(104.0, 110.0)]


def test_words_edits_hidden_and_moved_out():
    words = [{"w": " a", "s": 101.0, "e": 101.5, "p": 1}, {"w": " bonjour", "s": 103.0, "e": 103.4, "p": 1},
             {"w": " toi", "s": 104.0, "e": 104.3, "p": 1}, {"w": " là", "s": 105.0, "e": 105.2, "p": 1}]
    mt = m(words={1: {"text": "Bonsoir"}, 2: {"hidden": True}, 3: {"start": 120.0, "end": 120.5}})
    out = effective_words(words, mt, 102.0, 108.0)
    assert [(w["w"], w["s"]) for w in out] == [(" Bonsoir", 103.0)]
    assert [w["w"] for w in effective_words(words, None, 102.0, 108.0)] == [" bonjour", " toi", " là"]


def test_template_overrides_merge_nested():
    tpl = effective_template({"size": 80, "title_bar": {"size": 72}}, m(style={"template": "classic",
                             "overrides": {"size": 96, "title_bar": {"margin_v": 300}}}))
    assert tpl.size == 96 and tpl.title_bar.size == 72 and tpl.title_bar.margin_v == 300


def test_title_text_and_switch():
    assert effective_title("Auto", None) == "Auto"
    assert effective_title("Auto", m(title={"text": "Mien"})) == "Mien"
    assert effective_title("Auto", m(title={"enabled": False})) is None
