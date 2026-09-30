import pytest
from sqlalchemy.exc import IntegrityError

from clipfactory.db.models import (
    GPU_KINDS, IO_KINDS, Clip, ClipMetadata, ClipState, Moment, Task, TaskKind, TaskState, Video, VideoState,
)


def test_video_defaults(video):
    assert video.state == VideoState.QUEUED
    assert video.created_at is not None


def test_sha256_is_unique(session, profile):
    session.add_all([Video(sha256="x" * 64, profile_id=profile.id), Video(sha256="x" * 64, profile_id=profile.id)])
    with pytest.raises(IntegrityError):
        session.commit()


def test_clip_metadata_unique_per_platform(session, video):
    m = Moment(video_id=video.id, start_s=1, end_s=30, score=8, hook="h", reason="r", title_idea="t",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=1, end_s=30)
    session.add(clip)
    session.flush()
    session.add_all([ClipMetadata(clip_id=clip.id, platform="tiktok", description="a", hashtags=[]),
                     ClipMetadata(clip_id=clip.id, platform="tiktok", description="b", hashtags=[])])
    with pytest.raises(IntegrityError):
        session.commit()


def test_task_defaults_and_kinds(session, video):
    t = Task(kind=TaskKind.INGEST, video_id=video.id)
    session.add(t)
    session.commit()
    assert t.state == TaskState.PENDING and t.attempts == 0 and t.payload == {}
    assert GPU_KINDS | IO_KINDS == set(TaskKind) and not GPU_KINDS & IO_KINDS
    assert TaskKind.RENDER in GPU_KINDS and TaskKind.SELECT in IO_KINDS


def test_clip_default_state(session, video):
    m = Moment(video_id=video.id, start_s=0, end_s=20, score=7, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=20)
    session.add(c)
    session.commit()
    assert c.state == ClipState.ANALYZING
