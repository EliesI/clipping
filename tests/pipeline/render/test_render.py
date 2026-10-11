import pytest

from clipfactory.db.models import Clip, Moment, Render, TaskKind, Template
from clipfactory.errors import PermanentError
from clipfactory.media import probe
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.render.encode import render_clip
from clipfactory.pipeline.render.handler import render
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.storage import debug_key, plan_key, render_key, source_key, subs_key, transcript_key
from tests.helpers import make_test_video, make_vfr_video, put_json, put_test_video

pytestmark = pytest.mark.video


def plan_for(n=75, w=640, h=360):
    half = n // 2
    return ClipPlan(start=0.0, end=n / 25, fps=25.0, fps_str="25/1", src_w=w, src_h=h, frames=n, shots=[
        ShotPlan(a=0, b=half, layout=["S0"] * half, x=[0.5] * half, zoom=[h] * half),
        ShotPlan(a=half, b=n, layout=["STACK"] * (n - half), x=[0.5] * (n - half), zoom=[h] * (n - half),
                 sx=[[0.25] * (n - half), [0.75] * (n - half)], sy=[[0.3] * (n - half)] * 2, size=[0.1, 0.1])])


def test_render_clip_produces_vertical_video(tmp_path):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    dst = tmp_path / "out.mp4"
    written = render_clip(src, plan_for(), ass, dst, "x264", 0.28)
    info = probe(dst)
    assert written == 75 and (info.width, info.height, info.fps_str) == (1080, 1920, "25/1")
    assert abs(info.duration - 3.0) < 0.2


def test_render_clip_on_vfr_source_writes_every_planned_frame(tmp_path):
    src = make_vfr_video(tmp_path / "src.mp4", size="640x360")  # 4 s à cadence variable
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    assert abs(render_clip(src, plan_for(100), ass, tmp_path / "out.mp4", "x264", 0.28) - 100) <= 1


def setup_clip(session, video, data_dir):
    put_test_video(source_key(video.id), data_dir, seconds=3, size="640x360")
    words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 0.9, "e": 1.4, "p": 1}]
    put_json(transcript_key(video.id), {"words": words})
    m = Moment(video_id=video.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="Titre",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=3.0)
    session.add(clip)
    session.flush()
    put_json(plan_key(video.id, clip.id), plan_for().model_dump())
    clip.plan_path = plan_key(video.id, clip.id)
    session.flush()
    return clip


def test_render_handler_default_then_other_template(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    session.add(Template(name="bold", config={"highlight": "#00FF00"}))
    session.flush()
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id, payload={"template": "bold", "chain": False}))
    rows = session.query(Render).order_by(Render.id).all()
    assert [r.path.split("/")[-1] for r in rows] == ["classic.mp4", "bold.mp4"]
    assert all(r.size_bytes > 0 and abs(r.duration_s - 3.0) < 0.2 for r in rows)
    assert store.get_bytes(subs_key(video.id, clip.id, "classic")).decode().count("SALUT") >= 1


def _rendered_clip(session, video, data_dir):
    clip = setup_clip(session, video, data_dir)
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    return clip


def test_render_publishes_files_and_records_key(session, video, data_dir, store):
    clip = _rendered_clip(session, video, data_dir)
    row = session.query(Render).one()
    assert row.path == render_key(video.id, clip.id, "classic")
    assert store.exists(row.path) and store.exists(subs_key(video.id, clip.id, "classic"))
    assert not store.exists(debug_key(video.id, clip.id, "classic"))          # CF_DEBUG_VIDEOS=false par défaut
    assert list(get_settings().work_dir.iterdir()) == []
    first = row.created_at
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    assert row.created_at > first                                              # date du dernier rendu


def test_render_with_debug_videos(session, video, data_dir, store, monkeypatch):
    monkeypatch.setenv("CF_DEBUG_VIDEOS", "true")
    get_settings.cache_clear()
    clip = _rendered_clip(session, video, data_dir)
    assert store.exists(debug_key(video.id, clip.id, "classic"))


def test_render_refuses_expired_source(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    video.source_expired_at = utcnow()
    with pytest.raises(PermanentError, match="source supprimée"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))


def test_render_without_source_is_permanent(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    store.delete(source_key(video.id))
    with pytest.raises(PermanentError, match="source"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))


def _ffmpeg_children():
    import os
    from pathlib import Path
    found = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                stat = (d / "stat").read_text().rsplit(")", 1)
                if int(stat[1].split()[1]) == os.getpid() and "ffmpeg" in (d / "comm").read_text():
                    found.append(d.name)
            except OSError:
                pass
    return found


def test_render_clip_kills_ffmpeg_when_compose_fails(tmp_path, monkeypatch):
    from clipfactory.pipeline.render import encode
    real = encode.compose
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] == 5:
            raise ValueError("boom")
        return real(*a, **k)

    monkeypatch.setattr(encode, "compose", boom)
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    with pytest.raises(ValueError, match="boom"):
        render_clip(src, plan_for(), ass, tmp_path / "out.mp4", "x264", 0.28)
    assert _ffmpeg_children() == []


