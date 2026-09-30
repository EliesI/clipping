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
