"""Indicateurs de pilotage (`clip stats`) sur des événements fabriqués."""
from datetime import datetime, timedelta, timezone

import pytest

from clipfactory import stats
from clipfactory.db.models import AppUser, FeedbackEvent


def _user(s, email, excluded=False):
    u = AppUser(email=email, username=email.split("@")[0][:20], password_hash="x", exclude_from_stats=excluded)
    s.add(u)
    s.flush()
    return u


def _screen(s, u, checked_ranks, prechecked_ranks=(), manual=0, n=5):
    props = [{"moment_id": None, "rank": r, "score": 8, "prechecked": r in prechecked_ranks,
              "checked": r in checked_ranks, "sources": [], "start_s": r * 10, "end_s": r * 10 + 30}
             for r in range(1, n + 1)]
    s.add(FeedbackEvent(kind="choice_made", user_id=u.id, algo="A",
                        data={"proposals": props, "manual": [{"start_s": 0, "end_s": 30}] * manual, "range": [None, None]}))


def _fill(s, u):
    _screen(s, u, checked_ranks={1, 2}, prechecked_ranks={1, 3}, manual=2)          # 1 cochée d'office laissée (3)
    _screen(s, u, checked_ranks={1, 8}, n=8 - 3)                                     # 5 propositions (le rang 8 n'existe pas)
    old = datetime.now(timezone.utc) - timedelta(days=10)
    for cid in (1, 2, 3):
        s.add(FeedbackEvent(kind="clip_ready", user_id=u.id, clip_id=None, algo="A", at=old,
                            data={"duration_s": 30, "clip": cid}))
    s.add(FeedbackEvent(kind="clip_downloaded", user_id=u.id, data={"clip": 1}))
    s.add(FeedbackEvent(kind="clip_edited", user_id=u.id, data={"start_delta_s": 2, "end_delta_s": -1, "render_n": 1}))
    s.flush()


def test_rates_on_made_up_events(session):
    _fill(session, _user(session, "a@example.com"))
    _fill(session, _user(session, "moi@example.com", excluded=True))                  # compte exclu : ignoré
    st = stats.compute(session, datetime.now(timezone.utc) - timedelta(days=30))["toutes"]
    assert st["proposals"] == 10 and st["checked_rate"] == pytest.approx(0.3)
    assert st["checked_rate_by_rank"]["1-3"] == pytest.approx(3 / 6)
    assert st["prechecked_unchecked_rate"] == pytest.approx(0.5)
    assert st["manual_per_10"] == pytest.approx(2.0) and st["screens_with_manual_rate"] == pytest.approx(0.5)
    assert st["clips_ready"] == 3 and st["edited"] == 1 and st["start_delta_median"] == 2
    assert st["users"] == 1


def test_clip_rates_per_algo_version(session):
    """Lectures, téléchargements et retouches rattachés à la version du clip ; un clip livré deux fois (QA après une
    retouche) compte une fois."""
    u = _user(session, "c@example.com")
    old = datetime.now(timezone.utc) - timedelta(days=10)
    for cid, algo in ((101, "A"), (102, "A"), (103, "A"), (201, "B")):
        session.add(FeedbackEvent(kind="clip_ready", user_id=u.id, clip_id=None, algo=algo, at=old,
                                  data={"clip": cid}))
    session.flush()
    # clip_id réels : FK vers clip ; on passe par des clips fabriqués
    from clipfactory.db.models import Clip, Moment, Profile, Template, Video
    tpl = Template(name="t-stats", config={})
    prof = Profile(name="p-stats", template=tpl, platforms=[], rules={})
    v = Video(url="https://x.y/s", profile=prof)
    session.add(v)
    session.flush()
    clips = {}
    for cid in (101, 102, 103, 201):
        m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
                   selected=True, prompt_version="v")
        session.add(m)
        session.flush()
        c = Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=30)
        session.add(c)
        session.flush()
        clips[cid] = c.id
    for ev in session.query(FeedbackEvent).filter_by(kind="clip_ready"):
        ev.clip_id = clips[ev.data["clip"]]
    session.add(FeedbackEvent(kind="clip_ready", user_id=u.id, clip_id=clips[101], algo="A", data={}))   # doublon
    session.add(FeedbackEvent(kind="clip_downloaded", user_id=u.id, clip_id=clips[101], data={}))
    session.add(FeedbackEvent(kind="clip_downloaded", user_id=u.id, clip_id=clips[102], data={}))
    session.add(FeedbackEvent(kind="clip_viewed", user_id=u.id, clip_id=clips[201], data={}))
    session.add(FeedbackEvent(kind="clip_edited", user_id=u.id, clip_id=clips[101],
                              data={"start_delta_s": 1, "end_delta_s": 0, "render_n": 1}))
    session.flush()
    res = stats.compute(session, datetime.now(timezone.utc) - timedelta(days=30))
    assert res["toutes"]["clips_ready"] == 4
    assert res["A"]["clips_ready"] == 3 and res["A"]["downloaded_rate"] == pytest.approx(2 / 3)
    assert res["A"]["edited_rate"] == pytest.approx(1 / 3) and res["A"]["never_used_7d_rate"] == pytest.approx(1 / 3)
    assert res["B"]["viewed_rate"] == 1 and res["B"]["downloaded_rate"] == 0


def test_empty_base_gives_zeros(session):
    st = stats.compute(session, datetime.now(timezone.utc) - timedelta(days=30))["toutes"]
    assert st["proposals"] == 0 and st["checked_rate"] == 0 and st["users"] == 0
    assert stats.render_text({"toutes": st})


def test_cli_show_and_exclude(sf, session, monkeypatch):
    from typer.testing import CliRunner

    from clipfactory import cli
    from clipfactory.db import session as dbsession
    monkeypatch.setattr(dbsession, "session_factory", lambda: sf)
    _fill(session, _user(session, "b@example.com"))
    session.commit()
    runner = CliRunner()
    out = runner.invoke(cli.app, ["stats", "show"])
    assert out.exit_code == 0 and "propositions cochées" in out.output
    assert '"toutes"' in runner.invoke(cli.app, ["stats", "show", "--json"]).output
    assert runner.invoke(cli.app, ["stats", "exclude", "b@example.com"]).exit_code == 0
    assert runner.invoke(cli.app, ["stats", "exclude", "nobody@example.com"]).exit_code == 1
    with sf() as s:
        assert s.query(AppUser).filter_by(email="b@example.com").one().exclude_from_stats
