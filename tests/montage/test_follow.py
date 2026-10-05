import pytest

from clipfactory.config import FramingParams
from clipfactory.montage.apply import apply_framing, follow_targets, plan_fits
from clipfactory.montage.model import FramingSegment, Montage
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan, follow_paths


def dets_two_people(n=40):
    # deux personnes immobiles : à gauche (x ≈ 0,2) et à droite (x ≈ 0,8)
    return [{"persons": [[0.15, 0.2, 0.25, 0.9], [0.75, 0.2, 0.85, 0.9]], "faces": []} for _ in range(n)]


def test_follow_picks_the_person_closest_to_the_click_on_the_segment_only():
    shots = [ShotPlan(a=0, b=40, layout=["S0"] * 40, x=[0.2] * 40, zoom=[1080] * 40)]
    follow_paths(shots, dets_two_people(), [[101.0, 102.0, 101.5, 0.79, 0.3]], 100.0, 20.0, FramingParams())
    fx = shots[0].fx
    assert fx[:20] == [None] * 20 and all(abs(v - 0.8) < 0.02 for v in fx[20:40])


def m(framing):
    return Montage.model_validate({"trim": {"start": 100.0, "end": 102.0}, "style": {"template": "classic"},
                                   "framing": framing})


def test_followed_x_replaces_the_automatic_one_unless_set_by_hand():
    plan = ClipPlan(start=100.0, end=102.0, fps=20.0, fps_str="20/1", src_w=1920, src_h=1080, frames=40,
                    shots=[ShotPlan(a=0, b=40, layout=["DUO"] * 40, x=[0.5] * 40, zoom=[1080] * 40, fx=[0.8] * 40)])
    out = apply_framing(plan, [FramingSegment(start=100.0, end=101.0, follow=[100.5, 0.8, 0.3])])
    assert out.shots[0].x[:20] == [0.8] * 20 and out.shots[0].layout[0] == "S0" and out.shots[0].x[20] == 0.5
    manual = apply_framing(plan, [FramingSegment(start=100.0, end=101.0, x=0.3, follow=[100.5, 0.8, 0.3])])
    assert manual.shots[0].x[0] == 0.3


def test_plan_must_have_computed_exactly_the_requested_follows():
    seg = {"start": 100.0, "end": 101.0, "follow": [100.5, 0.8, 0.3]}
    plan = ClipPlan(start=100.0, end=102.0, fps=20.0, fps_str="20/1", src_w=1920, src_h=1080, frames=40, shots=[])
    assert follow_targets(m([seg])) == [[100.0, 101.0, 100.5, 0.8, 0.3]]
    assert not plan_fits(plan, m([seg]), 100.0, 102.0)
    assert plan_fits(plan.model_copy(update={"follows": [[100.0, 101.0, 100.5, 0.8, 0.3]]}), m([seg]), 100.0, 102.0)
    assert plan_fits(plan, m([]), 100.0, 102.0)


@pytest.mark.parametrize("follow", [[100.5, 1.2, 0.3], [99.0, 0.5, 0.5], [100.5, 0.5]])
def test_follow_point_is_validated(follow):
    with pytest.raises(Exception):
        m([{"start": 100.0, "end": 101.0, "follow": follow}])
