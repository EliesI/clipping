import pytest

from clipfactory.db.models import Clip, Moment, Template
from clipfactory.montage.model import Montage
from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare
from clipfactory.storage import plan_key, transcript_key
from tests.helpers import put_json
from tests.pipeline.render.test_render import plan_for


def setup(session, video):
    words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 1.0, "e": 1.4, "p": 1},
             {"w": " encore", "s": 2.0, "e": 2.6, "p": 1}]
    put_json(transcript_key(video.id), {"words": words})
    m = Moment(video_id=video.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="Titre auto",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=3.0)
    session.add(clip)
    session.flush()
    put_json(plan_key(video.id, clip.id), plan_for().model_dump())
    clip.plan_path = plan_key(video.id, clip.id)
    session.flush()
    return clip


def test_prepare_without_montage_matches_automatic(session, video, data_dir):
    clip = setup(session, video)
    inp = prepare(session, clip, None, None)
    assert inp.template_name == "classic" and inp.title == "Titre auto"
    assert [w["w"] for w in inp.words] == [" salut", " toi", " encore"] and "SALUT" in inp.ass


def test_prepare_applies_montage(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="minimal", config={"uppercase": False, "lowercase": True}))
    session.flush()
    mt = Montage.model_validate({"trim": {"start": 0.52, "end": 2.92}, "style": {"template": "minimal"},
                                 "words": {"2": {"text": "Bravo"}}, "title": {"enabled": False},
                                 "bands": [{"text": "Bande", "start": 1.0, "end": 2.0, "y": 1400}]})
    inp = prepare(session, clip, None, mt)
    assert inp.template_name == "minimal" and inp.title is None
    assert inp.plan.start == pytest.approx(0.52) and inp.plan.frames == 60
    assert [w["w"] for w in inp.words] == [" toi", " Bravo"] and "bravo" in inp.ass and "Bande" in inp.ass


def test_prepare_needs_analysis_when_trim_exceeds_plan(session, video, data_dir):
    clip = setup(session, video)
    mt = Montage.model_validate({"trim": {"start": 0.0, "end": 6.0}, "style": {"template": "classic"}})
    with pytest.raises(NeedsAnalysis):
        prepare(session, clip, None, mt)


def test_prepare_without_montage_keeps_the_plan_when_it_matches_the_clip(session, video, data_dir):
    clip = setup(session, video)
    assert prepare(session, clip, None, None).plan == plan_for()   # cas courant : identique au bit près


def test_prepare_without_montage_cuts_a_widened_plan_to_the_clip(session, video, data_dir):
    # plan élargi par une analyse enchaînée, puis montage effacé : le rendu automatique reste aux bornes du clip
    clip = setup(session, video)
    clip.start_s, clip.end_s = 0.52, 2.92
    session.flush()
    inp = prepare(session, clip, None, None)
    assert inp.plan.start == pytest.approx(0.52) and inp.plan.end == pytest.approx(2.92) and inp.plan.frames == 60
    assert [w["w"] for w in inp.words] == [" toi", " encore"]


def test_prepare_camsplit_uses_the_video_webcam(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="gaming", config={"layout": "camsplit", "camsplit": {"cam_h": 608, "title_gap": 52},
                                                "title_bar": {"avoid_faces": True}}))
    video.cam_box = [16, 266, 304, 168]
    session.flush()
    inp = prepare(session, clip, "gaming", None)
    assert inp.cam is not None and inp.cam.box == (16, 266, 304, 168) and inp.cam.cam_h == 608
    assert inp.band == 0 and inp.tpl.title_bar.margin_v == 660       # titre en haut de la zone jeu
    assert ",660,1" in next(line for line in inp.ass.splitlines() if line.startswith("Style: Title,"))


def test_prepare_camsplit_without_webcam_falls_back_to_auto(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="gaming", config={"layout": "camsplit"}))
    session.flush()
    inp = prepare(session, clip, "gaming", None)
    assert inp.cam is None and inp.tpl.title_bar.margin_v == 220
    # sans webcam : jeu sur fond flou pour tout le clip, centré
    assert {lay for sh in inp.plan.shots for lay in sh.layout} == {"GAME"}
    assert {x for sh in inp.plan.shots for x in sh.x} == {0.5}
    assert inp.game is not None and inp.game.frac == pytest.approx(0.70)


def test_prepare_camsplit_without_webcam_keeps_montage_segments(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="gaming", config={"layout": "camsplit", "game_band": {"frac": 0.8}}))
    session.flush()
    mt = Montage.model_validate({"trim": {"start": 0.0, "end": 3.0}, "style": {"template": "gaming"},
                                 "framing": [{"start": 1.0, "end": 2.0, "layout": "S0"}]})
    inp = prepare(session, clip, None, mt)
    fps, start = inp.plan.fps, inp.plan.start
    frames = [(start + (sh.a + k) / fps, sh.layout[k]) for sh in inp.plan.shots for k in range(sh.b - sh.a)]
    at = lambda t: min(frames, key=lambda f: abs(f[0] - t))[1]  # noqa: E731
    assert (at(0.5), at(1.5), at(2.5)) == ("GAME", "S0", "GAME")
    assert inp.game.frac == pytest.approx(0.8)


def test_prepare_auto_template_ignores_the_webcam(session, video, data_dir):
    clip = setup(session, video)
    video.cam_box = [16, 266, 304, 168]
    session.flush()
    assert prepare(session, clip, None, None).cam is None


def test_prepare_camsplit_forced_without_webcam(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="gaming", config={"layout": "camsplit"}))
    video.cam_box = []
    session.flush()
    assert prepare(session, clip, "gaming", None).cam is None


def test_prepare_montage_webcam_wins_over_the_video(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="gaming", config={"layout": "camsplit"}))
    session.flush()
    mt = Montage.model_validate({"trim": {"start": 0.0, "end": 3.0}, "style": {"template": "gaming"},
                                 "cam_box": [100, 50, 320, 180]})
    inp = prepare(session, clip, None, mt)
    assert inp.cam is not None and inp.cam.box == (100, 50, 320, 180)
    video.cam_box = [16, 266, 304, 168]
    session.flush()
    off = mt.model_copy(update={"cam_box": []})                 # « pas de webcam » forcé dans le montage
    inp = prepare(session, clip, None, off)
    assert inp.cam is None and {lay for sh in inp.plan.shots for lay in sh.layout} == {"GAME"}
