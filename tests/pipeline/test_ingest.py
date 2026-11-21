import shutil

import yt_dlp

import pytest

from clipfactory import credits
from clipfactory.db.models import AppUser, TaskKind, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline import ingest as ingest_mod
from clipfactory.pipeline.ingest import ingest, is_permanent_download_error
from clipfactory.media import probe
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import source_key, upload_key, upload_meta_key
from tests.helpers import make_disguised_video, make_test_video, put_test_video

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
    def fake_download(url, dest_dir, section=None, **kw):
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
    def _dl(url, dest_dir, section=None, **kw):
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
    def boom(url, dest_dir, section=None, **kw):
        (dest_dir / "partial").write_bytes(b"x")
        raise yt_dlp.utils.DownloadError("ERROR: HTTP Error 503")

    monkeypatch.setattr(ingest_mod, "download", boom)
    with pytest.raises(yt_dlp.utils.DownloadError):
        run(session, video)
    assert list(get_settings().work_dir.iterdir()) == []
    assert not store.exists(source_key(video.id))


def test_permanent_download_error_becomes_permanent(monkeypatch, session, video, data_dir):
    def boom(url, dest_dir, section=None, **kw):
        raise yt_dlp.utils.DownloadError("ERROR: Private video")

    monkeypatch.setattr(ingest_mod, "download", boom)
    with pytest.raises(PermanentError):
        run(session, video)


def test_transient_download_error_propagates(monkeypatch, session, video, data_dir):
    def boom(url, dest_dir, section=None, **kw):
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

    def dl(url, dest_dir, section=None, **kw):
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
                        lambda u, d, s=None, **kw: (make_test_video(d / "dl.mp4"), {"title": None}))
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


def owner(session, name="moi"):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name)
    session.add(u)
    session.flush()
    return u


def paid_video(session, profile, user, **fields):
    """Vidéo payée 1 clip (vidéo courte ou plage) ; durée payée : la plage, sinon la durée maximale d'un clip."""
    v = Video(profile_id=profile.id, owner_id=user.id, credits_reserved=1, **fields)
    session.add(v)
    session.flush()
    if sum(credits.balance(session, user.id)) < 1:           # compte sans clips : un pack juste suffisant
        credits.grant_pack(session, user.id, credits.Quota(clips=1), f"cs_{user.id}_{v.id}")
    credits.reserve(session, user, v, 1)
    session.commit()
    return v


def test_download_asks_only_for_the_range(monkeypatch, tmp_path):
    seen = {}

    class FakeYDL:
        def __init__(self, opts):
            seen.clear()
            seen.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            out = make_test_video(tmp_path / "dl.mp4")
            return {"requested_downloads": [{"filepath": str(out)}], "title": "t"}

    monkeypatch.setattr(ingest_mod.yt_dlp, "YoutubeDL", FakeYDL)
    ingest_mod.download("https://x.y/v", tmp_path, (10.0, 70.0))
    ranges = list(seen["download_ranges"]({"duration": 100.0}, None))
    assert ranges[0]["start_time"] == 10.0 and ranges[0]["end_time"] == 70.0
    ingest_mod.download("https://x.y/v", tmp_path)
    assert "download_ranges" not in seen
    assert seen["allowed_extractors"] == ["default", "-generic"]


def test_generic_links_are_refused_without_fetching(tmp_path):
    # extracteur générique exclu : une adresse interne n'est jamais lue par le serveur (pas de réseau ici)
    with pytest.raises(yt_dlp.utils.DownloadError, match="(?i)unsupported url|no suitable extractor"):
        ingest_mod.download("http://minio:9000/clipy-test/x.mp4", tmp_path)


