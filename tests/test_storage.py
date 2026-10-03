import pytest

from clipfactory.settings import get_settings
from clipfactory.storage import atomic_path, atomic_write_text, clip_dir, video_dir


@pytest.fixture(autouse=True)
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_paths(data_dir):
    assert video_dir(7) == data_dir / "videos" / "7"
    assert clip_dir(7, 3) == data_dir / "videos" / "7" / "clips" / "3"


def test_atomic_write_replaces_on_success(data_dir):
    dest = data_dir / "a" / "b.json"
    atomic_write_text(dest, "one")
    atomic_write_text(dest, "two")
    assert dest.read_text() == "two"
    assert [p.name for p in dest.parent.iterdir()] == ["b.json"]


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