def test_render_clip_frame_count_mismatch(tmp_path):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    plan = plan_for()
    plan.frames = 200
    with pytest.raises(RuntimeError, match="200"):
        render_clip(src, plan, ass, tmp_path / "out.mp4", "x264", 0.28)


def test_filter_path_escapes():
    from pathlib import Path
    from clipfactory.pipeline.render.encode import _filter_path
    assert _filter_path(Path("/a/l'été:x\\y.ass")) == "/a/l\\\\\\'été\\\\:x\\\\\\\\y.ass"


def test_render_clip_with_apostrophe_path(tmp_path):
    d = tmp_path / "l'été"
    d.mkdir()
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = d / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    assert render_clip(src, plan_for(), ass, tmp_path / "out.mp4", "x264", 0.28) == 75


@pytest.mark.parametrize("name", ["../x", "a/b", "l'été", "a b"])
def test_render_invalid_template_name(session, video, data_dir, store, name):
    clip = setup_clip(session, video, data_dir)
    with pytest.raises(PermanentError, match="nom de modèle de style invalide"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id, payload={"template": name}))


def test_grade_filter():
    from clipfactory.config import Grade
    from clipfactory.pipeline.render.encode import grade_filter
    assert grade_filter(None) == ""
    assert grade_filter(Grade()) == "eq=brightness=0:contrast=1:saturation=1:gamma=1,"
    f = grade_filter(Grade(saturation=0.5, shadows=(-0.05, 0, 0.08), highlights=(0.02, 0, 0),
                           curve=[(0, 0.04), (1, 0.92)], vignette=0.7))
    assert f == ("eq=brightness=0:contrast=1:saturation=0.5:gamma=1,colorbalance=rs=-0.05:bs=0.08:rh=0.02,"
                 "curves=all='0/0.04 1/0.92',vignette=angle=0.7,")


def test_render_clip_with_grade_darkens(tmp_path):
    from clipfactory.config import Grade
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    render_clip(src, plan_for(), ass, tmp_path / "plain.mp4", "x264", 0.28)
    render_clip(src, plan_for(), ass, tmp_path / "dark.mp4", "x264", 0.28, grade=Grade(brightness=-0.2, vignette=0.8))

    def mean_luma(p):
        import subprocess
        out = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(p), "-frames:v", "1", "-vf",
                              "signalstats,metadata=print:file=-", "-f", "null", "-"],
                             capture_output=True, text=True, check=True).stdout
        return float(next(l for l in out.splitlines() if "YAVG" in l).split("=")[1])
    assert mean_luma(tmp_path / "dark.mp4") < mean_luma(tmp_path / "plain.mp4") - 20


def test_render_clip_writes_debug_video(tmp_path):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    plan = plan_for()
    plan.shots[0].tops = [[0.2] * len(plan.shots[0].layout)]
    render_clip(src, plan, ass, tmp_path / "out.mp4", "x264", 0.28, band=208,
                debug_dst=tmp_path / "debug.mp4", title_zone=(0, 208))
    info = probe(tmp_path / "debug.mp4")
    assert (info.width, info.height) == (960 + 304, 540) and info.duration > 2.5


def test_render_clip_camsplit(tmp_path):
    from clipfactory.pipeline.render.frame import CamLayout
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    dst = tmp_path / "out.mp4"
    assert render_clip(src, plan_for(), ass, dst, "x264", 0.28, cam=CamLayout((5, 89, 101, 56))) == 75
    info = probe(dst)
    assert (info.width, info.height) == (1080, 1920)


def test_render_handler_camsplit_with_webcam(session, video, data_dir, store, tmp_path):
    clip = setup_clip(session, video, data_dir)
    session.add(Template(name="gaming", config={"layout": "camsplit", "subtitles": False,
                                                "title_bar": {"box_color": "#000000", "text_color": "#FFFFFF"}}))
    video.cam_box = [5, 89, 101, 56]
    session.flush()
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id, payload={"template": "gaming", "chain": False}))
    row = session.query(Render).one()
    assert row.path == render_key(video.id, clip.id, "gaming")
    store.get_file(row.path, tmp_path / "gaming.mp4")
    assert probe(tmp_path / "gaming.mp4").height == 1920
    ass = store.get_bytes(subs_key(video.id, clip.id, "gaming")).decode()
    dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert len(dialogues) == 1 and dialogues[0].endswith("\\pos(540,660)}TITRE")   # le titre en haut du jeu, aucun sous-titre


def test_render_clip_skips_cut_frames_and_audio(tmp_path):
    from clipfactory.montage.cuts import cut_plan
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    skip = [(20, 45)]                                   # 1 s coupée au milieu (0,8–1,8 s)
    p = cut_plan(plan_for(), skip)
    written = render_clip(src, p, ass, tmp_path / "out.mp4", "x264", 0.28, skip=skip, src_frames=75)
    info = probe(tmp_path / "out.mp4")
    assert written == 50 and abs(info.duration - 2.0) < 0.2
