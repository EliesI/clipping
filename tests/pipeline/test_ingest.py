import shutil

import yt_dlp

import pytest

from clipfactory.db.models import TaskKind, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline import ingest as ingest_mod
from clipfactory.pipeline.ingest import ingest, is_permanent_download_error
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import source_key
from tests.helpers import make_test_video, put_test_video

pytestmark = pytest.mark.video


def run(session, video):
    ingest(session, enqueue(session, TaskKind.INGEST, video_id=video.id))


def local_video(session, profile, path):
    v = Video(source_path=str(path), profile_id=profile.id)
    session.add(v)
    session.commit()
    return v


def test_local_file_ingest(session, profile, data_dir, store):
    v = local_video(session, profile, make_test_video(data_dir / "inbox" / "talk.mp4"))
    run(session, v)
    assert store.exists(source_key(v.id))
    assert len(v.sha256) == 64 and (v.width, v.height, v.fps_str) == (320, 240, "25/1")
    assert v.title == "talk" and v.state == VideoState.PROCESSING and abs(v.duration_s - 2) < 0.1


def test_local_ingest_publishes_source_and_leaves_no_local_copy(session, profile, data_dir, store):
    v = local_video(session, profile, make_test_video(data_dir / "inbox" / "talk.mp4"))
    run(session, v)
    assert store.exists(source_key(v.id))
    assert not (data_dir / "inbox" / "talk.mp4").exists()            # inbox vidée après l'envoi
    assert not (data_dir / "videos").exists()                         # plus rien de durable dans data/
    assert list(get_settings().work_dir.iterdir()) == []              # dossier de travail supprimé
    assert v.sha256 and v.duration_s


def test_retry_after_upload_uses_stored_source(session, profile, data_dir, store, tmp_path):
    # première tentative : source envoyée, fichier de l'inbox supprimé, puis échec avant la validation en base
    v = local_video(session, profile, data_dir / "inbox" / "parti.mp4")
    put_test_video(source_key(v.id), tmp_path)
    run(session, v)
    assert v.state != "failed" and v.duration_s


def test_duplicate_removes_uploaded_source(session, profile, data_dir, store):
    # même fichier ingéré deux fois : la seconde vidéo est un doublon, sa source n'est pas gardée dans le stockage
    a = local_video(session, profile, make_test_video(data_dir / "inbox" / "a.mp4"))
    run(session, a)
    b = local_video(session, profile, make_test_video(data_dir / "inbox" / "a2.mp4"))
    run(session, b)
    assert b.state == "duplicate" and b.duplicate_of == a.id and not store.exists(source_key(b.id))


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


def test_duplicate_file_is_marked(session, profile, data_dir, store):
    src = make_test_video(data_dir / "inbox" / "a.mp4")
    shutil.copy(src, data_dir / "inbox" / "b.mp4")
    first = local_video(session, profile, src)
    run(session, first)
    second = local_video(session, profile, data_dir / "inbox" / "b.mp4")
    run(session, second)
    assert second.state == VideoState.DUPLICATE and second.duplicate_of == first.id and second.sha256 is None
    assert not store.exists(source_key(second.id))
    assert not (data_dir / "inbox" / "b.mp4").exists()               # inbox vidée aussi pour un doublon


def test_url_download(monkeypatch, session, video, data_dir, store):
    def fake_download(url, dest_dir):
        return make_test_video(dest_dir / "dl.mp4"), {"title": "Vegas", "channel": "Sara"}

    monkeypatch.setattr(ingest_mod, "download", fake_download)
    run(session, video)
    assert (video.title, video.channel) == ("Vegas", "Sara")
    assert store.exists(source_key(video.id))
    assert list(get_settings().work_dir.iterdir()) == []  # dossier de travail nettoyé


@pytest.mark.parametrize("msg,permanent", [
    ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", True),
    ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", True),
    ("ERROR: Unsupported URL: https://example.com", True),
    ("ERROR: [youtube] abc: This live event will begin in 2 hours", False),
    ("ERROR: unable to download video data: HTTP Error 503: Service Unavailable", False),
    ("ERROR: [youtube] abc: Sign in to confirm you're not a bot", False),
])
def test_download_error_classification(msg, permanent):
    assert is_permanent_download_error(msg) is permanent


def fake_dl(name="dl.mp4"):
    def _dl(url, dest_dir):
        # contenu mp4 sous un autre nom d'extension (ffmpeg sonde le contenu)
        return make_test_video(dest_dir / "tmp.mp4").rename(dest_dir / name), {"title": "T"}
    return _dl


