"""Banc d'essai : compte technique, vidéo créée comme depuis le site (recherche des moments au-delà d'un clip), choix
des moments cochés d'office, rapport temps / coûts / marges."""
from datetime import timedelta

import pytest

from clipfactory import bench
from clipfactory.db.models import (
    AppUser, Clip, ClipState, CreditEntry, Moment, Task, TaskState, UsageCost, Video, VideoState,
)
from clipfactory.queue import utcnow

KEY = "uploads/{}/" + "a" * 32 + ".mp4"


def test_bench_account_is_technical_and_unlimited(session):
    u = bench.bench_user(session, "Bench@Clipy.fr")
    assert (u.email, u.unlimited, u.notify_clips_ready) == ("bench@clipy.fr", True, False)
    assert u.email_verified_at is not None and bench.bench_user(session, "bench@clipy.fr").id == u.id
    with pytest.raises(bench.BenchRefused, match="bench"):
        bench.bench_user(session, "elieshariate@outlook.fr")            # jamais le compte réel
    session.add(AppUser(email="bench2@clipy.fr", password_hash="x", username="benchdeux"))
    session.flush()
    with pytest.raises(bench.BenchRefused, match="sans limite"):
        bench.bench_user(session, "bench2@clipy.fr")


def test_a_long_source_goes_through_the_moment_search(session, profile, store):
    u = bench.bench_user(session, "bench@clipy.fr")
    key = KEY.format(u.id)
    store.put_bytes(key, b"video")
    v = bench.start(session, "bench@clipy.fr", key, 3600.4, "default", "ref.mp4")
    assert (v.state, v.preanalysis_s, v.credits_reserved, v.minutes_reserved, v.duration_s) == \
        (VideoState.PREANALYZING, 3600, 0, 61, 3600.4)                # 61 minutes commencées
    assert [t.kind for t in session.query(Task)] == ["preanalyze"]
    # compte sans limite : minutes tracées, rien de débité
    assert [(e.kind, e.delta, e.unit, e.pool) for e in session.query(CreditEntry)] == \
        [("usage_unlimited", -61, "minutes", "none")]


def test_a_short_source_is_one_clip(session, profile, store):
    u = bench.bench_user(session, "bench@clipy.fr")
    session.add(Video(source_path="x", profile_id=profile.id, owner_id=u.id, sha256="f" * 64, state=VideoState.DONE))
    session.flush()
    key = KEY.format(u.id)
    store.put_bytes(key, b"video")
    v = bench.start(session, "bench@clipy.fr", key, 60, "default")
    assert (v.state, v.credits_reserved, v.minutes_reserved, v.title) == (VideoState.QUEUED, 1, 0, "a" * 32 + ".mp4")
    assert [t.kind for t in session.query(Task)] == ["ingest"]
    assert [(e.kind, e.delta, e.unit) for e in session.query(CreditEntry)] == [("usage_unlimited", -1, "clips")]
    assert session.query(Video).filter(Video.sha256.isnot(None)).count() == 0   # pas de doublon d'un essai passé


def test_start_refusals(session, profile, store):
    u = bench.bench_user(session, "bench@clipy.fr")
    key = KEY.format(u.id)
    with pytest.raises(bench.BenchRefused, match="absent du stockage"):
        bench.start(session, "bench@clipy.fr", key, 60, "default")
    with pytest.raises(bench.BenchRefused, match="clé d'envoi"):
        bench.start(session, "bench@clipy.fr", KEY.format(999), 60, "default")
    store.put_bytes(key, b"video")
    with pytest.raises(bench.BenchRefused, match="profil inconnu"):
        bench.start(session, "bench@clipy.fr", key, 60, "twitch")


def _proposals(session, video, *spans_checked):
    for i, (a, b, checked) in enumerate(spans_checked):
        session.add(Moment(video_id=video.id, start_s=a, end_s=b, score=8, hook="", reason="", title_idea=f"T{i}",
                           flags=[], selected=False, prompt_version="propose/v1", proposal=True, prechecked=checked))
    session.flush()


def test_choose_prechecked_creates_the_passages(session, profile):
    u = bench.bench_user(session, "bench@clipy.fr")
    v = Video(source_path="sources/1.mp4", profile_id=profile.id, owner_id=u.id, duration_s=3600,
              state=VideoState.CHOOSING, preanalysis_s=3600)
    session.add(v)
    session.flush()
    with pytest.raises(bench.BenchRefused, match="aucun moment"):
        bench.choose_prechecked(session, v.id)
    _proposals(session, v, (100, 130, True), (500, 540, False), (900, 930, True))
    assert bench.choose_prechecked(session, v.id) == 2
    kids = session.query(Video).filter_by(parent_id=v.id).order_by(Video.id).all()
    assert [(k.range_start_s, k.range_end_s, k.credits_reserved, k.passage) for k in kids] == \
        [(55, 175, 1, True), (855, 975, 1, True)]
    assert v.state == VideoState.DONE
    with pytest.raises(bench.BenchRefused, match="not_choosing"):
        bench.choose_prechecked(session, v.id)
    v.state = VideoState.CHOOSING
    for email, unlimited, match in (("moi@clipy.fr", True, "compte technique"),
                                    ("benchmark@gmail.com", False, "sans limite")):   # vrai client « bench… »
        other = AppUser(email=email, password_hash="x", username=email[:6], unlimited=unlimited)
        session.add(other)
        session.flush()
        v.owner_id = other.id
        with pytest.raises(bench.BenchRefused, match=match):
            bench.choose_prechecked(session, v.id)
    assert session.query(CreditEntry).filter_by(user_id=other.id).count() == 0


