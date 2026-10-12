"""Bout en bout GPU en mode distant (spec D2 §7) : les étapes io tournent comme d'habitude ; les étapes GPU passent
par l'API des workers (en processus) et sont calculées sans base, comme sur le PC ou RunPod."""
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.api.workers import get_sf
from clipfactory.config import sync_to_db
from clipfactory.db.models import (GPU_KINDS, BrainCall, Clip, ClipState, Moment, Profile, Task, TaskKind, TaskState,
                                   UsageCost, Video, VideoState)
from clipfactory.media import probe
from clipfactory.pipeline import metadata as metadata_mod
from clipfactory.pipeline import select as select_mod
from clipfactory.pipeline.registry import handlers_for
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import qa_key, render_key
from clipfactory.workers.remote import ApiClient, process_remote
from clipfactory.workers.run import process_one
from tests.e2e.test_pipeline_gpu import FIXTURE, MODELS, TranscriptAwareBrain

TOKEN = "e2e-distant-" + "x" * 32


@pytest.fixture
def api(sf, monkeypatch):
    """API des workers en processus ; le code du worker distant ne peut pas ouvrir la base."""
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", TOKEN)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    from clipfactory.db import session as db_session

    def refuse():
        raise AssertionError("le worker GPU distant a voulu ouvrir la base")

    monkeypatch.setattr(db_session, "get_engine", refuse)
    yield ApiClient(TestClient(app, headers={"Authorization": f"Bearer {TOKEN}", "X-Worker-Name": "pc-e2e"}))
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_preanalyze_through_the_api_without_database(sf, store, profile, api, monkeypatch):
    """Pré-analyse d'un envoi (détection simulée) : calculée sans base, appliquée par le serveur."""
    from clipfactory import credits
    from clipfactory.db.models import AppUser
    from clipfactory.moments.detect import Detection
    from clipfactory.moments.propose import Proposal
    from clipfactory.pipeline import preanalyze as pre
    from clipfactory.storage import source_key

    seen = {}

    def fake_detect(source, cache, cfg, **kw):
        seen.update(kw, kind=source.kind)
        return Detection(600, [Proposal(40, 70, 7.5, "Il hurle", "cri", ["son +12 LU"], prechecked=True)],
                         brain_eur=0.01, input_tokens=500, output_tokens=50)

    monkeypatch.setattr(pre, "detect", fake_detect)
    upload = "uploads/1/" + "b" * 32 + ".mp4"
    with sf() as s:
        u = AppUser(email="d@ex.fr", password_hash="x", username="d")
        s.add(u)
        s.flush()
        credits.grant_pack(s, u.id, credits.Quota(minutes=20), "cs_d")
        v = Video(profile_id=profile.id, owner_id=u.id, source_path=upload, title="Envoi",
                  state=VideoState.PREANALYZING, duration_s=600, minutes_reserved=10, preanalysis_s=600)
        s.add(v)
        s.flush()
        credits.reserve(s, u, v, 10, credits.MINUTES)                # 600 s analysées : 10 minutes
        tid = enqueue(s, TaskKind.PREANALYZE, video_id=v.id).id
        s.commit()
        video_id = v.id
    store.put_bytes(upload, b"video")
    store.put_bytes(upload + ".json", b"{}")

    assert process_remote(api, beat_s=5) is True
    assert seen == {"window": None, "kind": "file", "title": "Envoi"}
    with sf() as s:
        task = s.get(Task, tid)
        assert task.state == TaskState.DONE, task.error
        v = s.get(Video, video_id)
        assert v.state == VideoState.CHOOSING
        assert credits.balance(s, v.owner_id, credits.MINUTES) == (0, 10)   # moments trouvés : minutes gardées
        m = s.query(Moment).filter_by(video_id=video_id).one()
        assert (m.start_s, m.end_s, m.prechecked, m.proposal) == (40, 70, True, True)
        assert m.sources == [{"detail": "son +12 LU"}]
        assert s.query(BrainCall).filter_by(task_id=tid).one().input_tokens == 500
        assert v.source_path == source_key(video_id)
    assert store.exists(source_key(video_id))
    assert not store.exists(upload) and not store.exists(upload + ".json")   # envoi temporaire retiré


@pytest.mark.gpu
@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente")
@pytest.mark.timeout(1800)
def test_full_pipeline_with_a_remote_gpu_worker(sf, data_dir, store, monkeypatch, tmp_path):
    monkeypatch.setenv("CF_ELEVENLABS_KEY", "")                         # Whisper : pas d'appel Scribe
    get_settings.cache_clear()
    brain = TranscriptAwareBrain()
    monkeypatch.setattr(select_mod, "get_brain", lambda settings, stage=None: brain)
    monkeypatch.setattr(metadata_mod, "get_brain", lambda settings, stage=None: brain)
    if MODELS.is_dir():
        (data_dir / "models").symlink_to(MODELS)
    (data_dir / "inbox").mkdir(parents=True)
    shutil.copy(FIXTURE, data_dir / "inbox" / "fr_short.mp4")
    with sf() as s:
        sync_to_db(s, Path("/app/config"))
        profile = s.query(Profile).filter_by(name="default").one()
        video = Video(source_path=str(data_dir / "inbox" / "fr_short.mp4"), profile_id=profile.id)
        s.add(video)
        s.flush()
        enqueue(s, TaskKind.INGEST, video_id=video.id)
        s.commit()
        video_id = brain.video_id = video.id

    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", TOKEN)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    from clipfactory.db import session as db_session

    def refuse():
        raise AssertionError("le worker GPU distant a voulu ouvrir la base")

    monkeypatch.setattr(db_session, "get_engine", refuse)
    api = ApiClient(TestClient(app, headers={"Authorization": f"Bearer {TOKEN}", "X-Worker-Name": "pc-e2e"}))
    io = handlers_for("io")
    t0 = time.monotonic()
    try:
        while process_one(sf, set(io), io, lease_s=600) or process_remote(api, beat_s=5):
            pass
    finally:
        app.dependency_overrides.clear()
    print(f"pipeline distant complet en {time.monotonic() - t0:.0f} s")

    with sf() as s:
        clip_ids = [c.id for c in s.query(Clip).filter_by(video_id=video_id)]
        for task in s.query(Task).filter((Task.video_id == video_id) | Task.clip_id.in_(clip_ids)).order_by(Task.id):
            print(f"  {task.kind:<10} {task.state:<8} {(task.duration_ms or 0) / 1000:6.1f} s")
        video = s.get(Video, video_id)
        assert video.state == VideoState.DONE, video.error
        clips = s.query(Clip).filter_by(video_id=video_id).all()
        assert any(c.state == ClipState.TO_REVIEW for c in clips), [c.qa_report for c in clips]
        for clip in clips:
            store.get_file(render_key(video_id, clip.id, "classic"), tmp_path / f"{clip.id}.mp4")
            assert (probe(tmp_path / f"{clip.id}.mp4").width, probe(tmp_path / f"{clip.id}.mp4").height) == \
                (1080, 1920)
            assert store.exists(qa_key(video_id, clip.id))
        gpu_rows = s.query(UsageCost).filter(UsageCost.kind.in_([k.value for k in GPU_KINDS])).all()
        assert gpu_rows and {r.worker for r in gpu_rows} == {"local"}
        assert video.language                                          # appliqué côté serveur
    assert list(get_settings().work_dir.iterdir()) == []