@pytest.mark.parametrize("name", ["dl.webm", "dl.mkv"])
def test_url_download_other_container(monkeypatch, session, video, data_dir, store, name):
    monkeypatch.setattr(ingest_mod, "download", fake_dl(name))
    run(session, video)
    assert store.exists(source_key(video.id)) and video.width == 320


@pytest.mark.parametrize("name", ["dl.webm", "dl.mkv"])
def test_download_returns_real_file(monkeypatch, tmp_path, name):
    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download):
            (tmp_path / name).write_bytes(b"x")
            return {}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    path, _ = ingest_mod.download("u", tmp_path)
    assert path == tmp_path / name


def test_download_without_file_is_permanent(monkeypatch, tmp_path):
    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download): return {}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    with pytest.raises(PermanentError):
        ingest_mod.download("u", tmp_path)


def test_symlink_out_of_inbox_is_refused(session, profile, data_dir):
    target = make_test_video(data_dir / "elsewhere" / "x.mp4")
    link = data_dir / "inbox" / "link.mp4"
    link.parent.mkdir(parents=True)
    link.symlink_to(target)
    with pytest.raises(PermanentError, match="inbox"):
        run(session, local_video(session, profile, link))


def test_temp_dir_removed_when_download_raises(monkeypatch, session, video, data_dir, store):
    def boom(url, dest_dir):
        (dest_dir / "partial").write_bytes(b"x")
        raise yt_dlp.utils.DownloadError("ERROR: HTTP Error 503")

    monkeypatch.setattr(ingest_mod, "download", boom)
    with pytest.raises(yt_dlp.utils.DownloadError):
        run(session, video)
    assert list(get_settings().work_dir.iterdir()) == []
    assert not store.exists(source_key(video.id))


def test_permanent_download_error_becomes_permanent(monkeypatch, session, video, data_dir):
    def boom(url, dest_dir):
        raise yt_dlp.utils.DownloadError("ERROR: Private video")

    monkeypatch.setattr(ingest_mod, "download", boom)
    with pytest.raises(PermanentError):
        run(session, video)


def test_transient_download_error_propagates(monkeypatch, session, video, data_dir):
    def boom(url, dest_dir):
        raise yt_dlp.utils.DownloadError("ERROR: HTTP Error 503")

    monkeypatch.setattr(ingest_mod, "download", boom)
    with pytest.raises(yt_dlp.utils.DownloadError) as ei:
        run(session, video)
    assert not isinstance(ei.value, PermanentError)


def test_duplicate_on_url_path(monkeypatch, session, profile, video, data_dir, store):
    src = make_test_video(data_dir / "elsewhere" / "a.mp4")   # l'inbox est vidée après l'ingestion
    make_test_video(data_dir / "inbox" / "a.mp4")
    first = local_video(session, profile, data_dir / "inbox" / "a.mp4")
    run(session, first)

    def dl(url, dest_dir):
        return shutil.copy(src, dest_dir / "dl.mp4") and dest_dir / "dl.mp4", {"title": "T"}

    monkeypatch.setattr(ingest_mod, "download", dl)
    run(session, video)
    assert video.state == VideoState.DUPLICATE and video.duplicate_of == first.id
    assert not store.exists(source_key(video.id))


def test_retry_overwrites_existing_source(session, profile, data_dir, store):
    v = local_video(session, profile, make_test_video(data_dir / "inbox" / "a.mp4"))
    store.put_bytes(source_key(v.id), b"stale")
    run(session, v)
    assert v.width == 320 and len(v.sha256) == 64


def test_url_keeps_existing_title_when_info_has_none(monkeypatch, session, video, data_dir):
    video.title = "Mine"
    monkeypatch.setattr(ingest_mod, "download",
                        lambda u, d: (make_test_video(d / "dl.mp4"), {"title": None}))
    run(session, video)
    assert video.title == "Mine"


def test_failed_original_does_not_make_a_duplicate(session, profile, data_dir, store):
    src = make_test_video(data_dir / "inbox" / "a.mp4")
    shutil.copy(src, data_dir / "inbox" / "b.mp4")
    first = local_video(session, profile, src)
    run(session, first)
    first.state, first.error = VideoState.FAILED, "transcription impossible"
    session.commit()
    second = local_video(session, profile, data_dir / "inbox" / "b.mp4")
    run(session, second)
    session.commit()
    assert second.state == VideoState.PROCESSING and second.duplicate_of is None and len(second.sha256) == 64
    assert first.sha256 is None
    assert store.exists(source_key(second.id))
