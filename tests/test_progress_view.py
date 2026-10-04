from datetime import datetime, timedelta, timezone

import pytest

from clipfactory import progress_view as pv


def test_eta_uses_defaults_and_never_negative(session):
    pv._cache.clear()
    refs = pv.reference_s(session)                         # historique vide : valeurs par défaut
    assert refs["render"] == 58
    now = datetime.now(timezone.utc)
    # rendu commencé il y a 10 min (bien au-delà de la référence) : au moins 10 % de la référence, puis la QA
    assert pv.remaining_s(refs, "render", now - timedelta(minutes=10), now) == pytest.approx(58 * 0.1 + 15)
    assert pv.remaining_s(refs, None, None, now) == sum(refs[k] for k in pv.CHAIN)
    assert pv.remaining_s(refs, "ingest_remote", None, now) == pytest.approx(sum(refs[k] for k in pv.CHAIN))
    assert pv.preanalysis_rate(session) == pv.DEFAULT_RATE


def test_zero_ms_measures_are_ignored(session, profile, video):
    from clipfactory.db.models import UsageCost
    pv._cache.clear()
    for ms in (0, 0, 40_000):
        session.add(UsageCost(kind="render", duration_ms=ms, worker="runpod", gpu_eur=0, brain_input_tokens=0,
                              brain_output_tokens=0, brain_eur=0, video_id=video.id))
    session.flush()
    assert pv.reference_s(session)["render"] == 40


def test_fresh_progress_is_shown_stale_one_is_not(session, profile):
    from clipfactory.db.models import AppUser, Clip, ClipState, Moment, Task, TaskState, Video, VideoState
    pv._cache.clear()
    u = AppUser(email="p@example.com", username="pp", password_hash="x")
    session.add(u)
    session.flush()
    v = Video(url="https://www.youtube.com/watch?v=q", profile_id=profile.id, owner_id=u.id,
              state=VideoState.PROCESSING)
    session.add(v)
    session.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    session.add(m)
    session.flush()
    c = Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=30, state=ClipState.ANALYZING)
    session.add(c)
    session.flush()
    now = datetime.now(timezone.utc)
    t = Task(kind="render", clip_id=c.id, payload={}, state=TaskState.RUNNING, attempts=1, started_at=now,
             progress={"step": "render", "pct": 45, "at": (now - timedelta(seconds=10)).isoformat()})
    session.add(t)
    search = Video(url="https://www.youtube.com/watch?v=r", profile_id=profile.id, owner_id=u.id,
                   state=VideoState.PREANALYZING, preanalysis_s=1800)
    session.add(search)
    session.flush()
    session.add(Task(kind="preanalyze", video_id=search.id, payload={}, state=TaskState.RUNNING, attempts=1,
                     started_at=now - timedelta(seconds=60),
                     progress={"step": "audio", "pct": 62, "at": now.isoformat()}))
    session.flush()
    out = pv.user_progress(session, u.id, now)
    assert out["lots"][0]["clips"][0]["pct"] == 45
    # sous-étape et son pourcentage ; la barre globale reste l'estimation (elle ne recule jamais)
    assert out["searches"][0]["sub_step"] == "audio" and out["searches"][0]["sub_pct"] == 62
    assert out["searches"][0]["pct"] < 62
    t.progress = {"step": "render", "pct": 45, "at": (now - timedelta(minutes=2)).isoformat()}
    session.flush()
    assert "pct" not in pv.user_progress(session, u.id, now)["lots"][0]["clips"][0]


def test_real_crop_progress_drives_the_eta(session, profile):
    from clipfactory.db.models import AppUser, Clip, ClipState, Moment, Task, TaskState, Video, VideoState
    pv._cache.clear()
    u = AppUser(email="c@example.com", username="cc", password_hash="x")
    session.add(u)
    session.flush()
    v = Video(url="https://www.youtube.com/watch?v=c", profile_id=profile.id, owner_id=u.id,
              state=VideoState.PROCESSING)
    session.add(v)
    session.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    session.add(m)
    session.flush()
    c = Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=30, state=ClipState.ANALYZING)
    session.add(c)
    session.flush()
    now = datetime.now(timezone.utc)
    t = Task(kind="analyze", clip_id=c.id, payload={}, state=TaskState.RUNNING, attempts=1, started_at=now,
             progress={"step": "crop", "pct": 90, "at": now.isoformat()})
    session.add(t)
    session.flush()
    refs = pv.reference_s(session)
    eta = pv.user_progress(session, u.id, now)["lots"][0]["eta_s"]
    expected = refs["analyze"] * 0.1 + refs["render"] + refs["qa"]
    assert abs(eta - expected / 3) <= 1                    # 90 % du recadrage : il en reste 10 %
    t.progress = {"step": "crop", "pct": 90, "at": "pas une date"}
    session.flush()
    assert "pct" not in pv.user_progress(session, u.id, now)["lots"][0]["clips"][0]   # jamais d'erreur 500
