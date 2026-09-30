from pathlib import Path

import pytest

from clipfactory.media import read_frames
from clipfactory.pipeline.analyze.detect import Detector

FIXTURE = Path("/app/data/fixtures/vlog_pullup.mp4")
pytestmark = pytest.mark.gpu


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente (voir tâche 13, étape 5)")
def test_detects_two_people_in_conversation(tmp_path):
    frames = read_frames(FIXTURE, 1.0, 2.0, 640, 360)
    dets = Detector(Path("/app/data/models")).detect(frames)
    assert len(dets) == len(frames)
    assert sum(len(d["persons"]) >= 2 for d in dets) > 0.8 * len(dets)
    assert sum(len(d["faces"]) >= 1 for d in dets) > 0.8 * len(dets)
    assert all(0 <= v <= 1 for d in dets for f in d["faces"] for v in f[:2])
