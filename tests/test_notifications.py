from datetime import datetime, timedelta, timezone

from clipfactory import credits
from clipfactory.credits import Quota
from clipfactory.db.models import (
    AppUser, Clip, ClipState, EmailOutbox, Moment, Subscription, Task, TaskKind, TaskState, Video, VideoState,
)
from clipfactory.notifications import monthly_quota
from clipfactory.pipeline.graph import update_video_state


def user(s, name="moi", locale="fr", notify=True):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name, locale=locale, notify_clips_ready=notify,
                email_verified_at=datetime.now(timezone.utc))
    s.add(u)
    s.flush()
    return u


def video_with_clip(s, profile, owner, state=ClipState.TO_REVIEW):
    v = Video(profile_id=profile.id, owner_id=owner.id, title="Ma vidéo", state=VideoState.PROCESSING)
    s.add(v)
    s.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=20, score=8, hook="h", reason="r", title_idea="t", flags=[],
               selected=True, prompt_version="v1")
    s.add(m)
    s.flush()
    s.add(Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=20, state=state))
    s.flush()
    return v


def sent(s, template):
    return s.query(EmailOutbox).filter_by(template=template).all()


def test_clips_ready_sent_once_even_after_rerender(session, profile):
    u = user(session, locale="en")
    v = video_with_clip(session, profile, u)
    update_video_state(session, v.id)
    assert v.state == VideoState.DONE
    [mail] = sent(session, "clips_ready")
    assert mail.to_email == "moi@ex.fr" and mail.locale == "en" and mail.context["count"] == "1"
    clip = v.clips[0]
    t = Task(kind=TaskKind.RENDER, clip_id=clip.id, payload={"chain": False})   # nouveau rendu depuis l'éditeur
    session.add(t)
    session.flush()
    update_video_state(session, v.id)
    assert v.state == VideoState.PROCESSING
    t.state = TaskState.DONE
    session.flush()
    update_video_state(session, v.id)
    assert v.state == VideoState.DONE and len(sent(session, "clips_ready")) == 1


def test_clips_ready_respects_setting_and_needs_clips(session, profile):
    quiet = user(session, "calme", notify=False)
    update_video_state(session, video_with_clip(session, profile, quiet).id)
    empty = user(session, "vide")
    update_video_state(session, video_with_clip(session, profile, empty, state=ClipState.AUTO_REJECTED).id)
    assert sent(session, "clips_ready") == []


def subscribe(s, u, period_end):
    s.add(Subscription(user_id=u.id, stripe_customer_id=f"cus_{u.id}", stripe_subscription_id=f"sub_{u.id}",
                       plan="decouverte", status="active", current_period_end=period_end))
    s.flush()


def reserve(s, profile, u, amount, unit=credits.CLIPS):
    v = Video(profile_id=profile.id, owner_id=u.id)
    s.add(v)
    s.flush()
    credits.reserve(s, u, v, amount, unit)


def test_low_credits_once_per_period(session, profile):
    u = user(session, locale="en")
    end1 = datetime(2026, 11, 12, tzinfo=timezone.utc)
    subscribe(session, u, end1)
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_1")
    credits.grant_pack(session, u.id, Quota(clips=20), "cs_1")
    reserve(session, profile, u, 27)            # reste 3 ≥ 3 (10 % de 30)
    assert sent(session, "low_credits") == []
    reserve(session, profile, u, 1)             # reste 2 < 3
    [mail] = sent(session, "low_credits")
    assert mail.locale == "en"
    assert mail.context["remaining"] == "2 clips and 4 h of analysis"
    assert mail.context["quota"] == "30 clips and 4 h of analysis"
    assert mail.context["pack"] == "20 clips and 0 min of analysis"
    reserve(session, profile, u, 1)             # toujours bas : pas de second e-mail cette période
    reserve(session, profile, u, 230, credits.MINUTES)
    assert len(sent(session, "low_credits")) == 1
    sub = session.query(Subscription).one()
    sub.current_period_end = end1 + timedelta(days=30)
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_2")   # nouvelle période
    reserve(session, profile, u, 28)
    assert len(sent(session, "low_credits")) == 2


def test_low_credits_on_analysis_minutes_alone(session, profile):
    u = user(session)
    subscribe(session, u, datetime(2026, 11, 12, tzinfo=timezone.utc))
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_1")
    reserve(session, profile, u, 216, credits.MINUTES)     # reste 24 = 10 % de 240 : pas encore bas
    assert sent(session, "low_credits") == []
    reserve(session, profile, u, 1, credits.MINUTES)       # reste 23 min, les clips sont intacts
    [mail] = sent(session, "low_credits")
    assert mail.context["remaining"] == "30 clips et 23 min d'analyse"


def test_monthly_quota_per_unit_after_upgrade_and_unlimited_never_alerts(session, profile):
    u = user(session)
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_1")
    credits.upgrade(session, u.id, Quota(30, 240), Quota(70, 600), "sub_up_1")
    assert monthly_quota(session, u.id) == 70
    assert monthly_quota(session, u.id, credits.MINUTES) == 600
    boss = user(session, "boss")
    boss.unlimited = True
    subscribe(session, boss, datetime(2026, 11, 12, tzinfo=timezone.utc))
    reserve(session, profile, boss, 500)
    reserve(session, profile, boss, 5000, credits.MINUTES)
    assert sent(session, "low_credits") == []