def test_url_ingest_passes_the_range(monkeypatch, session, profile, data_dir, store):
    calls = []

    def fake_download(url, dest_dir, section=None, **kw):
        calls.append(section)
        return make_test_video(dest_dir / "dl.mp4"), {"title": "Vegas"}

    monkeypatch.setattr(ingest_mod, "download", fake_download)
    v = Video(url="https://x.y/v", profile_id=profile.id, range_start_s=10.0, range_end_s=70.0)
    session.add(v)
    session.commit()
    run(session, v)
    assert calls == [(10.0, 70.0)] and store.exists(source_key(v.id))


def test_uploaded_file_is_cut_to_the_range(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    key = upload_key(u.id, "a" * 32 + ".mp4")
    put_test_video(key, tmp_path, seconds=30, gop=25)
    store.put_bytes(upload_meta_key(key), b'{"filename": "talk.mp4", "duration_s": 30}')
    v = paid_video(session, profile, u, source_path=key, range_start_s=5.0, range_end_s=20.0, title="talk")
    run(session, v)
    assert abs(v.duration_s - 15) < 1.1 and v.state != VideoState.FAILED
    assert store.exists(source_key(v.id))
    assert not store.exists(key) and not store.exists(upload_meta_key(key))    # envoi supprimé après l'ingestion


def test_uploaded_mkv_without_range_becomes_mp4_source(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    key = upload_key(u.id, "b" * 32 + ".mkv")
    put_test_video(key, tmp_path, seconds=3)
    v = paid_video(session, profile, u, source_path=key)
    run(session, v)
    local = tmp_path / "check.mp4"
    store.get_file(source_key(v.id), local)
    assert abs(probe(local).duration - 3) < 0.2


def test_unreadable_upload_is_permanent(session, profile, data_dir, store):
    u = owner(session)
    key = upload_key(u.id, "c" * 32 + ".mp4")
    store.put_bytes(key, b"pas une video")
    with pytest.raises(PermanentError, match="illisible"):
        run(session, paid_video(session, profile, u, source_path=key))


def test_missing_upload_is_permanent(session, profile, data_dir, store):
    u = owner(session)
    v = paid_video(session, profile, u, source_path=upload_key(u.id, "d" * 32 + ".mp4"))
    with pytest.raises(PermanentError, match="introuvable"):
        run(session, v)


def test_duplicate_of_same_account_is_refunded(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    credits.grant_pack(session, u.id, credits.Quota(clips=10), "cs_1")
    session.commit()
    local = make_test_video(tmp_path / "same.mp4", seconds=3)
    k1, k2 = upload_key(u.id, "e" * 32 + ".mp4"), upload_key(u.id, "f" * 32 + ".mp4")
    store.put_file(k1, local)
    store.put_file(k2, local)
    a = paid_video(session, profile, u, source_path=k1)
    run(session, a)
    b = paid_video(session, profile, u, source_path=k2)
    run(session, b)
    assert b.state == VideoState.DUPLICATE and b.duplicate_of == a.id
    assert credits.balance(session, u.id) == (0, 9)                             # 10 − 1 − 1 + 1 rendu
    assert not store.exists(k2) and not store.exists(source_key(b.id))


def test_same_file_from_another_account_is_not_a_duplicate(session, profile, data_dir, store, tmp_path):
    u1, u2 = owner(session, "un"), owner(session, "deux")
    credits.grant_pack(session, u1.id, credits.Quota(clips=5), "cs_1")
    credits.grant_pack(session, u2.id, credits.Quota(clips=5), "cs_2")
    session.commit()
    local = make_test_video(tmp_path / "same.mp4", seconds=3)
    k1, k2 = upload_key(u1.id, "1" * 32 + ".mp4"), upload_key(u2.id, "2" * 32 + ".mp4")
    store.put_file(k1, local)
    store.put_file(k2, local)
    a = paid_video(session, profile, u1, source_path=k1)
    run(session, a)
    b = paid_video(session, profile, u2, source_path=k2)
    run(session, b)
    assert b.state != VideoState.DUPLICATE and b.sha256 == a.sha256
    assert credits.balance(session, u2.id) == (0, 4)


def test_uploaded_file_is_cut_to_what_was_paid(session, profile, data_dir, store, tmp_path):
    # durée annoncée mensongère : une vidéo montée directement avec 1 clip réservé n'est traitée que sur 2 min 30
    u = owner(session)
    key = upload_key(u.id, "3" * 32 + ".mkv")
    put_test_video(key, tmp_path, seconds=200, size="96x64", fps=10, gop=10)
    v = paid_video(session, profile, u, source_path=key)
    run(session, v)
    assert 149 <= v.duration_s <= 151.5


def test_uploaded_range_is_cut_from_its_start(session, profile, data_dir, store, tmp_path):
    u = owner(session)
    key = upload_key(u.id, "4" * 32 + ".mp4")
    put_test_video(key, tmp_path, seconds=100, size="96x64", fps=10, gop=10)
    v = paid_video(session, profile, u, source_path=key, range_start_s=20.0, range_end_s=95.0)
    run(session, v)
    assert 74 <= v.duration_s <= 76.5                                           # la plage payée : 75 s


@pytest.mark.parametrize("source", ["upload", "url"])
def test_source_longer_than_paid_is_permanent(monkeypatch, session, profile, data_dir, store, tmp_path, source):
    u = owner(session)
    long = make_test_video(tmp_path / "long.mp4", seconds=220, size="96x64", fps=10)   # > 150 s payées + 60 s
    if source == "upload":
        key = upload_key(u.id, "5" * 32 + ".mp4")
        store.put_file(key, long)
        monkeypatch.setattr(ingest_mod, "cut", lambda src, dest, start, max_s: shutil.copy(src, dest))
        v = paid_video(session, profile, u, source_path=key)
    else:
        monkeypatch.setattr(ingest_mod, "download", lambda url, dest_dir, section=None, **kw: (long, {"title": "t"}))
        v = paid_video(session, profile, u, url="https://x.y/v")
    with pytest.raises(PermanentError, match="dépasse"):
        run(session, v)


@pytest.mark.parametrize("kind", ["hls", "flv"])
def test_upload_outside_allowed_formats_is_permanent(session, profile, data_dir, store, tmp_path, kind):
    u = owner(session)
    key = upload_key(u.id, "6" * 32 + ".mp4")
    store.put_file(key, make_disguised_video(tmp_path / "faux.mp4", kind))
    with pytest.raises(PermanentError, match="illisible"):
        run(session, paid_video(session, profile, u, source_path=key))


def test_faststart_moves_index_to_the_front(tmp_path):
    from clipfactory.pipeline.ingest import faststart, moov_first
    src = make_test_video(tmp_path / "dl.mp4")              # ffmpeg par défaut : index (moov) en fin de fichier
    assert not moov_first(src)
    out = faststart(src, tmp_path / "fs.mp4")
    assert out != src and moov_first(out)
    assert faststart(out, tmp_path / "again.mp4") == out     # déjà au début : pas de recopie


def test_twitch_vod_passage_skips_ytdlp_ranges(monkeypatch, tmp_path):
    from contextlib import ExitStack

    from clipfactory.workspace import Workspace
    calls = []

    def fake_section(url, dest_dir, section, **kw):
        calls.append(section)
        return tmp_path / "dl.mp4", {"title": "rediff"}

    monkeypatch.setattr(ingest_mod, "twitch_section", fake_section)
    monkeypatch.setattr(ingest_mod, "faststart", lambda path, dest: path)
    monkeypatch.setattr(ingest_mod, "download", lambda *a, **kw: pytest.fail("yt-dlp lit les rediffs en temps réel"))
    ws = Workspace(tmp_path, ExitStack())
    path, info = ingest_mod.fetch_url("https://www.twitch.tv/videos/2893566610", ws, (4244.0, 4370.3))
    assert calls == [(4244.0, 4370.3)] and info["title"] == "rediff"
