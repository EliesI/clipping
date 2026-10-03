from pathlib import Path

import pytest

from clipfactory.db.models import TaskKind
from clipfactory.pipeline.transcribe import transcribe
from clipfactory.queue import enqueue
from clipfactory.storage import read_transcript, source_key

FIXTURE = Path("/app/data/fixtures/fr_short.mp4")
pytestmark = pytest.mark.gpu


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente (voir tâche 6, étape 5)")
def test_transcribe_french_fixture(session, video, data_dir, store):
    store.put_file(source_key(video.id), FIXTURE)
    transcribe(session, enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id))
    data = read_transcript(video.id)
    assert data["language"] == "fr" and video.language == "fr"
    assert len(data["words"]) > 50 and data["segments"]
    assert all(" '" not in x["w"] for x in data["words"])  # fragments recollés
