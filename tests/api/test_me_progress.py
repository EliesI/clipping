from datetime import datetime, timedelta, timezone

from clipfactory import progress_view
from clipfactory.db.models import Clip, ClipState, Moment, Task, TaskState, Video, VideoState
from tests.api.test_moments_api import long_video, propose
from tests.api.test_videos import account, client, links  # noqa: F401 — fixtures partagées


def test_progress_of_a_lot_and_a_search(sf, client, links):
    progress_view._cache.clear()
    u, out = long_video(sf, client, links)
    # recherche en cours depuis 60 s
    with sf() as s:
        t = s.query(Task).filter_by(video_id=out["id"]).one()
        t.state, t.started_at = TaskState.RUNNING, datetime.now(timezone.utc) - timedelta(seconds=60)
        s.commit()
    (search,) = client.get("/me/progress").json()["searches"]
    assert search["video_id"] == out["id"] and 0 < search["pct"] <= 95
    assert search["eta_s"] == 30                         # 600 s × 0,13 → 78 s estimées, 60 s écoulées : au moins 30 s
    # choix de 3 moments : 3 passages ; le 1er prêt, le 2e en rendu, le 3e en file
    ids = propose(sf, out["id"], (20, 50), (200, 230), (400, 430))
    assert client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids}).status_code == 201
    with sf() as s:
        kids = s.query(Video).filter_by(parent_id=out["id"]).order_by(Video.id).all()
        s.query(Task).filter(Task.video_id == kids[0].id).update({"state": "done"})
        kids[0].state = VideoState.DONE
        m = Moment(video_id=kids[0].id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
                   selected=True, prompt_version="v")
        s.add(m)
        s.flush()
        s.add(Clip(video_id=kids[0].id, moment_id=m.id, start_s=0, end_s=30, state=ClipState.TO_REVIEW))
        s.query(Task).filter(Task.video_id == kids[1].id).update({"state": "done"})
        m2 = Moment(video_id=kids[1].id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
                    selected=True, prompt_version="v")
        s.add(m2)
        s.flush()
        c2 = Clip(video_id=kids[1].id, moment_id=m2.id, start_s=0, end_s=30, state=ClipState.ANALYZING)
        s.add(c2)
        s.flush()
        s.add(Task(kind="render", clip_id=c2.id, payload={}, state=TaskState.RUNNING, attempts=1,
                   started_at=datetime.now(timezone.utc) - timedelta(seconds=20)))
        kids[1].state = VideoState.PROCESSING
        s.commit()
    body = client.get("/me/progress").json()
    (lot,) = body["lots"]
    assert lot["video_id"] == out["id"] and lot["ready"] == 1 and lot["total"] == 3
    assert [c["step"] for c in lot["clips"]] == ["ready", "render", "queued"]
    assert lot["eta_s"] > 0 and body["searches"] == []
    # un autre compte ne voit rien
    client.cookies.clear()
    account(sf, client, email="b@example.com")
    assert client.get("/me/progress").json() == {"lots": [], "searches": []}