def _task(session, video_id, kind, ms, worker, billed, gpu, brain, clip_id=None):
    t = Task(kind=kind, video_id=None if clip_id else video_id, clip_id=clip_id, state=TaskState.DONE,
             duration_ms=ms, finished_at=utcnow())
    session.add(t)
    session.flush()
    session.add(UsageCost(task_id=t.id, video_id=video_id, clip_id=clip_id, kind=kind, duration_ms=ms, worker=worker,
                          billed_ms=billed, gpu_eur=gpu, brain_eur=brain))


def test_report_gives_times_costs_and_margins(session, profile):
    u = bench.bench_user(session, "bench@clipy.fr")
    parent = Video(source_path="k", profile_id=profile.id, owner_id=u.id, duration_s=7200, credits_reserved=0,
                   minutes_reserved=120, preanalysis_s=7200, state=VideoState.DONE, created_at=utcnow() - timedelta(minutes=30))
    session.add(parent)
    session.flush()
    _task(session, parent.id, "preanalyze", 300_000, "runpod", 290_000, 0.05, 0.35)     # 0,40 € pour 2 h
    kids = []
    for i in range(2):
        k = Video(source_path="k", profile_id=profile.id, owner_id=u.id, parent_id=parent.id, passage=True,
                  credits_reserved=1, state=VideoState.DONE if i == 0 else VideoState.NO_CLIPS)
        session.add(k)
        session.flush()
        kids.append(k)
    m = Moment(video_id=kids[0].id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
               selected=True, prompt_version="v")
    clip = Clip(video_id=kids[0].id, moment=m, start_s=0, end_s=30, state=ClipState.TO_REVIEW)
    session.add(clip)
    session.flush()
    _task(session, kids[0].id, "transcribe", 40_000, "runpod", 38_000, 0.01, 0.0)
    _task(session, kids[0].id, "select", 9_000, "local", None, 0.0, 0.03)
    _task(session, kids[0].id, "render", 60_000, "runpod", 50_000, 0.01, 0.0, clip_id=clip.id)
    _task(session, kids[1].id, "transcribe", 30_000, "local", None, 0.0, 0.0)
    session.commit()

    r = bench.report(session, parent.id)
    assert (r["state"], r["mode"], r["finished"], r["source_min"], r["credits"], r["minutes"]) == \
        ("done", "choose", True, 120.0, 2, 120)
    assert (r["passages"], r["passages_failed"], r["clips"]) == (2, 1, 1)
    assert 1700 < r["wall_s"] < 1900 and 1700 < r["preanalysis_wall_s"] < 1900
    assert [st["kind"] for st in r["stages"]] == ["preanalyze", "transcribe", "select", "render"]
    tr = r["stages"][1]
    assert (tr["tasks"], tr["seconds"], tr["billed_s"], tr["workers"]) == (2, 70.0, 38.0, ["local", "runpod"])
    assert r["total_eur"] == pytest.approx(0.45) and r["preanalysis_eur"] == pytest.approx(0.40)
    assert r["preanalysis_eur_per_h"] == pytest.approx(0.20)
    # unité vendue : le passage, facturé même sans clip (NO_CLIPS non remboursé) ; le clip n'est qu'un rendement
    assert r["billed"] == 2 and r["eur_per_passage_billed"] == pytest.approx(0.025)
    assert r["eur_per_clip"] == pytest.approx(0.05)
    # formule entièrement consommée : toutes ses heures au coût mesuré par heure, tous ses clips par passage facturé
    pro = next(o for o in r["offers"] if o["offer"].startswith("Pro"))
    assert (pro["hours"], pro["clips"]) == (20, 145)
    assert pro["analysis_eur"] == pytest.approx(20 * 0.20) and pro["clips_eur"] == pytest.approx(145 * 0.025)
    assert pro["plan_margin"] == pytest.approx(1 - (4.0 + 3.625) / 59)
    assert [o["offer"] for o in r["offers"]] == \
        ["Découverte 10 € (4 h, 30 clips)", "Clippeur 29 € (10 h, 70 clips)", "Pro 59 € (20 h, 145 clips)"]

    kids[1].state = VideoState.FAILED                  # panne à la transcription : remboursée, non facturée
    session.add(Task(kind="transcribe", video_id=kids[1].id, state=TaskState.FAILED))
    session.commit()
    r = bench.report(session, parent.id)
    assert r["billed"] == 1 and r["eur_per_passage_billed"] == pytest.approx(0.05)
    kids[1].state = VideoState.PROCESSING
    session.commit()
    assert bench.report(session, parent.id)["finished"] is False
    assert bench.report(session, 999_999) is None


def test_report_of_a_direct_clip(session, profile):
    u = bench.bench_user(session, "bench@clipy.fr")
    v = Video(source_path="k", profile_id=profile.id, owner_id=u.id, duration_s=60, credits_reserved=1,
              state=VideoState.PROCESSING)
    session.add(v)
    session.flush()
    _task(session, v.id, "ingest", 5_000, "local", None, 0.0, 0.0)
    r = bench.report(session, v.id)
    assert (r["mode"], r["finished"], r["preanalysis_eur_per_h"], r["eur_per_clip"]) == ("direct", False, None, None)
    assert r["billed"] == 1 and r["eur_per_passage_billed"] == 0.0     # clip direct : l'unité est la vidéo
    assert (r["credits"], r["minutes"]) == (1, 0)
    assert all(o["analysis_eur"] is None and o["clips_eur"] == 0 and o["plan_margin"] == 1 for o in r["offers"])
