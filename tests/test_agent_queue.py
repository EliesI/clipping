"""Vidéos de l'agent : marquées par passe (`agent_run_id`), traitées par le seul PC."""
from datetime import timedelta

from clipfactory import moments_choice
from clipfactory.db.models import (AgentRun, AppUser, Clip, Moment, Task, TaskKind, Video, VideoState)
from clipfactory.queue import claim, enqueue, utcnow

GPU = {TaskKind.PREANALYZE, TaskKind.RENDER}


def _run(session) -> AgentRun:
    run = AgentRun(deadline_at=utcnow() + timedelta(hours=1))
    session.add(run)
    session.flush()
    return run


def _agent_video(session, profile) -> Video:
    v = Video(url="https://www.youtube.com/watch?v=ag", profile_id=profile.id, agent_run_id=_run(session).id)
    session.add(v)
    session.flush()
    return v


def test_agent_run_defaults(session):
    run = _run(session)
    session.commit()
    assert run.state == "analyzing" and run.dry_run is False and run.started_at is not None
    assert run.finished_at is None and run.summary is None and run.error is None


def test_agent_task_is_pc_only(session, profile):
    v = _agent_video(session, profile)
    enqueue(session, TaskKind.PREANALYZE, video_id=v.id)
    session.commit()
    assert claim(session, GPU, 600, exclude_pc_only=True) is None
    assert claim(session, GPU, 600) is not None


def test_agent_task_claimed_in_youtube_only_mode(session, profile):
    v = _agent_video(session, profile)
    enqueue(session, TaskKind.PREANALYZE, video_id=v.id)
    session.commit()
    assert claim(session, GPU, 600, youtube_only=True) is not None


def test_agent_only_skips_client_tasks(session, profile, video):
    enqueue(session, TaskKind.PREANALYZE, video_id=video.id)
    agent = _agent_video(session, profile)
    mine = enqueue(session, TaskKind.PREANALYZE, video_id=agent.id)
    session.commit()
    assert claim(session, GPU, 600, agent_only=True).id == mine.id
    assert claim(session, GPU, 600, agent_only=True) is None


def test_youtube_only_takes_agent_task_and_leaves_client_gpu_task(session, profile, video):
    client = enqueue(session, TaskKind.PREANALYZE, video_id=video.id)    # client : ni YouTube ni pc_only
    mine = enqueue(session, TaskKind.PREANALYZE, video_id=_agent_video(session, profile).id)
    session.commit()
    assert claim(session, GPU, 600, youtube_only=True).id == mine.id
    assert claim(session, GPU, 600, youtube_only=True) is None
    assert claim(session, GPU, 600, exclude_pc_only=True).id == client.id   # reste pour RunPod


def test_agent_task_of_clip(session, profile):
    v = _agent_video(session, profile)
    m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="T", flags=[],
               selected=True, prompt_version="v1")
    session.add(m)
    session.flush()
    clip = Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=30)
    session.add(clip)
    session.flush()
    enqueue(session, TaskKind.RENDER, clip_id=clip.id)
    session.commit()
    assert claim(session, GPU, 600, exclude_pc_only=True) is None
    assert claim(session, GPU, 600, agent_only=True) is not None


def test_choose_propagates_agent_run(session, profile):
    u = AppUser(email="a@clipy.fr", password_hash="x", username="agent", unlimited=True)
    session.add(u)
    session.flush()
    v = Video(source_path="sources/1.mp4", profile_id=profile.id, owner_id=u.id, duration_s=3600,
              state=VideoState.CHOOSING, preanalysis_s=3600, agent_run_id=_run(session).id)
    session.add(v)
    session.flush()
    for i, (a, b) in enumerate([(100, 130), (500, 540)]):
        session.add(Moment(video_id=v.id, start_s=a, end_s=b, score=8, hook="", reason="", title_idea=f"T{i}",
                           flags=[], selected=False, prompt_version="propose/v1", proposal=True))
    session.flush()
    ids = [m.id for m in session.query(Moment).filter_by(video_id=v.id)]
    kids = moments_choice.choose(session, v, u, ids)
    assert len(kids) == 2 and {k.agent_run_id for k in kids} == {v.agent_run_id}


def test_agent_youtube_passage_downloads_on_the_pc(session, profile, monkeypatch):
    """Sans proxy, le VPS ne lit plus YouTube : un passage YouTube de l'agent se télécharge sur le PC de l'agent,
    même avec des cookies YouTube restés configurés (youtube_auth.enabled())."""
    from types import SimpleNamespace
    from clipfactory import youtube_auth
    from clipfactory.api import videos
    monkeypatch.setattr(videos, "get_settings", lambda: SimpleNamespace(youtube_ingest_on_gpu=False))
    monkeypatch.setattr(youtube_auth, "enabled", lambda: True)
    u = AppUser(email="a@clipy.fr", password_hash="x", username="agent", unlimited=True)
    session.add(u)
    session.flush()
    v = Video(url="https://www.youtube.com/watch?v=ag", profile_id=profile.id, owner_id=u.id, duration_s=3600,
              state=VideoState.CHOOSING, preanalysis_s=3600, agent_run_id=_run(session).id)
    client = Video(url="https://www.youtube.com/watch?v=cl", profile_id=profile.id, owner_id=u.id, duration_s=3600,
                   state=VideoState.CHOOSING, preanalysis_s=3600)
    session.add_all([v, client])
    session.flush()
    for parent in (v, client):
        session.add(Moment(video_id=parent.id, start_s=100, end_s=130, score=8, hook="", reason="", title_idea="T",
                           flags=[], selected=False, prompt_version="propose/v1", proposal=True))
    session.flush()
    kid = moments_choice.choose(session, v, u, [m.id for m in session.query(Moment).filter_by(video_id=v.id)])[0]
    other = moments_choice.choose(session, client, u,
                                  [m.id for m in session.query(Moment).filter_by(video_id=client.id)])[0]
    session.commit()
    assert [t.kind for t in session.query(Task).filter_by(video_id=kid.id)] == [TaskKind.INGEST_REMOTE.value]
    assert [t.kind for t in session.query(Task).filter_by(video_id=other.id)] == [TaskKind.INGEST.value]
    remote = {TaskKind.INGEST_REMOTE}
    assert claim(session, remote, 600, exclude_pc_only=True) is None          # jamais RunPod
    assert claim(session, remote, 600, agent_only=True).video_id == kid.id    # le PC de l'agent la prend
