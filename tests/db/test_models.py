from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from clipfactory.db.models import (
    GPU_KINDS, IO_KINDS, AppUser, Clip, ClipMetadata, ClipState, CreditBalance, CreditEntry, EmailOutbox, EmailToken,
    Moment, RateHit, Subscription, Task, TaskKind, TaskState, Video, VideoState,
)


def test_video_defaults(video):
    assert video.state == VideoState.QUEUED
    assert video.created_at is not None


def _user(session, name):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name)
    session.add(u)
    session.flush()
    return u


def test_sha256_unique_per_owner(session, profile):
    a, b = _user(session, "aaa"), _user(session, "bbb")
    session.add_all([Video(profile_id=profile.id, owner_id=a.id, sha256="f" * 64),
                     Video(profile_id=profile.id, owner_id=b.id, sha256="f" * 64)])
    session.flush()                                   # même fichier, deux comptes : accepté
    session.add(Video(profile_id=profile.id, owner_id=a.id, sha256="f" * 64))
    with pytest.raises(IntegrityError):
        session.flush()


def test_new_columns_defaults(session, profile):
    u = _user(session, "ccc")
    v = Video(profile_id=profile.id, owner_id=u.id)
    session.add(v)
    session.flush()
    session.refresh(u)
    session.refresh(v)
    assert u.unlimited is False
    assert (v.range_start_s, v.range_end_s, v.credits_reserved) == (None, None, 0)


def test_stripe_ref_is_unique_when_present(session):
    u = _user(session, "ddd")
    session.add_all([CreditEntry(user_id=u.id, delta=1, pool="pack", kind="adjust"),
                     CreditEntry(user_id=u.id, delta=1, pool="pack", kind="adjust")])
    session.flush()                                   # sans référence : autant qu'on veut
    session.add_all([CreditEntry(user_id=u.id, delta=1, pool="pack", kind="grant_pack", stripe_ref="cs_1"),
                     CreditEntry(user_id=u.id, delta=1, pool="pack", kind="grant_pack", stripe_ref="cs_1")])
    with pytest.raises(IntegrityError):
        session.flush()


def test_account_deletion_cascades_to_credits(session):
    u = _user(session, "eee")
    session.add_all([CreditBalance(user_id=u.id, monthly=1, pack=2),
                     CreditEntry(user_id=u.id, delta=3, pool="pack", kind="adjust"),
                     Subscription(user_id=u.id, stripe_customer_id="cus_x")])
    session.flush()
    session.delete(u)
    session.flush()
    assert session.query(CreditEntry).count() == 0 and session.query(Subscription).count() == 0


def test_clip_metadata_unique_per_platform(session, video):
    m = Moment(video_id=video.id, start_s=1, end_s=30, score=8, hook="h", reason="r", title_idea="t",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=1, end_s=30)
    session.add(clip)
    session.flush()
    session.add_all([ClipMetadata(clip_id=clip.id, platform="tiktok", description="a", hashtags=[]),
                     ClipMetadata(clip_id=clip.id, platform="tiktok", description="b", hashtags=[])])
    with pytest.raises(IntegrityError):
        session.commit()


def test_task_defaults_and_kinds(session, video):
    t = Task(kind=TaskKind.INGEST, video_id=video.id)
    session.add(t)
    session.commit()
    assert t.state == TaskState.PENDING and t.attempts == 0 and t.payload == {}
    assert GPU_KINDS | IO_KINDS == set(TaskKind) and not GPU_KINDS & IO_KINDS
    assert TaskKind.RENDER in GPU_KINDS and TaskKind.SELECT in IO_KINDS


def test_clip_default_state(session, video):
    m = Moment(video_id=video.id, start_s=0, end_s=20, score=7, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=20)
    session.add(c)
    session.commit()
    assert c.state == ClipState.ANALYZING


def test_new_account_columns_defaults(session):
    u = AppUser(email="neuf@ex.fr", password_hash="x", username="neuf")
    session.add(u)
    session.flush()
    session.refresh(u)
    assert u.email_verified_at is None and u.terms_accepted_at is None and u.terms_version is None
    assert u.notify_clips_ready is True


def test_email_token_hash_unique_and_cascade(session):
    u = AppUser(email="jeton@ex.fr", password_hash="x", username="jeton")
    session.add(u)
    session.flush()
    later = datetime.now(timezone.utc) + timedelta(hours=1)
    session.add(EmailToken(user_id=u.id, purpose="verify", token_hash="h" * 64, expires_at=later))
    session.flush()
    session.add(EmailToken(user_id=u.id, purpose="reset", token_hash="h" * 64, expires_at=later))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()
    u = AppUser(email="jeton@ex.fr", password_hash="x", username="jeton")
    session.add(u)
    session.flush()
    session.add(EmailToken(user_id=u.id, purpose="verify", token_hash="k" * 64, expires_at=later))
    session.add(EmailOutbox(to_email=u.email, template="verify_email", locale="fr", context={"link": "x"}))
    session.add(RateHit(bucket="signup_ip", key="203.0.113.7"))
    session.flush()
    session.delete(u)
    session.flush()
    assert session.query(EmailToken).count() == 0
    assert session.query(EmailOutbox).count() == 1 and session.query(RateHit).count() == 1   # sans lien au compte
    row = session.query(EmailOutbox).one()
    assert row.attempts == 0 and row.sent_at is None and row.context == {"link": "x"}
