"""Passe de l'agent : lancement, tranches (curseur, reprise, parallélisme, tour par streamer), choix de tous les moments,
échéance, notifications et récapitulatif (faux Twitch)."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, or_, select

from clipfactory import pilotage
from clipfactory.agent import run as agent_run
from clipfactory.agent.config import AgentConfig, AgentConfigError, Streamer
from clipfactory.db.models import (OPEN_TASK_STATES, AgentRun, AgentVod, AppUser, Clip, Moment, Profile, Render,
                                   SocialPost, Task, TaskKind, TaskState, Template, Video, VideoState)
from clipfactory.moments_choice import ChoiceError
from clipfactory.queue import enqueue
from clipfactory.storage import transcript_key
from tests.helpers import put_json

GAME = "Grand Theft Auto VI"
LAUNCH = datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc)        # 01:00 à Paris
DEADLINE = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)      # 11:00 à Paris
DURING = LAUNCH + timedelta(hours=1)


class FakeTwitch:
    def archives(self, login, first=20):
        return []


@pytest.fixture
def cfg():
    return AgentConfig(owner_email="o@clipy.fr", game=GAME, deadline="11:00",
                       streamers=[Streamer(login="domingo", lang="fr"), Streamer(login="kaicenat", lang="en"),
                                  Streamer(login="anyme023", lang="fr")])


@pytest.fixture
def sent(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(pilotage, "_start", out.extend)
    return out


@pytest.fixture
def env(session, store, sent):
    owner = AppUser(email="o@clipy.fr", username="clipy", unlimited=True, locale="fr")
    session.add(owner)
    session.add(Profile(name="twitch", template=Template(name="classic", config={}), platforms=["tiktok"], rules={}))
    session.commit()
    return owner


def new_run(session, state="analyzing") -> AgentRun:
    run = AgentRun(state=state, started_at=LAUNCH, deadline_at=DEADLINE, summary={"chunked": True,
                                                                                    "vods": {"domingo": 1}})
    session.add(run)
    session.flush()
    return run


def add_vod(session, streamer="domingo", n=1, age_h=10, cursor=3600.0, span_end=20000.0, **kw) -> AgentVod:
    v = AgentVod(url=f"https://www.twitch.tv/videos/{streamer}{n}", streamer=streamer, lang="fr", title=f"Rediff {n}",
                 duration_s=20000, published_at=LAUNCH - timedelta(hours=age_h), span_start_s=3600,
                 span_end_s=span_end, cursor_s=cursor, **kw)
    session.add(v)
    session.flush()
    return v


def chunk_video(session, run, vod, start, end, state=VideoState.CHOOSING) -> Video:
    """Tranche de la passe dont la recherche des moments est finie (ou en cours)."""
    v = Video(url=vod.url, owner_id=session.scalar(select(AppUser.id)), profile_id=session.scalar(select(Profile.id)),
              agent_run_id=run.id, state=state, channel=vod.streamer, title=vod.title, duration_s=vod.duration_s,
              range_start_s=start, range_end_s=end, kind="gaming")
    session.add(v)
    session.flush()
    vod.chunk_video_id = v.id
    return v


def proposal(session, video, start, score=8.0, selected=False) -> Moment:
    m = Moment(video_id=video.id, start_s=start, end_s=start + 30, score=score, hook="", reason="", title_idea="T",
               flags=[], selected=selected, prompt_version="propose/v1", proposal=True)
    session.add(m)
    session.flush()
    return m


def ready_clip(session, par, title="Le moment") -> Clip:
    kid = Video(url=par.url, owner_id=par.owner_id, profile_id=par.profile_id, parent_id=par.id, passage=True,
                agent_run_id=par.agent_run_id, state=VideoState.DONE, channel=par.channel, title=par.title)
    session.add(kid)
    session.flush()
    m = Moment(video_id=kid.id, start_s=0, end_s=20, score=8, hook="", reason="", title_idea=title, flags=[],
               selected=True, prompt_version="select/v1")
    c = Clip(video_id=kid.id, moment=m, start_s=0.0, end_s=20.0, state="to_review")
    session.add(c)
    session.flush()
    tpl = session.scalar(select(Template).where(Template.id == par.profile.template_id))
    session.add(Render(clip_id=c.id, template_id=tpl.id, path=f"clips/{c.id}/r.mp4", duration_s=20.0, size_bytes=1))
    put_json(transcript_key(kid.id), {"language": "fr", "duration": 20, "segments": [],
                                      "words": [{"w": " gg", "s": 1.0, "e": 1.5, "p": 0.9}]})
    return c


def open_tasks(session, run):
    vids = select(Video.id).where(Video.agent_run_id == run.id)
    clips = select(Clip.id).where(Clip.video_id.in_(vids))
    return session.scalars(select(Task).where(or_(Task.video_id.in_(vids), Task.clip_id.in_(clips)),
                                              Task.state.in_(OPEN_TASK_STATES))).all()


def chunks_of(session, run):
    return session.scalars(select(Video).where(Video.agent_run_id == run.id, Video.passage.is_(False))
                           .order_by(Video.id)).all()


def passages(session, video):
    return session.scalars(select(Video).where(Video.parent_id == video.id).order_by(Video.focus_start_s)).all()


# ---- échéance ----

@pytest.mark.parametrize("launch, deadline", [
    (datetime(2026, 11, 21, 8, 14, tzinfo=timezone.utc), datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)),  # 09:14
    (datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc), datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)),   # 01:00
    (datetime(2026, 11, 21, 2, 0, tzinfo=timezone.utc), datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)),   # 03:00
    (datetime(2026, 11, 21, 2, 1, tzinfo=timezone.utc), datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)),   # 03:01
])
def test_next_deadline_at_least_8_hours(cfg, launch, deadline):
    assert agent_run.next_deadline(launch, cfg) == deadline


# ---- lancement ----

def test_start_refuses_when_active(session, env, cfg):
    new_run(session)
    session.commit()
    with pytest.raises(agent_run.AgentBusy):
        agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})


def test_start_owner_missing(session, env, cfg):
    cfg.owner_email = "absent@x.fr"
    with pytest.raises(AgentConfigError):
        agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})


def test_start_without_work_finishes(session, env, cfg, sent):
    run = agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    assert run.state == "done" and run.deadline_at == DEADLINE and run.finished_at == LAUNCH
    assert run.summary["vods"] == {"domingo": 0, "kaicenat": 0, "anyme023": 0}
    assert len(sent) == 1 and "passe" in sent[0] and "0 clip(s) prêt(s)" in sent[0]


def test_start_launches_chunks_round_robin_newest_first(session, env, cfg):
    old = add_vod(session, "domingo", 1, age_h=30)
    new = add_vod(session, "domingo", 2, age_h=5)
    kai = add_vod(session, "kaicenat", 1, age_h=50)
    add_vod(session, "anyme023", 1, age_h=1)
    session.commit()
    run = agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    assert run.state == "analyzing"
    chunks = chunks_of(session, run)
    assert [c.url for c in chunks] == [new.url, kai.url]                 # 2 en parallèle, un par streamer
    assert all((c.range_start_s, c.range_end_s) == (3600, 7200) for c in chunks)
    assert all(c.state == VideoState.PREANALYZING and c.language for c in chunks)
    assert {t.kind for t in open_tasks(session, run)} == {TaskKind.PREANALYZE}
    assert old.chunk_video_id is None and new.chunk_video_id == chunks[0].id
    agent_run.tick(session, DURING, cfg=cfg)                              # rien de fini : limite tenue
    assert len(chunks_of(session, run)) == 2


def test_start_clears_stale_chunk_and_resumes_from_cursor(session, env, cfg):
    old_run = new_run(session, state="done")
    vod = add_vod(session, cursor=7020)
    chunk_video(session, old_run, vod, 7020, 10620, state=VideoState.FAILED)     # perdue à l'échéance précédente
    add_vod(session, "kaicenat", done=True, cursor=20000)                         # finie : jamais reprise
    session.commit()
    run = agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    [c] = chunks_of(session, run)
    assert c.url == vod.url and (c.range_start_s, c.range_end_s) == (7020, 10620)


def test_start_probes_with_twitch_cookies(session, env, cfg, monkeypatch):
    # seul l'agent lit les rediffs réservées aux abonnés (cookies Twitch du propriétaire), jamais les clients
    from clipfactory.api import videos
    calls = []
    monkeypatch.setattr(videos, "probe_url", lambda url, **kw: calls.append((url, kw)) or {})
    monkeypatch.setattr(agent_run, "discover", lambda s, run, cfg, twitch, probe, now: probe("u") and [])
    agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch())
    assert calls == [("u", {"twitch_auth": True})]


def test_concurrent_start_waits_then_busy(session, sf, env, cfg):
    import threading
    with sf() as other:                                    # premier lancement, pas encore validé
        other.execute(select(func.pg_advisory_xact_lock(agent_run.START_LOCK)))
        other.add(AgentRun(state="analyzing", started_at=LAUNCH, deadline_at=DEADLINE, summary={}))
        other.flush()
        out = []

        def second():
            try:
                agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
                out.append("lancée")
            except agent_run.AgentBusy:
                out.append("busy")

        th = threading.Thread(target=second)
        th.start()
        th.join(1)
        assert th.is_alive()                               # attend le verrou du premier
        other.commit()
    th.join(10)
    assert out == ["busy"] and session.scalar(select(func.count()).select_from(AgentRun)) == 1


# ---- tranches ----

def test_finished_chunk_chooses_best_moments_and_advances_cursor(session, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200)
    proposal(session, v, 100, score=9)                    # hors de la tranche
    for start, score in ((4000, 8), (5000, 9), (5010, 8.5), (6000, 7), (6500, 7.6), (7000, 8.2)):
        proposal(session, v, start, score=score)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    kids = passages(session, v)
    # note ≥ 7,5, 3 par heure, les meilleurs d'abord, sans doublon (5010) : 6000 (7) et 6500 (4e) écartés
    assert [k.focus_start_s for k in kids] == [4000, 5000, 7000]
    assert {k.agent_run_id for k in kids} == {run.id}
    session.refresh(vod)
    assert vod.cursor_s == 7200 - 180 and not vod.done and vod.failures == 0
    assert vod.chunk_video_id != v.id                     # tranche suivante lancée
    nxt = session.get(Video, vod.chunk_video_id)
    assert (nxt.range_start_s, nxt.range_end_s) == (7020, 10620)
    assert sent == ["✂️ domingo — Rediff 1 [01:00→02:00] : 6 moments, 3 clips lancés"]
    session.refresh(run)
    st = run.summary["streamers"]["domingo"]
    assert st["chunks"] == 1 and st["seconds"] == 3600 and st["vods_done"] == 0


def test_cursor_not_advanced_while_preanalyzing(session, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200, state=VideoState.PREANALYZING)
    enqueue(session, TaskKind.PREANALYZE, video_id=v.id)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(vod)
    assert vod.cursor_s == 3600 and vod.chunk_video_id == v.id and sent == []


def test_chunk_without_moments_advances(session, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session, cursor=16000)
    chunk_video(session, run, vod, 16000, 20000, state=VideoState.NO_CLIPS)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(vod)
    assert vod.done and vod.cursor_s == 20000 and vod.chunk_video_id is None
    assert "[04:26→05:33] : 0 moments, 0 clips lancés" in sent[0]


def test_duplicate_moment_across_chunks_not_chosen_twice(session, env, cfg):
    run = new_run(session)
    vod = add_vod(session, cursor=7020)
    prev = chunk_video(session, run, vod, 3600, 7200, state=VideoState.DONE)
    proposal(session, prev, 7105, selected=True)          # choisi par la tranche précédente (passe d'avant)
    v = chunk_video(session, run, vod, 7020, 10620)
    proposal(session, v, 7110, score=9)                   # même moment revu par la tranche suivante
    proposal(session, v, 9000, score=8)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    assert [k.focus_start_s for k in passages(session, v)] == [9000]


def test_deadline_closes_tasks_without_advancing_cursor(session, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200, state=VideoState.PREANALYZING)
    enqueue(session, TaskKind.PREANALYZE, video_id=v.id)
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    session.refresh(vod)
    session.refresh(v)
    assert open_tasks(session, run) == [] and v.state == VideoState.FAILED
    assert v.error == "tranche reprise à la passe suivante"
    assert vod.cursor_s == 3600 and vod.chunk_video_id is None and vod.failures == 0   # refaite à la passe suivante
    assert run.state == "done" and run.summary["closed_tasks"] == 1
    assert "Tâches closes à l'échéance : 1" in sent[-1]


def test_failed_chunk_retried_then_skipped(session, env, cfg):
    run = new_run(session)
    vod = add_vod(session)
    chunk_video(session, run, vod, 3600, 7200, state=VideoState.FAILED)
    session.commit()
    for attempt in range(1, agent_run.MAX_FAILURES + 1):
        agent_run.tick(session, DURING + timedelta(minutes=attempt), cfg=cfg)
        session.refresh(vod)
        if attempt < agent_run.MAX_FAILURES:               # refaite aussitôt au même curseur
            assert vod.cursor_s == 3600 and vod.failures == attempt
            again = session.get(Video, vod.chunk_video_id)
            assert (again.range_start_s, again.range_end_s) == (3600, 7200)
            again.state = VideoState.FAILED
            session.commit()
    assert vod.cursor_s == 7020 and vod.failures == 0      # sautée après 3 échecs de suite
    session.refresh(run)
    assert run.summary["skipped_chunks"] == 1


def test_finishes_when_no_work_left(session, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session, cursor=16000)
    v = chunk_video(session, run, vod, 16000, 20000)
    proposal(session, v, 17000)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)              # dernière tranche : passage lancé, en cours de montage
    session.refresh(run)
    session.refresh(vod)
    assert run.state == "analyzing" and vod.done
    for t in open_tasks(session, run):
        t.state = TaskState.DONE
    session.commit()
    agent_run.tick(session, DURING + timedelta(minutes=5), cfg=cfg)
    session.refresh(run)
    assert run.state == "done" and run.finished_at == DURING + timedelta(minutes=5)
    assert "finie" in sent[-1]


def test_final_recap_and_no_social_post(session, env, cfg, sent):
    gaming = Profile(name="gaming", template=Template(name="gaming", config={"layout": "camsplit"}),
                     platforms=["tiktok"], rules={})
    session.add(gaming)
    session.flush()
    run = new_run(session)
    run.summary = {"vods": {"domingo": 1, "kaicenat": 0},
                   "streamers": {"domingo": {"chunks": 3, "seconds": 3 * 3600, "vods_done": 1, "moments": 9,
                                             "launched": 7}}}
    add_vod(session, "domingo", 2)                         # restante
    add_vod(session, "domingo", 3, done=True)
    vod = add_vod(session, "kaicenat", done=True)
    par = chunk_video(session, run, vod, 3600, 7200, state=VideoState.DONE)
    par.channel = "domingo"
    vod.chunk_video_id = None
    ready_clip(session, par)
    ready_clip(session, par)
    lost = ready_clip(session, par)
    lost.video.profile_id, lost.video.cam_box = gaming.id, []
    session.scalar(select(Render).where(Render.clip_id == lost.id)).template_id = gaming.template_id
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    assert run.state == "done" and session.scalar(select(SocialPost.id)) is None
    text = sent[-1]
    assert f"passe {run.id} finie — 2 clip(s) prêt(s)" in text
    assert ("• domingo : 3 tranche(s), 3.0 h analysées, 2 clip(s) prêt(s), 1 sans webcam ; "
            "rediffusions : 1 finie(s), 1 restante(s)") in text
    assert "Nouvelles rediffusions : domingo 1\n" in text and "kaicenat" not in text
    assert text.endswith("/fr/app/clips")


def test_legacy_scheduling_run_finishes(session, env, cfg, sent):
    run = new_run(session, state="scheduling")
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(run)
    assert run.state == "done" and session.scalar(select(SocialPost.id)) is None and len(sent) == 1


# ---- erreurs et verrous ----

def test_run_failure_isolated(session, env, cfg, sent, monkeypatch):
    bad, good = new_run(session), new_run(session)
    vg = chunk_video(session, good, add_vod(session, "kaicenat"), 3600, 7200)
    proposal(session, vg, 5000)
    tb = enqueue(session, TaskKind.PREANALYZE,
                 video_id=chunk_video(session, bad, add_vod(session), 3600, 7200, state=VideoState.PREANALYZING).id)
    session.commit()
    real = agent_run._finish

    def fake(s, run, *a, **kw):
        if run.id == bad.id:
            raise RuntimeError("panne")
        return real(s, run, *a, **kw)

    monkeypatch.setattr(agent_run, "_finish", fake)
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(bad)
    session.refresh(good)
    session.refresh(tb)
    assert bad.state == "failed" and bad.error == "panne" and bad.finished_at is not None
    assert tb.state == "failed"                            # rien d'ouvert ne survit à la passe
    assert session.scalar(select(func.count()).select_from(AgentVod).where(AgentVod.chunk_video_id.is_not(None))) == 0
    assert good.state == "done"
    assert any("passe" in t and "échec" in t and "panne" in t for t in sent)


def test_error_before_deadline_retries(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    add_vod(session)
    session.commit()
    monkeypatch.setattr(agent_run, "_fill", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("panne")))
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(run)
    assert run.state == "analyzing" and run.error is None and run.summary["last_error"] == "panne" and sent == []
    monkeypatch.undo()
    agent_run.tick(session, DURING + timedelta(minutes=5), cfg=cfg)       # retentée : la tranche part
    assert len(chunks_of(session, run)) == 1


def test_chunk_error_does_not_block_the_others(session, env, cfg, monkeypatch):
    run = new_run(session)
    bad, good = add_vod(session), add_vod(session, "kaicenat")
    vb = chunk_video(session, run, bad, 3600, 7200)
    proposal(session, vb, 5000)
    vg = chunk_video(session, run, good, 3600, 7200)
    proposal(session, vg, 5000)
    session.commit()
    real = agent_run.choose

    def choose(s, video, *a, **kw):
        if video.id == vb.id:
            raise RuntimeError("panne")
        return real(s, video, *a, **kw)
    monkeypatch.setattr(agent_run, "choose", choose)
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(bad)
    session.refresh(good)
    session.refresh(vb)
    assert vb.state == VideoState.FAILED and "panne" in vb.error and bad.failures == 1 and bad.cursor_s == 3600
    assert good.cursor_s == 7020 and len(passages(session, vg)) == 1


def test_choose_refused_counts_as_failure(session, env, cfg, monkeypatch):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200)
    proposal(session, v, 5000)
    session.commit()
    monkeypatch.setattr(agent_run, "choose", lambda *a, **kw: (_ for _ in ()).throw(ChoiceError(422, "bad_range")))
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(v)
    session.refresh(vod)
    session.refresh(run)
    assert v.state == VideoState.FAILED and "bad_range" in v.error
    assert vod.cursor_s == 3600 and vod.failures == 1 and run.state == "analyzing"


def test_locked_run_is_skipped(session, sf, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200)
    proposal(session, v, 5000)
    session.commit()
    with sf() as other:                                    # autre worker-io en train de traiter la passe
        other.execute(select(AgentRun).where(AgentRun.id == run.id).with_for_update())
        agent_run.tick(session, DURING, cfg=cfg)
        agent_run.tick(session, DEADLINE, cfg=cfg)
        other.rollback()
    session.refresh(run)
    session.refresh(v)
    assert run.state == "analyzing" and v.state == VideoState.CHOOSING and sent == []


def test_stale_alert_once_after_50_hours(session, monkeypatch):
    from clipfactory.db.models import EmailOutbox
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    now = datetime.now(timezone.utc)

    def alerts():
        return session.query(EmailOutbox).filter_by(template="admin_alert").all()

    assert agent_run.check_stale(session, now) is None and alerts() == []       # jamais de passe : rien
    run = AgentRun(state="done", started_at=now - timedelta(hours=49), deadline_at=now, summary={})
    session.add(run)
    session.commit()
    assert agent_run.check_stale(session, now) is None and alerts() == []
    alerted = agent_run.check_stale(session, now + timedelta(hours=2))
    assert alerted == run.id
    [mail] = alerts()
    assert mail.context["kind"] == "agent_stale" and "51 h" in mail.context["text"]
    session.query(EmailOutbox).delete()                                          # même sans la limite horaire
    session.commit()
    assert agent_run.check_stale(session, now + timedelta(hours=5), alerted) == run.id and alerts() == []
    get_settings.cache_clear()


def test_insufficient_credits_waits_without_failure(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    vod = add_vod(session)
    add_vod(session, "kaicenat")
    v = chunk_video(session, run, vod, 3600, 7200)
    proposal(session, v, 5000)
    session.commit()
    monkeypatch.setattr(agent_run, "choose", lambda *a, **kw: (_ for _ in ()).throw(
        ChoiceError(402, "insufficient_credits")))
    for minute in (0, 5):
        agent_run.tick(session, DURING + timedelta(minutes=minute), cfg=cfg)
    session.refresh(v)
    session.refresh(vod)
    assert v.state == VideoState.CHOOSING and vod.failures == 0 and vod.chunk_video_id == v.id
    assert len(chunks_of(session, run)) == 1                       # rien de nouveau lancé
    assert [t for t in sent if "crédits insuffisants" in t] == [sent[0]] and len(sent) == 1   # une seule alerte
    monkeypatch.undo()
    agent_run.tick(session, DURING + timedelta(minutes=10), cfg=cfg)
    session.refresh(vod)
    assert len(passages(session, v)) == 1 and vod.cursor_s == 7020


def test_launch_without_credits_stops_filling(session, env, cfg, sent, monkeypatch):
    from clipfactory.credits import InsufficientCredits
    run = new_run(session)
    add_vod(session)
    session.commit()
    monkeypatch.setattr(agent_run, "create_video", lambda *a, **kw: (_ for _ in ()).throw(
        InsufficientCredits(60, 0, "minutes")))
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(run)
    assert run.state == "analyzing" and "launch_failed" not in run.summary and "crédits insuffisants" in sent[0]


def test_launch_error_counted_once_per_vod(session, env, cfg, monkeypatch):
    run = new_run(session)
    vod = add_vod(session)
    session.commit()
    monkeypatch.setattr(agent_run, "create_video", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("base")))
    for minute in (0, 5):
        agent_run.tick(session, DURING + timedelta(minutes=minute), cfg=cfg)
    session.refresh(run)
    assert run.summary["launch_failed"] == [vod.id]


def test_streamer_login_case_insensitive(session, env, cfg):
    vod = add_vod(session, "Domingo")
    session.commit()
    run = agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    assert [c.url for c in chunks_of(session, run)] == [vod.url]


def test_moments_near_a_cut_go_to_the_chunk_where_they_are_far_from_it(session, env, cfg):
    run = new_run(session)
    vod = add_vod(session, cursor=7020)
    v = chunk_video(session, run, vod, 7020, 10620)       # tranche du milieu : 90 s rognées de chaque côté
    for start in (7090, 7100, 10500, 10520):              # milieux 7105, 7115 | 10515, 10535 ; fenêtre [7110, 10530[
        proposal(session, v, start)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    assert [k.focus_start_s for k in passages(session, v)] == [7100, 10500]


def test_first_and_last_chunks_keep_their_outer_edges(session, env, cfg):
    run = new_run(session)
    first, last = add_vod(session), add_vod(session, "kaicenat", cursor=16000)
    v1 = chunk_video(session, run, first, 3600, 7200)
    proposal(session, v1, 3600)                           # tout début de la rediffusion
    v2 = chunk_video(session, run, last, 16000, 20000)
    proposal(session, v2, 19970)                          # toute fin
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    assert len(passages(session, v1)) == 1 and len(passages(session, v2)) == 1


def test_deadline_harvests_chunks_finished_just_before(session, env, cfg):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200)
    proposal(session, v, 5000)
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(vod)
    session.refresh(run)
    assert vod.cursor_s == 7020 and vod.chunk_video_id is None and run.state == "done"
    assert len(chunks_of(session, run)) == 1                       # rien de relancé à l'échéance


def test_inaccessible_vod_is_abandoned(session, env, cfg, sent):
    run = new_run(session)
    vod = add_vod(session)
    v = chunk_video(session, run, vod, 3600, 7200, state=VideoState.FAILED)
    v.error = "vidéo inaccessible : ERROR: [twitch:vod] 123: This video is only available to subscribers"
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(vod)
    session.refresh(run)
    assert vod.done and vod.abandoned.startswith("vidéo inaccessible") and vod.cursor_s == 3600
    assert run.state == "done" and "1 abandonnée(s)" in sent[-1]


def test_old_vod_is_abandoned(session, env, cfg):
    run = new_run(session)
    old = add_vod(session, age_h=8 * 24)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(old)
    assert old.done and "7 jours" in old.abandoned and chunks_of(session, run) == []


def test_pass_started_before_chunks_is_finished(session, env, cfg, sent):
    run = AgentRun(state="analyzing", started_at=LAUNCH, deadline_at=DEADLINE, summary={"vods": {"domingo": 1}})
    session.add(run)
    session.flush()
    whole = Video(url="https://www.twitch.tv/videos/9", owner_id=session.scalar(select(AppUser.id)),
                  profile_id=session.scalar(select(Profile.id)), agent_run_id=run.id, state=VideoState.PREANALYZING,
                  channel="domingo", duration_s=40000)
    session.add(whole)
    session.flush()
    enqueue(session, TaskKind.PREANALYZE, video_id=whole.id)
    session.commit()
    agent_run.tick(session, DURING, cfg=cfg)
    session.refresh(run)
    session.refresh(whole)
    assert run.state == "done" and open_tasks(session, run) == [] and whole.error == "passe d'avant les tranches"
    assert "finie" in sent[-1]


# ---- sans échéance, arrêt à la main ----

def test_start_without_deadline_never_closes_by_time(session, env, cfg, sent):
    cfg.deadline = None
    vod = add_vod(session)
    session.commit()
    run = agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    assert run.deadline_at is None and run.state == "analyzing"
    agent_run.tick(session, LAUNCH + timedelta(days=5), cfg=cfg)
    session.refresh(run)
    session.refresh(vod)
    assert run.state == "analyzing" and vod.chunk_video_id is not None and open_tasks(session, run)
    assert agent_run.check_stale(session, LAUNCH + timedelta(days=5)) is None     # passe en cours : pas d'alerte


def test_error_without_deadline_is_retried(session, env, cfg, monkeypatch):
    run = new_run(session)
    run.deadline_at = None
    session.commit()
    monkeypatch.setattr(agent_run, "_fill", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("panne")))
    agent_run.tick(session, LAUNCH + timedelta(days=3), cfg=cfg)
    session.refresh(run)
    assert run.state == "analyzing" and run.summary["last_error"] == "panne"


def test_stop_harvests_closes_releases_and_recaps(session, env, cfg, sent):
    run = new_run(session)
    run.deadline_at = None
    done_vod, busy_vod = add_vod(session), add_vod(session, "kaicenat")
    finished = chunk_video(session, run, done_vod, 3600, 7200)
    proposal(session, finished, 5000)
    running = chunk_video(session, run, busy_vod, 3600, 7200, state=VideoState.PREANALYZING)
    enqueue(session, TaskKind.PREANALYZE, video_id=running.id)
    session.commit()
    stopped = agent_run.stop(session, DURING, cfg=cfg)
    assert stopped.id == run.id
    for o in (run, done_vod, busy_vod, running):
        session.refresh(o)
    assert run.state == "done" and run.finished_at == DURING and open_tasks(session, run) == []
    assert done_vod.cursor_s == 7020 and len(passages(session, finished)) == 1       # tranche finie : choisie
    assert busy_vod.cursor_s == 3600 and busy_vod.chunk_video_id is None              # en cours : refaite plus tard
    assert running.state == VideoState.FAILED and len(chunks_of(session, run)) == 2   # rien de nouveau lancé
    assert any(t.startswith("✂️ domingo") for t in sent) and f"passe {run.id} finie" in sent[-1]
    n = len(sent)
    assert agent_run.stop(session, DURING, cfg=cfg) is None and len(sent) == n        # idempotent


def test_deadline_config_still_closes(session, env, cfg):
    run = agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    assert run.deadline_at == DEADLINE
    vod = add_vod(session)
    session.commit()
    run.state, run.finished_at = "analyzing", None
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    session.refresh(vod)
    assert run.state == "done" and vod.cursor_s == 3600
