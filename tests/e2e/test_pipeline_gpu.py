"""Bout en bout, dans un seul processus : ingest → … → qa sur un extrait réel, avec un cerveau simulé
qui choisit un moment d'après la transcription (CF_E2E_REAL_BRAIN=1 pour utiliser le vrai cerveau)."""
import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from clipfactory.config import sync_to_db
from clipfactory.db.models import Clip, ClipMetadata, ClipState, Profile, Task, TaskKind, Video, VideoState
from clipfactory.media import probe
from clipfactory.pipeline import metadata as metadata_mod
from clipfactory.pipeline import select as select_mod
from clipfactory.pipeline.registry import handlers_for
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import qa_key, read_transcript, render_key
from clipfactory.workers.run import process_one
from tests.helpers import FakeBrain

FIXTURE = Path("/app/data/fixtures/fr_short.mp4")
MODELS = Path("/app/data/models")
pytestmark = [pytest.mark.gpu, pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente")]


class TranscriptAwareBrain(FakeBrain):
    """Choisit, dans les mots horodatés de la transcription, un passage de 22 s au moins qui finit sur une
    phrase ; renvoie des métadonnées minimales pour chaque clip demandé."""

    def __init__(self):
        super().__init__([])
        self.video_id = None   # renseigné une fois la vidéo créée

    def complete_json(self, prompt, schema):
        from clipfactory.brain.base import BrainResult

        self.prompts.append(prompt)
        if "clip_id" in json.dumps(schema):
            ids = [int(i) for i in re.findall(r'"clip_id": (\d+)', prompt)]
            data = {"clips": [{"clip_id": i, **{p: {"title": "Titre", "description": "Légende", "hashtags": ["#ia"]}
                                                 for p in ("tiktok", "youtube", "instagram")}} for i in ids]}
        else:
            transcript = read_transcript(self.video_id)
            words = transcript["words"]
            start = words[0]["s"]
            # fin de phrase ponctuée, sinon fin d'un segment Whisper (la transcription de l'extrait n'est pas toujours
            # ponctuée) ; jamais la dernière seconde : l'extrait se termine au milieu d'un mot
            limit = words[-1]["e"] - 1.0
            sentence_ends = [w["e"] for w in words if 22 <= w["e"] - start and w["e"] <= limit
                             and w["w"].strip()[-1:] in ".?!" and not w["w"].strip().endswith(("...", "…"))]
            segment_ends = [seg["end"] for seg in transcript["segments"]
                            if 22 <= seg["end"] - start and seg["end"] <= limit]
            if not sentence_ends + segment_ends:
                raise AssertionError(f"aucune fin de phrase ni de segment entre 22 s et {limit:.1f} s")
            end = (sentence_ends or segment_ends)[0]
            print(f"moment simulé : {start:.2f}-{end:.2f} s")
            data = {"moments": [{"start": start, "end": end, "score": 9, "hook": "h", "reason": "r",
                                 "title_idea": "Arrête de structurer tes prompts", "flags": []}]}
        return BrainResult(data=data, model=self.model, duration_ms=1)


@pytest.mark.timeout(1800)
def test_full_pipeline(sf, data_dir, store, monkeypatch, tmp_path):
    brain = None
    if os.environ.get("CF_E2E_REAL_BRAIN") != "1":
        brain = TranscriptAwareBrain()
        monkeypatch.setattr(select_mod, "get_brain", lambda settings, stage=None: brain)
        monkeypatch.setattr(metadata_mod, "get_brain", lambda settings, stage=None: brain)
    if MODELS.is_dir():  # modèles de détection déjà téléchargés : pas de réseau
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
        video_id = video.id
        if brain is not None:
            brain.video_id = video_id
    handlers = {**handlers_for("io"), **handlers_for("gpu")}
    t0 = time.monotonic()
    while process_one(sf, set(handlers), handlers, lease_s=600):
        pass
    print(f"pipeline complet en {time.monotonic() - t0:.0f} s")
    with sf() as s:
        clip_ids = [c.id for c in s.query(Clip).filter_by(video_id=video_id)]
        for task in s.query(Task).filter((Task.video_id == video_id) | Task.clip_id.in_(clip_ids)).order_by(Task.id):
            print(f"  {task.kind:<10} {task.state:<8} {(task.duration_ms or 0) / 1000:6.1f} s")
        video = s.get(Video, video_id)
        assert video.state == VideoState.DONE, video.error
        clips = s.query(Clip).filter_by(video_id=video_id).all()
        assert clips
        assert any(c.state == ClipState.TO_REVIEW for c in clips), [c.qa_report for c in clips]  # critère 1
        for clip in clips:
            assert clip.state in (ClipState.TO_REVIEW, ClipState.AUTO_REJECTED), clip.qa_report
            assert clip.plan_path and store.exists(clip.plan_path)
            store.get_file(render_key(video_id, clip.id, "classic"), tmp_path / f"{clip.id}.mp4")
            info = probe(tmp_path / f"{clip.id}.mp4")
            assert (info.width, info.height) == (1080, 1920)
            assert store.exists(qa_key(video_id, clip.id))
            assert s.query(ClipMetadata).filter_by(clip_id=clip.id).count() == 3
            assert clip.qa_report["checks"]["cut_start"] and clip.qa_report["checks"]["cut_end"], clip.qa_report
    assert not (data_dir / "videos").exists()                             # rien de durable hors du stockage
    assert not (data_dir / "inbox" / "fr_short.mp4").exists()
    assert list(get_settings().work_dir.iterdir()) == []
