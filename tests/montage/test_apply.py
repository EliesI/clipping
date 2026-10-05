from clipfactory.montage.apply import (
    apply_framing, covers, effective_keyword, effective_template, effective_title, effective_words, plan_range, slice_plan, stack_spans,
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


def test_words_hidden_mask_independently():
    """Cas « masqué » séparé : le mot index 1 (bonjour) est exclu du résultat."""
    words = [{"w": " a", "s": 101.0, "e": 101.5, "p": 1}, {"w": " bonjour", "s": 103.0, "e": 103.4, "p": 1},
             {"w": " toi", "s": 104.0, "e": 104.3, "p": 1}]
    mt = m(words={1: {"hidden": True}})
    out = effective_words(words, mt, 102.0, 108.0)
    assert [w["w"] for w in out] == [" toi"]


def test_words_moved_outside_bounds():
    """Cas « déplacé hors bornes » séparé : le mot 1 (bonjour) est déplacé au-delà de [start, end]."""
    words = [{"w": " a", "s": 101.0, "e": 101.5, "p": 1}, {"w": " bonjour", "s": 103.0, "e": 103.4, "p": 1},
             {"w": " toi", "s": 104.0, "e": 104.3, "p": 1}]
    mt = m(words={1: {"start": 120.0, "end": 120.5}})
    out = effective_words(words, mt, 102.0, 108.0)
    assert [w["w"] for w in out] == [" toi"]


def test_slice_plan_with_shots_having_no_sx():
    """slice_plan avec un plan dont sx=None (pas d'écran partagé)."""
    a = ShotPlan(a=0, b=40, layout=["S0"] * 40, x=[0.3] * 40, zoom=[1080] * 40, tops=[[0.2] * 40], sx=None)
    plan = ClipPlan(start=100.0, end=110.0, fps=10.0, fps_str="10/1", src_w=1920, src_h=1080, frames=40, shots=[a])
    p = slice_plan(plan, 102.0, 104.0)
    assert p.shots[0].sx is None and p.shots[0].sy is None


def test_apply_framing_stack_refused_without_sx():
    """STACK est refusé si le shot n'a pas sx (pas d'écran partagé possible)."""
    plan = plan_100_110()
    p = apply_framing(plan, [FramingSegment(start=102.0, end=103.0, layout="STACK")])
    lay = [l for s in p.shots for l in s.layout]
    # Images 20-30 couvrent 102-103 dans le premier shot (sans sx), STACK refusé
    assert lay[20:30] == ["S0"] * 10


def test_apply_framing_stack_accepted_with_sx():
    """STACK est accepté si le shot a sx (écran partagé possible)."""
    plan = plan_100_110()
    p = apply_framing(plan, [FramingSegment(start=104.0, end=105.0, layout="STACK")])
    lay = [l for s in p.shots for l in s.layout]
    # Images 40-50 couvrent 104-105 dans le second shot (avec sx), STACK accepté
    assert lay[40:50] == ["STACK"] * 10


def test_apply_framing_with_zoom():
    """apply_framing applique zoom d'un segment."""
    plan = plan_100_110()
    p = apply_framing(plan, [FramingSegment(start=104.0, end=105.0, zoom=800)])
    zooms = [z for s in p.shots for z in s.zoom]
    # Images 40-50 couvrent 104-105
    assert zooms[40:50] == [800] * 10


def test_apply_framing_does_not_modify_original():
    """apply_framing fait une copie profonde : le plan original n'est pas modifié."""
    plan = plan_100_110()
    p = apply_framing(plan, [FramingSegment(start=104.0, end=105.0, layout="FIT")])
    original_lay = [l for s in plan.shots for l in s.layout]
    modified_lay = [l for s in p.shots for l in s.layout]
    # Plan original inchangé (reste S0), plan modifié a FIT dans images 40-50
    assert original_lay[40:50] == ["S0"] * 10 and modified_lay[40:50] == ["FIT"] * 10


def test_effective_keyword_returns_auto_without_montage():
    """effective_keyword retourne l'auto_keyword si pas de montage."""
    assert effective_keyword("my-keyword", None) == "my-keyword"
    assert effective_keyword(None, None) is None


def test_effective_keyword_returns_auto_without_hook():
    """effective_keyword retourne l'auto_keyword si montage n'a pas de hook_keyword."""
    assert effective_keyword("auto", m(hook_keyword=None)) == "auto"


def test_effective_keyword_montage_override():
    """effective_keyword utilise montage.hook_keyword s'il existe."""
    assert effective_keyword("auto", m(hook_keyword="override")) == "override"
    assert effective_keyword(None, m(hook_keyword="override")) == "override"


def test_slice_plan_keeps_the_game_path():
    plan = plan_100_110()
    plan.shots[0].gx = [i / 100 for i in range(40)]
    p = slice_plan(plan, 102.0, 108.0)
    assert p.shots[0].gx == [i / 100 for i in range(20, 40)] and p.shots[1].gx is None


def test_effective_words_carry_the_merge_group():
    from clipfactory.montage.apply import effective_words
    from clipfactory.montage.model import Montage
    words = [{"w": " a", "s": 1.0, "e": 1.2}, {"w": " b", "s": 1.3, "e": 1.5}, {"w": " c", "s": 1.6, "e": 1.8}]
    m = Montage.model_validate({"trim": {"start": 0, "end": 10}, "style": {"template": "classic"},
                                "words": {"0": {"group": 3}, "1": {"group": 3}}})
    out = effective_words(words, m, 0, 10)
    assert [w.get("g") for w in out] == [3, 3, None]


def test_manual_framing_sets_height_panels_and_game_centre():
    from clipfactory.montage.model import FramingSegment
    plan = plan_100_110()
    seg = FramingSegment(start=100.0, end=101.0, layout="STACK", x=0.2, y=0.6,
                         panels=[[0.25, 0.5, 0.5], [0.75, 0.5, 0.4]])
    out = apply_framing(plan, [seg])
    sh = out.shots[0]
    assert sh.layout[:10] == ["STACK"] * 10 and sh.layout[10] == "S0"
    assert sh.y[:10] == [0.6] * 10 and sh.y[10] is None
    assert sh.panels[0] == [[0.25, 0.5, 0.5], [0.75, 0.5, 0.4]] and sh.panels[10] is None
    assert sh.gx[:10] == [0.2] * 10 and sh.gx[10] == 0.5


def test_split_screen_needs_two_people_unless_framed_by_hand():
    from clipfactory.montage.model import FramingSegment
    plan = plan_100_110()            # premier plan : une seule personne
    assert apply_framing(plan, [FramingSegment(start=100.0, end=101.0, layout="STACK")]).shots[0].layout[0] == "S0"
    seg = FramingSegment(start=100.0, end=101.0, layout="STACK", panels=[[0.25, 0.5, 0.5], [0.75, 0.5, 0.5]])
    assert apply_framing(plan, [seg]).shots[0].layout[0] == "STACK"


def test_effective_words_keep_their_transcript_index():
    words = [{"w": " a", "s": 101.0, "e": 101.5, "p": 1}, {"w": " bonjour", "s": 103.0, "e": 103.4, "p": 1},
             {"w": " toi", "s": 104.0, "e": 104.3, "p": 1}]
    assert [w["i"] for w in effective_words(words, m(words={1: {"text": "salut"}}), 102.0, 108.0)] == [1, 2]
    assert "i" not in words[1]
