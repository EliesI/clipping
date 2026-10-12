"""Contrôle de durée de l'ingestion (spec 2026-10-12) : la durée payée vient de la plage demandée, sinon de la durée
couverte par les clips réservés (vidéo montée directement : 2 min 30 par clip, au moins la durée d'un clip). Sans
ffmpeg."""
import pytest

from clipfactory import credits
from clipfactory.db.models import AppUser, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.media import VideoInfo
from clipfactory.pipeline.ingest import finish_ingest, paid_seconds
from clipfactory.storage import source_key


def owned(session, profile, **fields):
    u = AppUser(email="paye@ex.fr", password_hash="x", username="paye")
    session.add(u)
    session.flush()
    v = Video(profile_id=profile.id, owner_id=u.id, credits_reserved=1, **fields)
    session.add(v)
    session.flush()
    return u, v


def info(duration):
    return VideoInfo(width=96, height=64, fps=10.0, fps_str="10/1", duration=duration)


def test_paid_seconds_comes_from_the_range_or_the_clip_length(session, profile):
    _, short = owned(session, profile)
    assert paid_seconds(session, short) == 150                        # 1 clip réservé : 2 min 30
    short.range_start_s, short.range_end_s = 20.0, 95.0
    assert paid_seconds(session, short) == 75                         # plage demandée
    passage = Video(profile_id=profile.id, owner_id=short.owner_id, passage=True, credits_reserved=1,
                    range_start_s=1000.0, range_end_s=1120.0)
    assert paid_seconds(session, passage) == 120                      # passage choisi (± marge) : sa plage
    admin = Video(profile_id=profile.id, url="https://x.y/v")
    assert paid_seconds(session, admin) is None                       # ajout de l'administration : sans contrôle


def test_direct_video_pays_two_and_a_half_minutes_per_reserved_clip(session, profile):
    _, v = owned(session, profile)
    v.credits_reserved = 4                                            # vidéo de 10 min montée directement
    assert paid_seconds(session, v) == 600


@pytest.mark.parametrize("duration,ok", [(210, True), (211, False)])
def test_short_video_longer_than_a_clip_plus_a_minute_fails(session, profile, store, duration, ok):
    u, v = owned(session, profile)
    store.put_bytes(source_key(v.id), b"video")
    if ok:
        assert finish_ingest(session, v, "a" * 64, info(duration)) is True
        assert (v.duration_s, v.sha256) == (duration, "a" * 64)
    else:
        with pytest.raises(PermanentError, match="dépasse les 150 s payées"):
            finish_ingest(session, v, "a" * 64, info(duration))
        assert not store.exists(source_key(v.id))                    # source retirée


def test_range_longer_than_requested_fails(session, profile, store):
    _, v = owned(session, profile, range_start_s=600.0, range_end_s=900.0, url="https://x.y/v")
    assert finish_ingest(session, v, "b" * 64, info(360)) is True     # 300 s demandées + 60 s de tolérance
    other = Video(profile_id=profile.id, owner_id=v.owner_id, credits_reserved=1, url="https://x.y/w",
                  range_start_s=600.0, range_end_s=900.0)
    session.add(other)
    session.flush()
    with pytest.raises(PermanentError, match="dépasse les 300 s payées"):
        finish_ingest(session, other, "c" * 64, info(361))


def test_admin_video_has_no_duration_check(session, profile, store):
    v = Video(profile_id=profile.id, source_path="data/inbox/long.mp4")
    session.add(v)
    session.flush()
    assert finish_ingest(session, v, "d" * 64, info(4 * 3600)) is True


def test_duplicate_refunds_the_clip_before_any_duration_check(session, profile, store):
    u, first = owned(session, profile)
    first.sha256, first.state = "e" * 64, VideoState.DONE
    credits.grant_pack(session, u.id, credits.Quota(clips=3), "cs_paye")
    second = Video(profile_id=profile.id, owner_id=u.id, credits_reserved=1)
    session.add(second)
    session.flush()
    credits.reserve(session, u, second, 1)
    assert credits.balance(session, u.id) == (0, 2)
    assert finish_ingest(session, second, "e" * 64, info(9999)) is False
    assert second.state == VideoState.DUPLICATE and credits.balance(session, u.id) == (0, 3)
