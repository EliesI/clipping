"""Pilotage : événements des clips (prêt, lu, téléchargé, retouché)."""
from clipfactory.db.models import Clip, FeedbackEvent, Task, Video
from tests.api.conftest import login
from tests.api.test_access import client, owned  # noqa: F401 — fixtures partagées


def _events(sf, kind):
    with sf() as s:
        return s.query(FeedbackEvent).filter_by(kind=kind).all()


def test_viewed_once_a_day_and_downloaded_once_an_hour(client, owned, sf, store):
    login(client, "proprio@ex.fr")
    clip = owned["clip"]
    client.get(f"/clips/{clip}/render?template=classic", follow_redirects=False)
    client.get(f"/clips/{clip}/render?template=classic", headers={"Range": "bytes=0-"}, follow_redirects=False)
    assert len(_events(sf, "clip_viewed")) == 1
    for _ in range(2):
        client.get(f"/clips/{clip}/render?template=classic&download=1", follow_redirects=False)
    (dl,) = _events(sf, "clip_downloaded")
    assert dl.clip_id == clip and dl.data["edited"] is False


def test_rendered_montage_records_the_edit(client, owned, sf, store):
    login(client, "proprio@ex.fr")
    clip = owned["clip"]                                   # clip de 0 à 6 s
    montage = {"trim": {"start": 0.5, "end": 5.5}, "style": {"template": "classic"}}
    assert client.put(f"/clips/{clip}/montage", json={"version": 0, "montage": montage}).status_code == 200
    assert client.post(f"/clips/{clip}/montage/render").status_code == 202
    (ev,) = _events(sf, "clip_edited")
    assert (ev.data["start_delta_s"], ev.data["end_delta_s"], ev.data["render_n"]) == (0.5, -0.5, 1)
    assert ev.data["subtitles_changed"] is False and ev.data["layout_changed"] is False


def test_clip_ready_after_qa(sf, owned):
    from clipfactory.pipeline import qa
    with sf() as s:
        c = s.get(Clip, owned["clip"])
        c.state = "analyzing"
        t = Task(kind="qa", clip_id=c.id, payload={})
        s.add(t)
        s.flush()
        qa.apply_result(s, t, {"qa_score": 0.9, "qa_report": {}, "state": "to_review"})
        qa.apply_result(s, t, {"qa_score": 0.1, "qa_report": {}, "state": "auto_rejected"})   # rejet : rien
        s.commit()
    (ev,) = _events(sf, "clip_ready")
    assert ev.data["duration_s"] == 6.0 and ev.data["qa_score"] == 0.9 and ev.data["passage"] is False
    with sf() as s:
        assert s.get(Video, owned["video"]).owner_id == ev.user_id
