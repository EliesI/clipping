from clipfactory import credits
from clipfactory.db.models import CreditEntry, Moment, Task, Video, VideoState
from tests.api.test_videos import INFO, YT, account, client, links  # noqa: F401 — fixtures partagées


def long_video(sf, client, links, pack=100, minutes=60):
    """Vidéo longue ajoutée par un compte doté de `pack` clips et `minutes` minutes d'analyse."""
    known, _ = links
    known[YT] = INFO                                    # 600 s : plus long qu'un clip → écran de choix
    u = account(sf, client, pack=pack, minutes=minutes)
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


def test_long_video_is_preanalysed_for_its_minutes(sf, client, links):
    u, out = long_video(sf, client, links)
    assert out["mode"] == "choose" and out["state"] == "preanalyzing"
    with sf() as s:
        v = s.get(Video, out["id"])
        assert (v.minutes_reserved, v.credits_reserved, v.preanalysis_s) == (10, 0, 600)   # 600 s → 10 min
        assert credits.balance(s, u.id, credits.MINUTES) == (0, 50) and credits.balance(s, u.id) == (0, 100)
        assert [t.kind for t in s.query(Task).filter_by(video_id=v.id)] == ["preanalyze"]


def test_choosing_creates_one_passage_per_moment_at_one_clip(sf, client, links):
    u, out = long_video(sf, client, links)
    ids = propose(sf, out["id"], (20, 50), (570, 600))
    page = client.get(f"/me/videos/{out['id']}/moments").json()
    assert page["state"] == "choosing" and [m["title"] for m in page["moments"]] == ["T0", "T1"]
    r = client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids, "extra": [{"start_s": 300, "end_s": 330}]})
    assert r.status_code == 201, r.text and r.json() == {"created": 3}
    with sf() as s:
        kids = s.query(Video).filter_by(parent_id=out["id"]).order_by(Video.range_start_s).all()
        assert [(k.range_start_s, k.range_end_s, k.passage, k.credits_reserved) for k in kids] == \
            [(0, 95, True, 1), (255, 375, True, 1), (525, 600, True, 1)]          # ± 45 s, bornées à la vidéo
        assert s.get(Video, out["id"]).state == VideoState.DONE
        reserved = {unit: sum(-e.delta for e in s.query(CreditEntry).filter_by(kind="reserve", unit=unit))
                    for unit in ("clips", "minutes")}
        assert reserved == {"clips": 3, "minutes": 10}
        assert credits.balance(s, u.id) == (0, 97)
    assert client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids}).status_code == 409


def test_not_enough_credits_creates_nothing(sf, client, links):
    u, out = long_video(sf, client, links, pack=1)           # 1 clip pour 2 moments
    ids = propose(sf, out["id"], (20, 50), (100, 130))
    r = client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids})
    assert r.status_code == 402
    assert {k: r.json()["detail"][k] for k in ("code", "needed", "available")} == \
        {"code": "insufficient_credits", "needed": 2, "available": 1}
    with sf() as s:
        assert s.query(Video).filter_by(parent_id=out["id"]).count() == 0
        assert credits.balance(s, u.id) == (0, 1)                  # rien n'est débité
        assert s.get(Video, out["id"]).state == VideoState.CHOOSING


def test_quote_and_probe_tell_the_site_what_to_show(sf, client, links):
    links[0][YT] = INFO
    account(sf, client, pack=10, minutes=45)
    assert client.post("/me/videos/probe", json={"url": YT}).json()["max_clip_s"] == 90
    assert client.get("/me/preanalysis/quote", params={"seconds": 600}).json() == \
        {"minutes": 10, "clip_credits": 1, "left_minutes": 45, "direct": False, "direct_max_s": 600, "direct_clips": 4}
    # plus assez de minutes : 10 min au plus montées directement, 1 clip réservé par tranche de 2 min 30
    q = client.get("/me/preanalysis/quote", params={"seconds": 3000}).json()
    assert (q["minutes"], q["direct"]) == (50, False)                   # au-delà de 10 min : jamais directe
    account_minutes = client.get("/me/preanalysis/quote", params={"seconds": 600}).json()["left_minutes"]
    assert account_minutes == 45
    assert client.get("/me/preanalysis/quote", params={"seconds": 600.4}).json()["minutes"] == 11   # minutes commencées


def test_quote_of_an_unlimited_account_has_no_balance(sf, client, links):
    account(sf, client, unlimited=True)
    assert client.get("/me/preanalysis/quote", params={"seconds": 7200}).json() == \
        {"minutes": 120, "clip_credits": 1, "left_minutes": None, "direct": False, "direct_max_s": 600,
         "direct_clips": 48}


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


def _choice_events(sf):
    from clipfactory.db.models import FeedbackEvent
    with sf() as s:
        return s.query(FeedbackEvent).filter_by(kind="choice_made").all()


