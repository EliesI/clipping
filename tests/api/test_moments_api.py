from clipfactory.db.models import CreditEntry, Moment, Task, Video, VideoState
from tests.api.test_videos import INFO, YT, account, client, links  # noqa: F401 — fixtures partagées


def long_video(sf, client, links, pack=100):
    known, _ = links
    known[YT] = INFO                                    # 600 s : plus long qu'un clip → écran de choix
    u = account(sf, client, pack=pack)
    r = client.post("/me/videos", json={"url": YT})
    assert r.status_code == 201, r.text
    return u, r.json()


def propose(sf, vid, *spans):
    with sf() as s:
        ids = []
        for i, (a, b) in enumerate(spans):
            m = Moment(video_id=vid, start_s=a, end_s=b, score=8, hook="", reason="r", title_idea=f"T{i}", flags=[],
                       selected=False, prompt_version="propose/v1", proposal=True, prechecked=True,
                       sources=[{"kind": "chat", "detail": "chat ×5"}])
            s.add(m)
            s.flush()
            ids.append(m.id)
        s.get(Video, vid).state = VideoState.CHOOSING
        s.commit()
        return ids


def test_long_video_is_preanalysed_within_the_included_hours(sf, client, links):
    u, out = long_video(sf, client, links)
    assert out["mode"] == "choose" and out["state"] == "preanalyzing"
    with sf() as s:
        v = s.get(Video, out["id"])
        assert v.preanalysis_credits == 0 or v.preanalysis_credits == 5      # packs seuls : 600 s → 5 crédits
        assert [t.kind for t in s.query(Task).filter_by(video_id=v.id)] == ["preanalyze"]


def test_choosing_creates_one_passage_per_moment_at_six_credits(sf, client, links):
    u, out = long_video(sf, client, links)
    ids = propose(sf, out["id"], (20, 50), (570, 600))
    page = client.get(f"/me/videos/{out['id']}/moments").json()
    assert page["state"] == "choosing" and [m["title"] for m in page["moments"]] == ["T0", "T1"]
    r = client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids, "extra": [{"start_s": 300, "end_s": 330}]})
    assert r.status_code == 201, r.text and r.json() == {"created": 3}
    with sf() as s:
        kids = s.query(Video).filter_by(parent_id=out["id"]).order_by(Video.range_start_s).all()
        assert [(k.range_start_s, k.range_end_s, k.passage, k.credits_reserved) for k in kids] == \
            [(0, 95, True, 6), (255, 375, True, 6), (525, 600, True, 6)]          # ± 45 s, bornées à la vidéo
        assert s.get(Video, out["id"]).state == VideoState.DONE
        assert sum(-e.delta for e in s.query(CreditEntry).filter_by(kind="reserve")) == 18 + 5
    assert client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids}).status_code == 409


def test_not_enough_credits_creates_nothing(sf, client, links):
    u, out = long_video(sf, client, links, pack=10)          # 5 pour la recherche, il en reste 5 < 6
    ids = propose(sf, out["id"], (20, 50))
    r = client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids})
    assert r.status_code == 402 and r.json()["detail"]["needed"] == 6
    with sf() as s:
        assert s.query(Video).filter_by(parent_id=out["id"]).count() == 0


def test_quote_and_probe_tell_the_site_what_to_show(sf, client, links):
    links[0][YT] = INFO
    account(sf, client, pack=10)
    assert client.post("/me/videos/probe", json={"url": YT}).json()["max_clip_s"] == 90
    assert client.get("/me/preanalysis/quote", params={"seconds": 600}).json() == \
        {"included_s": 0, "credits": 5, "clip_credits": 6, "left_s": 0}


def test_activity_counts_open_tasks(sf, client, links):
    u, out = long_video(sf, client, links)
    assert client.get("/me/activity").json() == {"busy": 1, "ready": 0}      # recherche en cours
    propose(sf, out["id"], (20, 50))
    with sf() as s:
        s.query(Task).filter_by(video_id=out["id"]).update({"state": "done"})
        s.commit()
    assert client.get("/me/activity").json() == {"busy": 0, "ready": 1}      # moments à choisir


def test_extra_passage_outside_the_analysed_range_is_refused(sf, client, links):
    u, out = long_video(sf, client, links)
    with sf() as s:
        v = s.get(Video, out["id"])
        v.range_start_s, v.range_end_s = 300, 600
        s.commit()
    propose(sf, out["id"], (320, 350))
    r = client.post(f"/me/videos/{out['id']}/moments", json={"extra": [{"start_s": 60, "end_s": 90}]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_range"


def test_passages_do_not_block_new_videos(sf, client, links):
    u, out = long_video(sf, client, links, pack=200)
    ids = propose(sf, out["id"], *[(20 + 40 * i, 40 + 40 * i) for i in range(5)])
    assert client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids}).status_code == 201
    links[0]["https://www.youtube.com/watch?v=xyz"] = INFO
    assert client.post("/me/videos", json={"url": "https://www.youtube.com/watch?v=xyz"}).status_code == 201


def test_youtube_search_stays_on_the_pc(sf, client, links):
    known, _ = links
    twitch = "https://www.twitch.tv/videos/1"
    known[twitch] = INFO
    u, out = long_video(sf, client, links)
    other = client.post("/me/videos", json={"url": twitch}).json()
    with sf() as s:
        assert s.query(Task).filter_by(video_id=out["id"]).one().payload == {"pc_only": True}
        assert s.query(Task).filter_by(video_id=other["id"]).one().payload == {}
