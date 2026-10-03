import pytest

from clipfactory.settings import get_settings
from clipfactory.storage import atomic_path


@pytest.fixture(autouse=True)
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_atomic_path_leaves_nothing_on_error(data_dir):
    dest = data_dir / "c.mp4"
    with pytest.raises(RuntimeError):
        with atomic_path(dest) as tmp:
            assert tmp.suffix == ".mp4"  # ffmpeg déduit le format du suffixe
            tmp.write_bytes(b"partial")
            raise RuntimeError("boom")
    assert not dest.exists()
    assert list(data_dir.iterdir()) == []


from clipfactory import storage


def test_keys():
    assert storage.source_key(3) == "videos/3/source.mp4"
    assert storage.transcript_key(3) == "videos/3/transcript.json"
    assert storage.speakers_key(3) == "videos/3/speakers.npy"
    assert storage.video_prefix(3) == "videos/3/"
    assert storage.clip_prefix(3, 13) == "videos/3/clips/13/"
    assert storage.plan_key(3, 13) == "videos/3/clips/13/plan.json"
    assert storage.render_key(3, 13, "classic") == "videos/3/clips/13/renders/classic.mp4"
    assert storage.subs_key(3, 13, "classic") == "videos/3/clips/13/subs-classic.ass"
    assert storage.qa_key(3, 13) == "videos/3/clips/13/qa.png"
    assert storage.thumb_key(3, 13) == "videos/3/clips/13/thumb.jpg"
    assert storage.debug_key(3, 13, "classic") == "videos/3/clips/13/debug-classic.mp4"
    assert storage.assets_prefix(3, 13) == "videos/3/clips/13/assets/"
    assert storage.asset_key(3, 13, "a.png") == "videos/3/clips/13/assets/a.png"


def test_read_transcript_follows_object_changes(store):
    storage.put_json(storage.transcript_key(5), '{"words": [1]}')
    assert storage.read_transcript(5) == {"words": [1]}
    storage.put_json(storage.transcript_key(5), '{"words": [2]}')
    assert storage.read_transcript(5) == {"words": [2]}          # cache invalidé par l'etag


def test_read_plan(store):
    class C:
        plan_path = None
    assert storage.read_plan(C()) is None


def test_upload_keys():
    assert storage.upload_key(7, "a" * 32 + ".mkv") == f"uploads/7/{'a' * 32}.mkv"
    assert storage.upload_meta_key("uploads/7/x.mp4") == "uploads/7/x.mp4.json"
    assert storage.is_upload_key("uploads/7/x.mp4") and not storage.is_upload_key("/app/data/inbox/x.mp4")
    assert not storage.is_upload_key(None)
    assert storage.UPLOAD_ID_RE.match("0123456789abcdef0123456789abcdef.webm")
    assert not storage.UPLOAD_ID_RE.match("../../videos/1/source.mp4")
    assert not storage.UPLOAD_ID_RE.match("0123456789abcdef0123456789abcdef.exe")