def test_choice_is_recorded_for_steering(sf, client, links):
    u, out = long_video(sf, client, links, pack=200)
    ids = propose(sf, out["id"], (20, 50), (100, 130), (200, 230), (300, 330), (400, 430))
    with sf() as s:                                           # 2 cochées d'office : la 1re et la 4e
        for m in s.query(Moment).filter(Moment.id.in_(ids)):
            m.prechecked = m.id in (ids[0], ids[3])
        s.commit()
    chosen = [ids[0], ids[1], ids[2]]                         # la 4e, cochée d'office, est laissée
    r = client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": chosen, "extra": [{"start_s": 500, "end_s": 530}]})
    assert r.status_code == 201, r.text
    (ev,) = _choice_events(sf)
    props = ev.data["proposals"]
    assert [p["rank"] for p in props] == [1, 2, 3, 4, 5] and [p["moment_id"] for p in props] == ids
    assert [p["checked"] for p in props] == [True, True, True, False, False]
    assert [p["prechecked"] for p in props] == [True, False, False, True, False]
    assert ev.data["manual"] == [{"start_s": 500, "end_s": 530}] and ev.user_id == u.id
    with sf() as s:
        assert {m.id for m in s.query(Moment).filter(Moment.id.in_(ids), Moment.selected.is_(True))} == set(chosen)


def test_refused_choice_records_nothing(sf, client, links):
    u, out = long_video(sf, client, links, pack=0)             # aucun clip pour le moment choisi
    ids = propose(sf, out["id"], (20, 50))
    assert client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids}).status_code == 402
    assert _choice_events(sf) == []


def test_failing_event_never_blocks_the_choice(sf, client, links, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    from clipfactory import feedback

    def boom(*a, **k):
        raise SQLAlchemyError("panne")
    monkeypatch.setattr(feedback, "FeedbackEvent", lambda **kw: boom())
    u, out = long_video(sf, client, links, pack=200)
    ids = propose(sf, out["id"], (20, 50), (100, 130))
    r = client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids})
    assert r.status_code == 201
    with sf() as s:
        assert s.query(Video).filter_by(parent_id=out["id"]).count() == 2


def test_video_type_is_guessed_kept_and_passed_to_passages(sf, client, links):
    u, out = long_video(sf, client, links)
    with sf() as s:
        assert s.get(Video, out["id"]).kind == "vlog"            # YouTube de 10 min sans catégorie : vlog
    ids = propose(sf, out["id"], (20, 50))
    with sf() as s:
        m = s.get(Moment, ids[0])
        m.criteria = {"kind": "vlog", "criteria": {}, "badges": ["hook", "payoff"]}
        m.flags = ["sensitive"]
        s.commit()
    page = client.get(f"/me/videos/{out['id']}/moments").json()
    assert page["kind"] == "vlog"
    assert {k: page["moments"][0][k] for k in ("potential", "badges", "sensitive")} == \
        {"potential": 80, "badges": ["hook", "payoff"], "sensitive": True}
    client.post(f"/me/videos/{out['id']}/moments", json={"moment_ids": ids})
    with sf() as s:
        assert [k.kind for k in s.query(Video).filter_by(parent_id=out["id"])] == ["vlog"]


def test_chosen_video_type_wins_over_the_guess(sf, client, links):
    known, _ = links
    known[YT] = INFO
    account(sf, client, minutes=60)
    r = client.post("/me/videos", json={"url": YT, "kind": "podcast"})
    assert r.status_code == 201, r.text
    with sf() as s:
        assert s.get(Video, r.json()["id"]).kind == "podcast"
    assert client.post("/me/videos", json={"url": YT, "start_s": 5, "kind": "cuisine"}).status_code == 422


def test_choice_screen_shows_whether_kills_were_read(sf, client, links):
    u, out = long_video(sf, client, links)
    propose(sf, out["id"], (20, 50))
    with sf() as s:
        s.get(Video, out["id"]).game = {"game": None, "status": "unknown_game", "category": "Counter-Strike"}
        s.commit()
    assert client.get(f"/me/videos/{out['id']}/moments").json()["game"] == {"status": "unknown_game", "name": "Counter-Strike"}
    with sf() as s:
        s.get(Video, out["id"]).game = {"game": "h1z1", "status": "ok", "category": "Z1: Battle Royale"}
        s.commit()
    assert client.get(f"/me/videos/{out['id']}/moments").json()["game"] == {"status": "ok", "name": "H1Z1"}


def test_unknown_twitch_game_is_reported_before_the_analysis(sf, client, links, monkeypatch):
    sent = []
    monkeypatch.setattr("clipfactory.alerts.admin_alert", lambda s, kind, text: sent.append(kind) or True)
    known, _ = links
    known["https://www.twitch.tv/videos/7"] = {**INFO, "categories": ["Jeu Inconnu"]}
    known["https://www.twitch.tv/videos/8"] = {**INFO, "categories": ["VALORANT"]}
    account(sf, client, pack=10, minutes=60)
    r = client.post("/me/videos", json={"url": "https://www.twitch.tv/videos/7", "kind": "gaming"})
    assert r.status_code == 201, r.json()
    unknown = r.json()
    assert sent == ["jeu à ajouter : Jeu Inconnu"]                    # dès l'ajout, recherche pas encore lancée
    client.post("/me/videos", json={"url": "https://www.twitch.tv/videos/8", "kind": "gaming"})
    assert sent == ["jeu à ajouter : Jeu Inconnu"]                    # jeu connu (config/games.yaml) : rien
    with sf() as s:
        v = s.get(Video, unknown["id"])
        assert v.state == VideoState.PREANALYZING and v.game == {"status": "unknown_game", "category": "Jeu Inconnu",
                                                                  "alerted": True}
