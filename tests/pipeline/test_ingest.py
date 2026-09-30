import shutil

import pytest

from clipfactory.db.models import TaskKind, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline import ingest as ingest_mod
from clipfactory.pipeline.ingest import ingest, is_permanent_download_error
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import make_test_video


def run(session, video):
    ingest(session, enqueue(session, TaskKind.INGEST, video_id=video.id))


def local_video(session, profile, path):
    v = Video(source_path=str(path), profile_id=profile.id)
    session.add(v)
    session.commit()
    return v


def test_local_file_ingest(session, profile, data_dir):
    v = local_video(session, profile, make_test_video(data_dir / "inbox" / "talk.mp4"))
    run(session, v)
    assert (video_dir(v.id) / "source.mp4").exists()
    assert len(v.sha256) == 64 and (v.width, v.height, v.fps_str) == (320, 240, "25/1")
    assert v.title == "talk" and v.state == VideoState.PROCESSING and abs(v.duration_s - 2) < 0.1


def test_file_outside_inbox_is_refused(session, profile, data_dir):
    v = local_video(session, profile, make_test_video(data_dir / "elsewhere" / "x.mp4"))
    with pytest.raises(PermanentError, match="inbox"):
        run(session, v)


def test_unreadable_file_is_permanent(session, profile, data_dir):
    bad = data_dir / "inbox" / "bad.mp4"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"nope")
    with pytest.raises(PermanentError, match="illisible"):
        run(session, local_video(session, profile, bad))


def test_duplicate_file_is_marked(session, profile, data_dir):
    src = make_test_video(data_dir / "inbox" / "a.mp4")
    shutil.copy(src, data_dir / "inbox" / "b.mp4")
    first = local_video(session, profile, src)
    run(session, first)
    second = local_video(session, profile, data_dir / "inbox" / "b.mp4")
    run(session, second)
    assert second.state == VideoState.DUPLICATE and second.duplicate_of == first.id and second.sha256 is None
    assert not (video_dir(second.id) / "source.mp4").exists()


def test_url_download(monkeypatch, session, video, data_dir):
    def fake_download(url, dest_dir):
        return make_test_video(dest_dir / "dl.mp4"), {"title": "Vegas", "channel": "Sara"}

    monkeypatch.setattr(ingest_mod, "download", fake_download)
    run(session, video)
    assert (video.title, video.channel) == ("Vegas", "Sara")
    assert [p.name for p in video_dir(video.id).iterdir()] == ["source.mp4"]  # dossier temporaire nettoyé


@pytest.mark.parametrize("msg,permanent", [
    ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", True),
    ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", True),
    ("ERROR: Unsupported URL: https://example.com", True),
    ("ERROR: unable to download video data: HTTP Error 503: Service Unavailable", False),
    ("ERROR: [youtube] abc: Sign in to confirm you're not a bot", False),
])
def test_download_error_classification(msg, permanent):
    assert is_permanent_download_error(msg) is permanent
