"""Journal des événements de pilotage du choix des clips : écriture jamais bloquante, effacement avec le compte,
purge après 24 mois, version de l'algorithme."""
from datetime import datetime, timedelta, timezone

from clipfactory import feedback
from clipfactory.db.models import AppUser, Clip, FeedbackEvent, Moment, Video


def _user(s):
    u = AppUser(email="f@example.com", username="ff", password_hash="x")
    s.add(u)
    s.flush()
    return u


def test_record_writes_and_never_breaks_the_transaction(session, video):
    u = _user(session)
    assert feedback.record(session, "clip_viewed", user_id=u.id, video_id=video.id, data={"a": 1}, algo="x")
    assert not feedback.record(session, "clip_viewed", user_id=u.id, data={"bad": object()})
    session.add(AppUser(email="g@example.com", username="gg", password_hash="x"))   # transaction encore utilisable
    session.commit()
    assert session.query(FeedbackEvent).count() == 1


def test_events_follow_account_and_survive_clip_deletion(session, video):
    u = _user(session)
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    session.add(m)
    session.flush()
    c = Clip(video_id=video.id, moment_id=m.id, start_s=0, end_s=30)
    session.add(c)
    session.flush()
    feedback.record(session, "clip_ready", user_id=u.id, video_id=video.id, clip_id=c.id, moment_id=m.id)
    session.commit()
    session.delete(c)
    session.commit()
    ev = session.query(FeedbackEvent).one()
    session.refresh(ev)
    assert ev.clip_id is None and ev.video_id == video.id
    session.delete(u)
    session.commit()
    assert session.query(FeedbackEvent).count() == 0


def test_purge_after_24_months(session):
    u = _user(session)
    now = datetime.now(timezone.utc)
    session.add_all([FeedbackEvent(kind="x", user_id=u.id, at=now - timedelta(days=760), data={}),
                     FeedbackEvent(kind="x", user_id=u.id, at=now - timedelta(days=700), data={})])
    session.flush()
    assert feedback.purge(session) == 1
    assert session.query(FeedbackEvent).count() == 1


def test_recent_and_algo_version(session):
    u = _user(session)
    feedback.record(session, "clip_viewed", user_id=u.id, clip_id=None)
    assert feedback.recent(session, "clip_viewed", u.id, None, timedelta(hours=1))
    assert not feedback.recent(session, "clip_downloaded", u.id, None, timedelta(hours=1))
    assert len(feedback.algo_version().split("|")) == 3
