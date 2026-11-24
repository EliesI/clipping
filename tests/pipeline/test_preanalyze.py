from clipfactory import credits
from clipfactory.db.models import AppUser, BrainCall, Moment, Task, TaskKind, Video, VideoState
from clipfactory.moments.detect import Detection
from clipfactory.moments.propose import Proposal
from clipfactory.pipeline import preanalyze as pre


def parent(session, profile, **kw):
    u = AppUser(email="p@ex.fr", password_hash="x", username="p")
    session.add(u)
    session.flush()
    credits.grant_pack(session, u.id, credits.Quota(clips=20, minutes=150), "cs_p")
    v = Video(profile_id=profile.id, owner_id=u.id, url="https://www.twitch.tv/videos/42", title="Rediff",
              state=VideoState.PREANALYZING, duration_s=7200, minutes_reserved=120, preanalysis_s=7200, **kw)
    session.add(v)
    session.flush()
    credits.reserve(session, u, v, 120, credits.MINUTES)            # 2 h analysées : 120 minutes
    t = Task(kind=TaskKind.PREANALYZE, video_id=v.id)
    session.add(t)
    session.flush()
    return u, v, t


def test_proposals_become_choosable_moments_in_original_time(session, profile, monkeypatch):
    seen = {}

    def fake_detect(source, cache, cfg, **kw):
        seen.update(kw, ref=source.ref)
        return Detection(3600, [Proposal(100, 140, 8.2, "Il hurle", "cri", ["son +12 LU", "chat ×6"], prechecked=True),
                                Proposal(900, 930, 4.0, "Calme", "r", [])], brain_eur=0.1, input_tokens=900,
                         output_tokens=90)
    monkeypatch.setattr(pre, "detect", fake_detect)
    u, v, t = parent(session, profile, range_start_s=1800, range_end_s=5400)
    pre.preanalyze(session, t)
    assert seen["ref"] == "42" and seen["window"] == (1800, 5400)
    rows = session.query(Moment).filter_by(video_id=v.id).order_by(Moment.start_s).all()
    assert [(m.start_s, m.end_s, m.prechecked, m.proposal) for m in rows] == [(1900, 1940, True, True),
                                                                             (2700, 2730, False, True)]
    assert rows[0].sources == [{"detail": "son +12 LU"}, {"detail": "chat ×6"}]
    assert v.state == VideoState.CHOOSING
    assert session.query(BrainCall).filter_by(task_id=t.id).one().input_tokens == 900


def test_no_moment_found_refunds_the_search(session, profile, monkeypatch):
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(3600, []))
    u, v, t = parent(session, profile)
    pre.preanalyze(session, t)
    assert v.state == VideoState.NO_CLIPS
    assert credits.balance(session, u.id, credits.MINUTES) == (0, 150)      # minutes de la recherche rendues
    assert credits.balance(session, u.id) == (0, 20)                         # clips intacts


def test_moments_found_keep_the_minutes_debited(session, profile, monkeypatch):
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(7200, [Proposal(40, 70, 6, "T", "", [])]))
    u, v, t = parent(session, profile)
    pre.preanalyze(session, t)
    assert v.state == VideoState.CHOOSING and credits.balance(session, u.id, credits.MINUTES) == (0, 30)


def test_untitled_moments_get_the_time_in_the_whole_video(session, profile, monkeypatch):
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(1800, [Proposal(40, 70, 6, "Moment à 0:00:55", "", [])]))
    u, v, t = parent(session, profile, range_start_s=7200, range_end_s=9000)
    pre.preanalyze(session, t)
    assert session.query(Moment).filter_by(video_id=v.id).one().title_idea == "Moment à 2:00:55"


def test_uploaded_parent_keeps_its_file_for_the_passages(session, profile, store, monkeypatch, tmp_path):
    from clipfactory.storage import source_key
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(600, [Proposal(40, 70, 6, "T", "", [], opus=True)]))
    u, v, t = parent(session, profile)
    v.url, v.source_path = None, f"uploads/{u.id}/" + "a" * 32 + ".mp4"
    store.put_bytes(v.source_path, b"video")
    store.put_bytes(v.source_path + ".json", b"{}")
    pre.preanalyze(session, t)
    assert v.source_path == source_key(v.id) and store.exists(source_key(v.id))
    assert not store.exists(f"uploads/{u.id}/" + "a" * 32 + ".mp4")       # l'envoi temporaire est retiré


