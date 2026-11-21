"""Passe de l'agent : lancement, choix des moments, attente et échéance, programmation et récapitulatif (faux Twitch,
faux TikTok, faux cerveau)."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from clipfactory import caption, pilotage, secretbox, social, tiktok
from clipfactory.agent import run as agent_run
from clipfactory.agent.config import AgentConfig, Streamer
from clipfactory.db.models import (OPEN_TASK_STATES, AgentRun, AppUser, Clip, Moment, Profile, Render, SocialAccount,
                                   SocialPost, Task, TaskKind, Template, Video, VideoState)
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
    return session.scalars(select(Task).where(Task.video_id.in_(vids), Task.state.in_(OPEN_TASK_STATES))).all()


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
    session.commit()
    agent_run.tick(session, DEADLINE, cfg=cfg)
    session.refresh(run)
    session.refresh(v)
    assert open_tasks(session, run) == []
    assert v.state == VideoState.FAILED and v.error == "échéance de la passe"
    assert run.state == "done" and run.summary["closed_tasks"] == 1
    assert "Tâches closes à l'échéance : 1" in sent[-1]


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
    vb, vg = parent(session, bad), parent(session, good, channel="kaicenat")
    proposal(session, vb, 5000)
    proposal(session, vg, 5000)
    tb = enqueue(session, TaskKind.INGEST, video_id=parent(session, bad, state=VideoState.PROCESSING).id)
    session.commit()
    real = agent_run.choose

    def choose(s, video, *a, **kw):
        if video.agent_run_id == bad.id:
            raise RuntimeError("panne")
        return real(s, video, *a, **kw)

    monkeypatch.setattr(agent_run, "choose", choose)
    agent_run.tick(session, LAUNCH + timedelta(hours=1), cfg=cfg)
    session.refresh(bad)
    session.refresh(good)
    session.refresh(tb)
    assert bad.state == "failed" and bad.error == "panne" and bad.finished_at is not None
    assert tb.state == "failed"                            # rien d'ouvert ne survit à la passe
    assert good.state == "analyzing"
    assert session.scalar(select(Video.id).where(Video.parent_id == vg.id)) is not None
    assert any("passe" in t and "échec" in t and "panne" in t for t in sent)
