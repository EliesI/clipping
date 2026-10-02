import pytest

from clipfactory.db.models import Clip, Moment
from clipfactory.montage.model import Montage
from clipfactory.montage.store import VersionConflict, clear_montage, get_montage, save_montage


def make_clip(session, video):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="T",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=30.0)
    session.add(c)
    session.flush()
    return c


M = Montage.model_validate({"trim": {"start": 0, "end": 30}, "style": {"template": "classic"}})


def test_save_then_read_and_versions(session, video):
    c = make_clip(session, video)
    assert get_montage(session, c.id) == (None, 0)
    assert save_montage(session, c.id, M, expected_version=0) == 1
    again = M.model_copy(update={"hook_keyword": "amour"})
    assert save_montage(session, c.id, again, expected_version=1) == 2
    montage, version = get_montage(session, c.id)
    assert version == 2 and montage.hook_keyword == "amour"


def test_stale_version_is_refused(session, video):
    c = make_clip(session, video)
    save_montage(session, c.id, M, expected_version=0)
    with pytest.raises(VersionConflict):
        save_montage(session, c.id, M, expected_version=0)


def test_clear_returns_to_automatic(session, video):
    c = make_clip(session, video)
    save_montage(session, c.id, M, expected_version=0)
    assert clear_montage(session, c.id, expected_version=1) == 2
    assert get_montage(session, c.id) == (None, 2)


def test_concurrent_first_creation_is_a_conflict(session, video, monkeypatch):
    c = make_clip(session, video)
    save_montage(session, c.id, M, expected_version=0)
    # Simule la course : la ligne existe déjà mais _write ne la voit pas.
    monkeypatch.setattr("clipfactory.montage.store._row", lambda s, clip_id, lock=False: None)
    with pytest.raises(VersionConflict):
        save_montage(session, c.id, M, expected_version=0)
    monkeypatch.undo()
    assert get_montage(session, c.id)[1] == 1
