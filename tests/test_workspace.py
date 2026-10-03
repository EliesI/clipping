import os

import pytest

from clipfactory import blobstore, workspace
from clipfactory.errors import LowDisk
from clipfactory.settings import get_settings


class T:
    id = 42


def test_workdir_removed_even_on_error(store):
    with pytest.raises(RuntimeError):
        with workspace.workspace(T()) as ws:
            (ws.path("x.mp4")).write_bytes(b"partiel")
            raise RuntimeError("boom")
    assert list(get_settings().work_dir.iterdir()) == []


def test_small_files_go_to_workdir(store):
    store.put_bytes("videos/1/transcript.json", b"{}")
    with workspace.workspace(T()) as ws:
        p = ws.fetch("videos/1/transcript.json")
        assert p.read_bytes() == b"{}" and p.is_relative_to(ws.dir)
    assert not get_settings().cache_dir.exists() or list(get_settings().cache_dir.iterdir()) == []


def test_missing_key_raises_not_found(store):
    with workspace.workspace(T()) as ws, pytest.raises(blobstore.StorageNotFound):
        ws.fetch("videos/1/absent.mp4")


def test_big_files_are_cached_and_refreshed(store, monkeypatch):
    monkeypatch.setattr(workspace, "CACHE_MIN_BYTES", 4)
    calls = []
    real = blobstore.get_file
    monkeypatch.setattr(blobstore, "get_file", lambda k, d: (calls.append(k), real(k, d)))
    store.put_bytes("videos/1/source.mp4", b"version-1")
    for _ in range(2):
        with workspace.workspace(T()) as ws:
            p = ws.fetch("videos/1/source.mp4")
            assert p.read_bytes() == b"version-1" and p.is_relative_to(get_settings().cache_dir)
    assert calls == ["videos/1/source.mp4"]                               # téléchargé une seule fois
    store.put_bytes("videos/1/source.mp4", b"version-2")                  # nouvel etag : nouvelle copie
    with workspace.workspace(T()) as ws:
        assert ws.fetch("videos/1/source.mp4").read_bytes() == b"version-2"
    assert len(calls) == 2


def test_eviction_spares_files_in_use(store, monkeypatch):
    monkeypatch.setattr(workspace, "CACHE_MIN_BYTES", 4)
    monkeypatch.setenv("CF_CACHE_MAX_GB", str(15 / 1024**3))             # 15 octets : un seul fichier tient
    get_settings.cache_clear()
    store.put_bytes("videos/1/source.mp4", b"A" * 10)
    store.put_bytes("videos/2/source.mp4", b"B" * 10)
    with workspace.workspace(T()) as ws:
        a = ws.fetch("videos/1/source.mp4")
    with workspace.workspace(T()) as ws:
        b = ws.fetch("videos/2/source.mp4")
        assert not a.exists() and b.exists()                              # A libre : évincé ; B en cours : gardé
        with workspace.workspace(T()) as ws2:
            a2 = ws2.fetch("videos/1/source.mp4")
            assert a2.exists() and b.exists()                             # B utilisé par l'autre tâche : épargné


def test_low_disk_postpones_task(store, monkeypatch):
    monkeypatch.setenv("CF_MIN_FREE_GB", "1000000")
    get_settings.cache_clear()
    with pytest.raises(LowDisk) as e:
        with workspace.workspace(T()):
            pass
    assert "espace disque insuffisant" in str(e.value)


def test_publish_sends_file(store):
    with workspace.workspace(T()) as ws:
        out = ws.path("classic.mp4")
        out.write_bytes(b"rendu")
        ws.publish(out, "videos/1/clips/2/renders/classic.mp4")
    assert store.get_bytes("videos/1/clips/2/renders/classic.mp4") == b"rendu"


def test_evict_tolerates_file_removed_meanwhile(tmp_path, monkeypatch):
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"x" * 10)
    b.write_bytes(b"y" * 10)
    real = workspace._cache_files
    monkeypatch.setattr(workspace, "_cache_files", lambda c: (lambda fs: (a.unlink(), fs)[1])(real(c)))
    workspace.evict(tmp_path, 5)
    assert not b.exists()