def test_unknown_game_is_kept_and_reported_to_the_admin(session, profile, monkeypatch):
    sent = []
    monkeypatch.setattr("clipfactory.alerts.admin_alert", lambda s, kind, text: sent.append((kind, text)) or True)
    kills = {"game": None, "player": None, "status": "unknown_game", "category": "Counter-Strike"}
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(3600, [Proposal(100, 140, 8.2, "T", "r", [])],
                                                                  kills=kills))
    _, v, t = parent(session, profile, kind="gaming")
    pre.preanalyze(session, t)
    assert v.game == kills and v.state == VideoState.CHOOSING
    assert len(sent) == 1 and sent[0][0] == "jeu à ajouter : Counter-Strike" and f"Vidéo {v.id}" in sent[0][1]


def test_game_reported_at_the_add_is_not_reported_again(session, profile, monkeypatch):
    sent = []
    monkeypatch.setattr("clipfactory.alerts.admin_alert", lambda s, kind, text: sent.append(kind) or True)
    kills = {"game": None, "player": None, "status": "unknown_game", "category": "Jeu Inconnu"}
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(3600, [Proposal(100, 140, 8.2, "T", "r", [])],
                                                                  kills=kills))
    _, v, t = parent(session, profile, kind="gaming")
    assert pre.early_game_alert(session, v, "Jeu Inconnu") is True and sent == ["jeu à ajouter : Jeu Inconnu"]
    pre.preanalyze(session, t)
    assert sent == ["jeu à ajouter : Jeu Inconnu"] and v.game == {**kills, "alerted": True}


def test_known_game_sends_no_alert(session, profile, monkeypatch):
    sent = []
    monkeypatch.setattr("clipfactory.alerts.admin_alert", lambda s, kind, text: sent.append(kind) or True)
    kills = {"game": "h1z1", "player": "zzlink", "status": "ok", "category": "Z1: Battle Royale"}
    monkeypatch.setattr(pre, "detect", lambda *a, **k: Detection(3600, [Proposal(100, 140, 8.2, "T", "r", [])],
                                                                  kills=kills))
    _, v, t = parent(session, profile, kind="gaming")
    pre.preanalyze(session, t)
    assert v.game["status"] == "ok" and sent == []


def test_search_cache_is_removed_after_the_search(session, profile, monkeypatch, tmp_path):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_CACHE_DIR", str(tmp_path))
    get_settings.cache_clear()
    seen = {}

    def fake_detect(source, cache, cfg, **kw):
        seen.update(kw)
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "audio.ts").write_bytes(b"x" * 10)
        return Detection(600, [])
    monkeypatch.setattr(pre, "detect", fake_detect)
    stale, fresh = tmp_path / "moments" / "999", tmp_path / "moments" / "998"
    for d in (stale, fresh):
        d.mkdir(parents=True)
        (d / "audio.ts").write_bytes(b"x")
    import os
    import time
    old = time.time() - pre.STALE_CACHE_S - 60
    os.utime(stale / "audio.ts", (old, old))
    u, v, t = parent(session, profile)
    pre.preanalyze(session, t)
    assert "section" not in seen                          # client : toute la plage, appel inchangé
    assert not (tmp_path / "moments" / str(v.id)).exists()
    assert not stale.exists() and fresh.exists()          # reste d'une tâche interrompue : supprimé après 2 jours
    get_settings.cache_clear()


def test_agent_chunk_asks_for_the_slice_only(session, profile):
    from clipfactory.db.models import AgentRun
    from datetime import datetime, timezone
    u, v, t = parent(session, profile, range_start_s=3600, range_end_s=7200)
    run = AgentRun(deadline_at=datetime.now(timezone.utc))
    session.add(run)
    session.flush()
    v.agent_run_id = run.id
    assert pre.build_inputs(session, t)["section"] is True
