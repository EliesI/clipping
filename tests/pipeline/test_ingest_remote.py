"""Téléchargement sur le PC en trois temps : calcul sans base, doublons et colonnes appliqués par le serveur."""
import shutil

import pytest

from clipfactory import credits
from clipfactory.db.models import AppUser, TaskKind, Video, VideoState
from clipfactory.pipeline import ingest as ingest_mod
from clipfactory.pipeline import ingest_remote as remote
from clipfactory.pipeline.steps import compute_job
from clipfactory.queue import enqueue
from clipfactory.storage import source_key
from tests.helpers import make_test_video

pytestmark = pytest.mark.video


@pytest.fixture
def fake_download(monkeypatch, tmp_path):
    src = make_test_video(tmp_path / "src.mp4")
    seen = {}

    def dl(url, dest_dir, section=None, **kw):
        seen["section"] = section
        return shutil.copy(src, dest_dir / "dl.mp4") and dest_dir / "dl.mp4", {"title": "Vegas", "uploader": "Sara"}

    monkeypatch.setattr(ingest_mod, "download", dl)
    return seen


def test_compute_needs_no_database(store, fake_download):
    out = compute_job("ingest_remote", {"video_id": 9, "url": "https://youtu.be/abc", "section": [10, 70]}, task_id=1)
    assert fake_download["section"] == (10, 70)
    assert (out["title"], out["channel"], out["width"], out["fps_str"]) == ("Vegas", "Sara", 320, "25/1")
    assert len(out["sha256"]) == 64 and store.exists(source_key(9))


def test_ingest_remote_fills_the_video(session, video, store, fake_download):
    video.url, video.range_start_s, video.range_end_s = "https://youtu.be/abc", 10.0, 70.0
    remote.ingest_remote(session, enqueue(session, TaskKind.INGEST_REMOTE, video_id=video.id))
    assert fake_download["section"] == (10.0, 70.0)
    assert (video.state, video.title, video.channel, video.fps_str) == (VideoState.PROCESSING, "Vegas", "Sara", "25/1")
    assert abs(video.duration_s - 2) < 0.1 and store.exists(source_key(video.id))


def test_duplicate_is_refunded_and_its_source_removed(session, profile, store, fake_download):
    u = AppUser(email="d@ex.fr", password_hash="x", username="d")
    session.add(u)
    session.flush()
    credits.grant_pack(session, u.id, credits.Quota(clips=20), "cs_d")
    first, second = (Video(profile_id=profile.id, owner_id=u.id, url="https://youtu.be/abc") for _ in range(2))
    session.add_all([first, second])
    session.flush()
    second.credits_reserved = 1
    credits.reserve(session, u, second, 1)
    remote.ingest_remote(session, enqueue(session, TaskKind.INGEST_REMOTE, video_id=first.id))
    remote.ingest_remote(session, enqueue(session, TaskKind.INGEST_REMOTE, video_id=second.id))
    assert second.state == VideoState.DUPLICATE and second.duplicate_of == first.id
    assert not store.exists(source_key(second.id)) and credits.balance(session, u.id) == (0, 20)
