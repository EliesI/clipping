"""Passe de l'agent : lancement, choix des moments, attente et échéance, programmation et récapitulatif (faux Twitch,
faux TikTok, faux cerveau)."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import or_, select

from clipfactory import caption, pilotage, secretbox, social, tiktok
from clipfactory.agent import run as agent_run, schedule
from clipfactory.agent.config import AgentConfig, Streamer
from clipfactory.db.models import (OPEN_TASK_STATES, AgentRun, AppUser, Clip, Moment, Profile, Render, SocialAccount,
                                   SocialPost, Task, TaskKind, Template, Video, VideoState)
from clipfactory.errors import QuotaExceeded
from clipfactory.moments_choice import ChoiceError
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import transcript_key
from tests.helpers import FakeBrain, put_json

GAME = "Grand Theft Auto VI"
LAUNCH = datetime(2026, 11, 21, 0, 0, tzinfo=timezone.utc)        # 01:00 à Paris
DEADLINE = datetime(2026, 11, 21, 10, 0, tzinfo=timezone.utc)      # 11:00 à Paris
CREATOR = tiktok.Creator(nickname="Clipy", username="clipy.fr", avatar_url=None,
                         privacy_options=["PUBLIC_TO_EVERYONE", "SELF_ONLY"], comment_disabled=False,
                         duet_disabled=False, stitch_disabled=False, max_duration_s=600)
# créneaux de 12:00, 17:00, 19:00, 21:00 à Paris (UTC+1) sur deux jours
SLOTS = [datetime(2026, 11, d, h, 0, tzinfo=timezone.utc) for d in (21, 22) for h in (11, 16, 18, 20)]


class FakeTwitch:
    def archives(self, login, first=20):
        return []


@pytest.fixture
def cfg():
    return AgentConfig(owner_email="o@clipy.fr", game=GAME, slots=["12:00", "17:00", "19:00", "21:00"],
                       streamers=[Streamer(login="domingo", lang="fr"), Streamer(login="kaicenat", lang="en")])


@pytest.fixture
def sent(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(pilotage, "_start", out.extend)
    return out


@pytest.fixture
def env(session, monkeypatch, store, sent):
    monkeypatch.setenv("CF_TOKEN_KEY", secretbox.new_key())
    monkeypatch.setenv("CF_TIKTOK_AUDITED", "1")
    get_settings.cache_clear()
    monkeypatch.setattr(tiktok, "creator_info", lambda token, **kw: CREATOR)
    responses = [{"hook": "Il craque", "hashtags": ["#gta6"], "warning": None}] * 30
    monkeypatch.setattr(caption, "get_brain", lambda *a, **kw: FakeBrain(responses))
    owner = AppUser(email="o@clipy.fr", username="clipy", unlimited=True, locale="fr")
    session.add(owner)
    session.add(Profile(name="twitch", template=Template(name="classic", config={}), platforms=["tiktok"], rules={}))
    session.flush()
    session.add(SocialAccount(user_id=owner.id, platform="tiktok", external_id="open-1",
                              access_token=secretbox.seal("acces"), refresh_token=secretbox.seal("renouv"),
                              access_expires_at=DEADLINE + timedelta(days=1),
                              refresh_expires_at=DEADLINE + timedelta(days=300)))
    session.commit()
    yield owner
    get_settings.cache_clear()


def new_run(session, state="analyzing", dry_run=False) -> AgentRun:
    run = AgentRun(state=state, started_at=LAUNCH, deadline_at=DEADLINE, dry_run=dry_run,
                   summary={"vods": {"domingo": 2, "kaicenat": 2}})
    session.add(run)
    session.flush()
    return run


def parent(session, run, channel="domingo", state=VideoState.CHOOSING) -> Video:
    v = Video(url=f"https://www.twitch.tv/videos/{channel}{run.id}", owner_id=session.scalar(select(AppUser.id)),
              profile_id=session.scalar(select(Profile.id)), agent_run_id=run.id, state=state, channel=channel,
              title="Rediff", duration_s=20000, range_start_s=3600, range_end_s=20000, kind="gaming")
    session.add(v)
    session.flush()
    return v


def proposal(session, video, start, score=8.0) -> Moment:
    m = Moment(video_id=video.id, start_s=start, end_s=start + 30, score=score, hook="", reason="", title_idea="T",
               flags=[], selected=False, prompt_version="propose/v1", proposal=True)
    session.add(m)
    session.flush()
    return m


def ready_clip(session, par, score=8.0, title="Le moment") -> Clip:
    kid = Video(url=par.url, owner_id=par.owner_id, profile_id=par.profile_id, parent_id=par.id, passage=True,
                agent_run_id=par.agent_run_id, state=VideoState.DONE, channel=par.channel, title=par.title)
    session.add(kid)
    session.flush()
    m = Moment(video_id=kid.id, start_s=0, end_s=20, score=score, hook="", reason="", title_idea=title, flags=[],
               selected=True, prompt_version="select/v1")
    c = Clip(video_id=kid.id, moment=m, start_s=0.0, end_s=20.0, state="to_review")
    session.add(c)
    session.flush()
    tpl = session.scalar(select(Template).where(Template.name == "classic"))
    session.add(Render(clip_id=c.id, template_id=tpl.id, path=f"clips/{c.id}/r.mp4", duration_s=20.0, size_bytes=1))
    put_json(transcript_key(kid.id), {"language": "fr", "duration": 20, "segments": [],
                                      "words": [{"w": " gg", "s": 1.0, "e": 1.5, "p": 0.9}]})
    return c


def open_tasks(session, run):
    vids = select(Video.id).where(Video.agent_run_id == run.id)
    clips = select(Clip.id).where(Clip.video_id.in_(vids))
    return session.scalars(select(Task).where(or_(Task.video_id.in_(vids), Task.clip_id.in_(clips)),
                                              Task.state.in_(OPEN_TASK_STATES))).all()


def test_start_refuses_when_active(session, env, cfg):
    new_run(session)
    session.commit()
    with pytest.raises(agent_run.AgentBusy):
        agent_run.start(session, LAUNCH, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})


def test_start_without_vods_goes_to_scheduling(session, env, cfg):
    run = agent_run.start(session, LAUNCH, dry_run=True, cfg=cfg, twitch=FakeTwitch(), probe=lambda u: {})
    assert run.state == "scheduling" and run.deadline_at == DEADLINE and run.dry_run
    assert run.summary["vods"] == {"domingo": 0, "kaicenat": 0}


def test_tick_chooses_moments(session, env, cfg):
    run = new_run(session)
    v = parent(session, run)
    proposal(session, v, 100, score=9)                    # hors du passage du jeu
    for i, start in enumerate((4000, 5000, 6000, 7000)):
        proposal(session, v, start, score=5 + i)
    empty = parent(session, run, channel="kaicenat")
    proposal(session, empty, 50)
    session.commit()
    agent_run.tick(session, LAUNCH + timedelta(hours=1), cfg=cfg)
    kids = session.scalars(select(Video).where(Video.parent_id == v.id).order_by(Video.focus_start_s)).all()
    assert [k.focus_start_s for k in kids] == [5000, 6000, 7000]
    assert {k.agent_run_id for k in kids} == {run.id}
    session.refresh(v)
    session.refresh(empty)
    assert v.state == VideoState.DONE and empty.state == VideoState.DONE
    assert session.scalar(select(Video.id).where(Video.parent_id == empty.id)) is None
    session.refresh(run)
    assert run.state == "analyzing"                       # ingestion des passages en file


def test_tick_waits_for_open_tasks(session, env, cfg):
    run = new_run(session)
    v = parent(session, run, state=VideoState.PROCESSING)
    enqueue(session, TaskKind.INGEST, video_id=v.id)
    session.commit()
    agent_run.tick(session, DEADLINE - timedelta(minutes=5), cfg=cfg)
    session.refresh(run)
    assert run.state == "analyzing" and len(open_tasks(session, run)) == 1


def test_tick_deadline_closes_open_tasks(session, env, cfg, sent):
    run = new_run(session)
    v = parent(session, run, state=VideoState.PROCESSING)
    enqueue(session, TaskKind.INGEST, video_id=v.id)
    p = parent(session, run, channel="kaicenat", state=VideoState.DONE)
    clip = ready_clip(session, p)
    clip.video.state = VideoState.PROCESSING
    enqueue(session, TaskKind.RENDER, clip_id=clip.id)
    session.commit()
    assert len(open_tasks(session, run)) == 2
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    session.refresh(v)
    session.refresh(clip.video)
    assert open_tasks(session, run) == []
    assert v.state == VideoState.FAILED and v.error == "échéance de la passe"
    assert clip.video.state == VideoState.FAILED
    assert run.state == "done" and run.summary["closed_tasks"] == 2
    assert "Tâches closes à l'échéance : 2" in sent[-1]


def _ready_world(session, run, per_parent=2):
    clips = []
    for channel in ("domingo", "kaicenat", "domingo", "kaicenat"):
        p = parent(session, run, channel=channel, state=VideoState.DONE)
        p.url += f"-{p.id}"
        clips += [ready_clip(session, p, score=9 - len(clips) * 0.1, title=f"{channel} {len(clips)}")
                  for _ in range(per_parent)]
    return clips


def test_scheduling_creates_posts(session, env, cfg, sent):
    run = new_run(session)
    _ready_world(session, run)
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    posts = session.scalars(select(SocialPost).order_by(SocialPost.scheduled_at)).all()
    assert len(posts) == 8
    assert [p.scheduled_at for p in posts] == SLOTS
    assert all(p.mode == "direct" and p.privacy == "PUBLIC_TO_EVERYONE" and p.brand_organic and p.scheduled
               and p.allow_comment and p.allow_duet and p.allow_stitch for p in posts)
    assert all("Clipy (clipy.fr)" in p.caption for p in posts)
    by_clip = {c.id: c for c in session.scalars(select(Clip))}
    streamers = [by_clip[p.clip_id].video.channel for p in posts]
    assert all(a != b for a, b in zip(streamers, streamers[1:]))          # jamais deux fois le même d'affilée
    assert all(("clip made with Clipy" in p.caption) == (by_clip[p.clip_id].video.channel == "kaicenat")
               for p in posts)
    session.refresh(run)
    assert run.state == "done" and run.summary["empty_slots"] == 0
    assert sent[-1].count("\n• ") == 8 and "/fr/app/clips/" in sent[-1] and "21/11 12:00" in sent[-1]


def test_scheduling_dry_run(session, env, cfg, sent):
    run = new_run(session, dry_run=True)
    _ready_world(session, run)
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    assert session.scalar(select(SocialPost.id)) is None
    session.refresh(run)
    assert run.state == "done" and len(run.summary["scheduled"]) == 8
    assert "essai" in sent[-1] and sent[-1].count("\n• ") == 8


def test_scheduling_fewer_clips(session, env, cfg, sent):
    run = new_run(session)
    p = parent(session, run, state=VideoState.DONE)
    ready_clip(session, p)
    ready_clip(session, p)
    q = parent(session, run, channel="kaicenat", state=VideoState.DONE)
    ready_clip(session, q)
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    posts = session.scalars(select(SocialPost).order_by(SocialPost.scheduled_at)).all()
    assert [p.scheduled_at for p in posts] == SLOTS[:3]
    assert "5 créneaux vides" in sent[-1]


def test_scheduling_zero_clips_alerts(session, env, cfg, sent):
    run = new_run(session, state="scheduling")
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    assert run.state == "done" and run.summary["empty_slots"] == 8
    assert "Aucun clip prêt" in sent[-1] and "8 créneaux vides" in sent[-1]


def test_post_error_uses_spare(session, env, cfg, sent, monkeypatch):
    cfg = cfg.model_copy(update={"clips_per_run": 2, "spares": 2})
    run = new_run(session)
    clips = _ready_world(session, run, per_parent=1)
    session.commit()
    real = social.create_post

    def create_post(s, user, clip, *a, **kw):
        if clip.id == clips[0].id:
            raise social.PostRefused("too_long", "clip trop long")
        return real(s, user, clip, *a, **kw)

    monkeypatch.setattr(social, "create_post", create_post)
    agent_run.tick(session, DEADLINE, cfg=cfg)
    posts = session.scalars(select(SocialPost).order_by(SocialPost.scheduled_at)).all()
    assert [p.clip_id for p in posts] == [clips[1].id, clips[2].id]
    assert [p.scheduled_at for p in posts] == SLOTS[:2]
    session.refresh(run)
    assert run.summary["empty_slots"] == 0 and "clip trop long" in run.summary["errors"][0]
    assert "Erreurs (1)" in sent[-1]


def test_scheduling_unaudited_does_not_publish(session, env, cfg, sent, monkeypatch):
    monkeypatch.setenv("CF_TIKTOK_AUDITED", "0")
    get_settings.cache_clear()
    run = new_run(session)
    _ready_world(session, run, per_parent=1)
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    assert session.scalar(select(SocialPost.id)) is None
    assert "non auditée" in sent[-1] and "(non publié)" in sent[-1]


def test_run_failure_isolated(session, env, cfg, sent, monkeypatch):
    bad, good = new_run(session), new_run(session)
    vg = parent(session, good, channel="kaicenat")
    proposal(session, vg, 5000)
    tb = enqueue(session, TaskKind.INGEST, video_id=parent(session, bad, state=VideoState.PROCESSING).id)
    session.commit()
    real = schedule.schedule

    def fake(s, run, *a, **kw):
        if run.id == bad.id:
            raise RuntimeError("panne")
        return real(s, run, *a, **kw)

    monkeypatch.setattr(schedule, "schedule", fake)
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(bad)
    session.refresh(good)
    session.refresh(tb)
    assert bad.state == "failed" and bad.error == "panne" and bad.finished_at is not None
    assert tb.state == "failed"                            # rien d'ouvert ne survit à la passe
    assert good.state == "done"
    assert session.scalar(select(Video.id).where(Video.parent_id == vg.id)) is not None
    assert any("passe" in t and "échec" in t and "panne" in t for t in sent)


def test_error_before_deadline_retries(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    v = parent(session, run)
    proposal(session, v, 5000)
    task = enqueue(session, TaskKind.INGEST, video_id=parent(session, run, state=VideoState.PROCESSING).id)
    session.commit()
    monkeypatch.setattr(agent_run, "choose", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("panne")))
    agent_run.tick(session, LAUNCH + timedelta(hours=1), cfg=cfg)
    session.refresh(run)
    session.refresh(task)
    assert run.state == "analyzing" and run.error is None and run.summary["last_error"] == "panne"
    assert run.summary["vods"] == {"domingo": 2, "kaicenat": 2}
    assert task.state == "pending" and sent == []
    monkeypatch.undo()
    agent_run.tick(session, LAUNCH + timedelta(hours=2), cfg=cfg)       # retentée : le choix passe
    assert session.scalar(select(Video.id).where(Video.parent_id == v.id)) is not None


def test_choose_conflict_leaves_parent(session, env, cfg, monkeypatch):
    run = new_run(session)
    v = parent(session, run)
    proposal(session, v, 5000)
    w = parent(session, run, channel="kaicenat")
    proposal(session, w, 5000)
    session.commit()

    def choose(s, video, *a, **kw):
        raise ChoiceError(409, "not_choosing") if video.id == v.id else ChoiceError(422, "bad_range")

    monkeypatch.setattr(agent_run, "choose", choose)
    agent_run.tick(session, LAUNCH + timedelta(hours=1), cfg=cfg)
    session.refresh(v)
    session.refresh(w)
    session.refresh(run)
    assert v.state == VideoState.CHOOSING and v.error is None         # choisie par un autre worker : rien écrit
    assert w.state == VideoState.FAILED and "bad_range" in w.error
    assert run.state != "failed"


@pytest.mark.parametrize("state", ["analyzing", "scheduling"])
def test_locked_run_is_skipped(session, sf, env, cfg, sent, state):
    run = new_run(session, state=state)
    v = parent(session, run)
    proposal(session, v, 5000)
    _ready_world(session, run, per_parent=1)
    session.commit()
    with sf() as other:                                    # autre worker-io en train de traiter la passe
        other.execute(select(AgentRun).where(AgentRun.id == run.id).with_for_update())
        agent_run.tick(session, DEADLINE, cfg=cfg)
        other.rollback()
    session.refresh(run)
    session.refresh(v)
    assert run.state == state and v.state == VideoState.CHOOSING
    assert session.scalar(select(SocialPost.id)) is None and sent == []


def test_recap_one_empty_slot(session, env, cfg, sent):
    cfg = cfg.model_copy(update={"clips_per_run": 2})
    run = new_run(session)
    ready_clip(session, parent(session, run, state=VideoState.DONE))
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    assert "1 créneau vide" in sent[-1] and "créneaux" not in sent[-1]


def test_scheduling_skips_gaming_clips_without_webcam(session, env, cfg, sent):
    cfg = cfg.model_copy(update={"clips_per_run": 2, "spares": 0})
    gaming = Profile(name="gaming", template=Template(name="gaming", config={"layout": "camsplit"}),
                     platforms=["tiktok"], rules={})
    session.add(gaming)
    session.flush()
    run = new_run(session)
    p = parent(session, run, state=VideoState.DONE)
    lost, found, plain = ready_clip(session, p, score=9), ready_clip(session, p, score=8), ready_clip(session, p, 7)
    for clip, box in ((lost, []), (found, [0, 430, 392, 222])):
        clip.video.profile_id, clip.video.cam_box = gaming.id, box
        session.scalar(select(Render).where(Render.clip_id == clip.id)).template_id = gaming.template_id
    session.commit()
    assert [c.clip_id for c in schedule.candidates(session, run)] == [found.id, plain.id]
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    assert {p["clip_id"] for p in run.summary["scheduled"]} == {found.id, plain.id}
    assert run.summary["no_webcam"] == 1 and "1 clip écarté : webcam introuvable" in sent[-1]


def _quota(*a, **kw):
    raise QuotaExceeded(DEADLINE + timedelta(hours=1), "débit maximum du cerveau atteint")


def test_scheduling_quota_retries_before_first_slot(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    _ready_world(session, run)
    session.commit()
    real = caption.generate
    monkeypatch.setattr(caption, "generate", _quota)
    agent_run.tick(session, DEADLINE, cfg=cfg)                       # 1er créneau 11:00 UTC, relance jusqu'à 10:45
    session.refresh(run)
    assert run.state == "scheduling" and run.error is None and "débit" in run.summary["last_error"]
    assert session.scalar(select(SocialPost.id)) is None and sent == []
    monkeypatch.setattr(caption, "generate", real)
    agent_run.tick(session, DEADLINE + timedelta(minutes=5), cfg=cfg)
    session.refresh(run)
    assert run.state == "done" and len(session.scalars(select(SocialPost)).all()) == 8


def test_scheduling_quota_too_late_finishes(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    _ready_world(session, run)
    session.commit()
    real, calls = caption.generate, []

    def generate(*a, **kw):
        calls.append(1)
        return real(*a, **kw) if len(calls) <= 2 else _quota()

    monkeypatch.setattr(caption, "generate", generate)
    agent_run.tick(session, DEADLINE + timedelta(minutes=46), cfg=cfg)
    session.refresh(run)
    assert run.state == "done" and len(run.summary["scheduled"]) == 2 and run.summary["empty_slots"] == 6
    assert len(calls) == 3                                           # arrêt au premier refus du débit
    assert "Programmation arrêtée" in sent[-1] and "débit" in sent[-1]


def test_scheduling_tiktok_outage_retries_then_finishes(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    _ready_world(session, run, per_parent=1)
    session.commit()

    def down(token, **kw):
        raise tiktok.TikTokError("informations du créateur refusé (HTTP 503, sans code)", retry=True)

    monkeypatch.setattr(tiktok, "creator_info", down)
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    assert run.state == "scheduling" and "HTTP 503" in run.summary["last_error"] and sent == []
    agent_run.tick(session, DEADLINE + timedelta(minutes=46), cfg=cfg)  # trop tard : programmé sans publication
    session.refresh(run)
    assert run.state == "done" and session.scalar(select(SocialPost.id)) is None
    assert "(non publié)" in sent[-1] and "trop tard pour réessayer" in sent[-1]


def test_refreshed_token_survives_rollback(session, env, cfg, sent, monkeypatch):
    acc = session.scalar(select(SocialAccount))
    acc.access_expires_at = DEADLINE                                  # expiré : renouvelé à la programmation
    run = new_run(session)
    _ready_world(session, run, per_parent=1)
    session.commit()
    monkeypatch.setattr(tiktok, "refresh", lambda *a: tiktok.Tokens("neuf", "renouv2", "open-1", 86400,
                                                                     86400 * 300, "video.publish"))

    def down(token, **kw):
        assert token == "neuf"
        raise tiktok.TikTokError("informations du créateur : réseau (ConnectError)", retry=True)

    monkeypatch.setattr(tiktok, "creator_info", down)
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    assert run.state == "scheduling"                                  # programmation annulée, retentée
    session.refresh(acc)
    assert secretbox.open_(acc.access_token) == "neuf" and secretbox.open_(acc.refresh_token) == "renouv2"


def test_recap_ready_clips_all_failed(session, env, cfg, sent, monkeypatch):
    run = new_run(session)
    _ready_world(session, run, per_parent=1)
    session.commit()
    monkeypatch.setattr(social, "create_post", lambda *a, **kw: (_ for _ in ()).throw(
        social.PostRefused("too_long", "clip trop long")))
    agent_run.tick(session, DEADLINE, cfg=cfg)
    assert "4 clip(s) prêt(s), aucun publié (erreurs)" in sent[-1] and "Aucun clip prêt" not in sent[-1]


def test_concurrent_start_waits_then_busy(session, sf, env, cfg):
    import threading
    from sqlalchemy import func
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


def test_stale_alert_once_after_50_hours(session, monkeypatch):
    from clipfactory.db.models import EmailOutbox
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


def test_scheduling_quota_51_min_after_deadline_finishes(session, env, cfg, sent, monkeypatch):
    run = new_run(session, state="scheduling")
    _ready_world(session, run)
    session.commit()
    monkeypatch.setattr(caption, "generate", _quota)
    agent_run.tick(session, DEADLINE + timedelta(minutes=51), cfg=cfg)   # 1er créneau fixe 11:00, relance finie à 10:45
    session.refresh(run)
    assert run.state == "done" and run.summary["scheduled"] == [] and run.summary["past_slots"] == 0
    assert "Programmation arrêtée" in sent[-1]


def test_scheduling_hard_stop_six_hours_after_deadline(session, env, cfg, sent, monkeypatch):
    run = new_run(session, state="scheduling")
    _ready_world(session, run)
    session.commit()

    def down(token, **kw):
        raise tiktok.TikTokError("informations du créateur refusé (HTTP 503, sans code)", retry=True)

    monkeypatch.setattr(tiktok, "creator_info", down)
    agent_run.tick(session, DEADLINE + timedelta(hours=6), cfg=cfg)      # 16:00 UTC : 11:00 et 16:00 passés
    session.refresh(run)
    assert run.state == "done" and run.summary["past_slots"] == 2
    assert [p["at"] for p in run.summary["scheduled"]] == [a.isoformat() for a in SLOTS[2:]]
    assert "2 créneaux passés, abandonnés" in sent[-1] and "plus de 6 h après l'échéance" in sent[-1]


def test_start_probes_with_twitch_cookies(session, env, cfg, monkeypatch):
    # seul l'agent lit les rediffs réservées aux abonnés (cookies Twitch du propriétaire), jamais les clients
    from clipfactory.api import videos
    calls = []
    monkeypatch.setattr(videos, "probe_url", lambda url, **kw: calls.append((url, kw)) or {})
    monkeypatch.setattr(agent_run, "discover", lambda s, run, cfg, twitch, probe, now: probe("u") and [])
    agent_run.start(session, LAUNCH, dry_run=True, cfg=cfg, twitch=FakeTwitch())
    assert calls == [("u", {"twitch_auth": True})]
