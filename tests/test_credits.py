import threading

import pytest

from clipfactory import credits
from clipfactory.credits import CLIPS, MINUTES, InsufficientCredits, NegativeBalance, Quota
from clipfactory.db.models import AppUser, CreditEntry, Video


def make_user(s, name="moi", unlimited=False):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name, unlimited=unlimited)
    s.add(u)
    s.flush()
    return u


def make_video(s, profile, user):
    v = Video(profile_id=profile.id, owner_id=user.id)
    s.add(v)
    s.flush()
    return v


def kinds(s, user):
    rows = s.query(CreditEntry).filter_by(user_id=user.id).order_by(CreditEntry.id)
    return [(e.kind, e.unit, e.pool, e.delta) for e in rows]


def test_minutes_for_bounds():
    assert credits.minutes_for(0) == 1
    assert credits.minutes_for(10) == 1
    assert credits.minutes_for(60.0) == 1
    assert credits.minutes_for(60.001) == 2
    assert credits.minutes_for(59.9999) == 1
    assert credits.minutes_for(3600) == 60
    assert credits.minutes_for(7200.0000001) == 120       # bruit de calcul flottant : pas de minute en trop


def test_reserve_takes_monthly_then_pack(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=10, minutes=60), "in_1")
    credits.grant_pack(session, u.id, Quota(clips=20, minutes=300), "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)
    assert credits.balance(session, u.id, CLIPS) == (0, 5)
    assert credits.balance(session, u.id, MINUTES) == (60, 300)            # l'autre unité n'est pas touchée
    credits.reserve(session, u, v, 100, MINUTES)
    assert credits.balance(session, u.id, MINUTES) == (0, 260)
    assert kinds(session, u)[-4:] == [("reserve", "clips", "monthly", -10), ("reserve", "clips", "pack", -15),
                                      ("reserve", "minutes", "monthly", -60), ("reserve", "minutes", "pack", -40)]


def test_reserve_refuses_when_balance_too_low(session, profile):
    u = make_user(session)
    credits.grant_pack(session, u.id, Quota(clips=50, minutes=5), "cs_1")
    with pytest.raises(InsufficientCredits) as e:
        credits.reserve(session, u, make_video(session, profile, u), 6, MINUTES)
    assert (e.value.needed, e.value.available, e.value.unit) == (6, 5, MINUTES)
    assert credits.balance(session, u.id, MINUTES) == (0, 5)
    assert credits.balance(session, u.id, CLIPS) == (0, 50)


def test_unlimited_account_is_traced_without_debit(session, profile):
    u = make_user(session, unlimited=True)
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 42, MINUTES)
    credits.reserve(session, u, v, 3)
    assert credits.balance(session, u.id, CLIPS) == credits.balance(session, u.id, MINUTES) == (0, 0)
    assert kinds(session, u) == [("usage_unlimited", "minutes", "none", -42),
                                 ("usage_unlimited", "clips", "none", -3)]
    assert credits.refund(session, v, "échec") == 0          # rien à rendre : rien n'a été pris


def test_refund_returns_each_unit_and_pool_once(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=10, minutes=60), "in_1")
    credits.grant_pack(session, u.id, Quota(clips=20, minutes=300), "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 100, MINUTES)
    credits.reserve(session, u, v, 15)
    assert credits.refund(session, v, "doublon") == 115
    assert credits.balance(session, u.id, CLIPS) == (10, 20)
    assert credits.balance(session, u.id, MINUTES) == (60, 300)
    assert credits.refund(session, v, "doublon") == 0         # une seule fois par vidéo
    assert credits.balance(session, u.id, MINUTES) == (60, 300)
    assert credits.check(session) == []


def test_refund_after_reset_returns_pack_part_only_once(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=5, minutes=10), "in_1")
    credits.grant_pack(session, u.id, Quota(clips=20, minutes=100), "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25, MINUTES)                # 10 du mois, 15 des packs
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_2")   # remise à zéro avant l'échec
    assert credits.refund(session, v, "échec : ingest") == 15  # la part du mois aurait expiré
    assert credits.balance(session, u.id, MINUTES) == (240, 100)
    assert credits.refund(session, v, "échec : ingest") == 0
    assert credits.balance(session, u.id, MINUTES) == (240, 100)


def test_refund_after_reset_with_monthly_only_leaves_marker(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=10, minutes=10), "in_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 5)
    credits.renew(session, u.id, Quota(clips=10, minutes=10), "in_2")
    assert credits.refund(session, v, "échec") == 0
    assert credits.refund(session, v, "échec") == 0
    assert [k for k in kinds(session, u) if k[0] == "refund"] == [("refund", "clips", "monthly", 0)]   # trace unique


def test_refund_of_video_without_owner_is_noop(session, profile):
    v = Video(profile_id=profile.id)
    session.add(v)
    session.flush()
    assert credits.refund(session, v, "échec") == 0


def test_renew_resets_monthly_of_both_units_and_is_idempotent(session):
    u = make_user(session)
    assert credits.renew(session, u.id, Quota(clips=70, minutes=600), "in_1") is True
    credits.grant_pack(session, u.id, Quota(clips=20), "cs_1")
    assert credits.renew(session, u.id, Quota(clips=70, minutes=600), "in_1") is False      # même facture : ignorée
    assert credits.balance(session, u.id, CLIPS) == (70, 20)
    assert credits.balance(session, u.id, MINUTES) == (600, 0)
    assert credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_2") is True  # formule inférieure
    assert credits.balance(session, u.id, CLIPS) == (30, 20)
    assert credits.balance(session, u.id, MINUTES) == (240, 0)
    assert kinds(session, u)[-4:] == [("expire_monthly", "clips", "monthly", -70),
                                      ("grant_monthly", "clips", "monthly", 30),
                                      ("expire_monthly", "minutes", "monthly", -600),
                                      ("grant_monthly", "minutes", "monthly", 240)]
    refs = {e.stripe_ref for e in session.query(CreditEntry).filter_by(user_id=u.id)}
    assert {"in_2", "in_2:expire", "in_2:minutes", "in_2:minutes:expire"} <= refs


def test_upgrade_grants_difference_of_each_unit_once(session):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_1")
    assert credits.upgrade(session, u.id, Quota(30, 240), Quota(145, 1200), "upgrade:evt_1") is True
    assert credits.upgrade(session, u.id, Quota(30, 240), Quota(145, 1200), "upgrade:evt_1") is False
    assert credits.upgrade(session, u.id, Quota(145, 1200), Quota(70, 600), "upgrade:evt_2") is False   # baisse : rien
    assert credits.balance(session, u.id, CLIPS) == (145, 0)
    assert credits.balance(session, u.id, MINUTES) == (1200, 0)


def test_upgrade_grants_only_the_unit_that_grows(session):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=70, minutes=600), "in_1")
    assert credits.upgrade(session, u.id, Quota(70, 600), Quota(70, 1200), "upgrade:evt_1") is True
    assert credits.balance(session, u.id, CLIPS) == (70, 0)
    assert credits.balance(session, u.id, MINUTES) == (1200, 0)
    assert kinds(session, u)[-1] == ("grant_monthly", "minutes", "monthly", 600)


@pytest.mark.parametrize("remaining, period, clips, minutes", [
    (30, 30, 115, 960), (29, 30, 112, 928), (15, 30, 58, 480), (1, 30, 4, 32), (-5, 30, 115, 960),
    (10, None, 115, 960)])
def test_upgrade_prorates_to_remaining_time(session, remaining, period, clips, minutes):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=30, minutes=240), "in_1")
    assert credits.upgrade(session, u.id, Quota(30, 240), Quota(145, 1200), "upgrade:evt_1",
                           remaining_s=remaining, period_s=period)
    assert credits.balance(session, u.id, CLIPS) == (30 + clips, 0)
    assert credits.balance(session, u.id, MINUTES) == (240 + minutes, 0)


def test_expire_on_cancellation_keeps_packs(session):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=70, minutes=600), "in_1")
    credits.grant_pack(session, u.id, Quota(clips=20, minutes=300), "cs_1")
    assert credits.expire(session, u.id, "deleted:sub_1") is True
    assert credits.expire(session, u.id, "deleted:sub_1") is False
    assert credits.balance(session, u.id, CLIPS) == (0, 20)
    assert credits.balance(session, u.id, MINUTES) == (0, 300)
    assert kinds(session, u)[-2:] == [("expire_monthly", "clips", "monthly", -70),
                                      ("expire_monthly", "minutes", "monthly", -600)]


def test_grant_pack_is_idempotent_and_skips_empty_unit(session):
    u = make_user(session)
    assert credits.grant_pack(session, u.id, Quota(clips=20), "cs_1") is True
    assert credits.grant_pack(session, u.id, Quota(clips=20), "cs_1") is False
    assert credits.grant_pack(session, u.id, Quota(minutes=300), "cs_2") is True
    assert credits.balance(session, u.id, CLIPS) == (0, 20)
    assert credits.balance(session, u.id, MINUTES) == (0, 300)
    assert kinds(session, u) == [("grant_pack", "clips", "pack", 20), ("grant_pack", "minutes", "pack", 300)]
    assert [e.stripe_ref for e in session.query(CreditEntry).order_by(CreditEntry.id)] == ["cs_1", "cs_2:minutes"]


@pytest.mark.parametrize("grant", [
    lambda s, uid: credits.grant_pack(s, uid, Quota(minutes=300), "cs_1"),
    lambda s, uid: credits.upgrade(s, uid, Quota(70, 600), Quota(70, 1200), "upgrade:evt_1")])
def test_minutes_only_grant_replay_is_ignored(session, grant):
    # seule la référence « :minutes » est écrite : le rejeu doit quand même être reconnu
    u = make_user(session)
    assert grant(session, u.id) is True
    assert grant(session, u.id) is False


def test_adjust_and_negative_refused(session):
    u = make_user(session)
    credits.adjust(session, u.id, 50, "pack", "geste commercial")
    credits.adjust(session, u.id, -20, "pack", "correction")
    credits.adjust(session, u.id, 90, "monthly", "geste", MINUTES)
    assert credits.balance(session, u.id, CLIPS) == (0, 30)
    assert credits.balance(session, u.id, MINUTES) == (90, 0)
    with pytest.raises(NegativeBalance):
        credits.adjust(session, u.id, -31, "pack", "trop")
    with pytest.raises(NegativeBalance):
        credits.adjust(session, u.id, -1, "pack", "trop", MINUTES)
    with pytest.raises(ValueError):
        credits.adjust(session, u.id, 5, "none", "pool interdit")
    with pytest.raises(ValueError):
        credits.adjust(session, u.id, 5, "pack", "unité inconnue", "heures")
    assert kinds(session, u)[-1] == ("adjust", "minutes", "monthly", 90)


def test_check_finds_tampered_balance_on_four_columns(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, Quota(clips=70, minutes=600), "in_1")
    credits.grant_pack(session, u.id, Quota(clips=20, minutes=300), "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 30)
    credits.reserve(session, u, v, 120, MINUTES)
    assert credits.check(session) == []
    credits.lock_balance(session, u.id).minutes_pack += 7               # écart volontaire
    session.flush()
    assert credits.check(session) == [{"user_id": u.id, "stored": (40, 20, 480, 307), "ledger": (40, 20, 480, 300)}]


def test_history_is_paginated_newest_first(session):
    u = make_user(session)
    for i in range(25):
        credits.adjust(session, u.id, 1, "pack", f"n{i}")
    rows, more = credits.history(session, u.id, 1)
    assert len(rows) == 20 and more is True and rows[0].note == "n24"
    rows, more = credits.history(session, u.id, 2)
    assert len(rows) == 5 and more is False and rows[-1].note == "n0"


def test_concurrent_reservations_never_exceed_balance(sf, profile):
    with sf() as s:
        u = make_user(s)
        credits.grant_pack(s, u.id, Quota(clips=10), "cs_1")
        va, vb = make_video(s, profile, u), make_video(s, profile, u)
        s.commit()
        uid, a_id, b_id = u.id, va.id, vb.id
    outcome = []

    def other():
        with sf() as b:
            try:
                credits.reserve(b, b.get(AppUser, uid), b.get(Video, b_id), 6)
                b.commit()
                outcome.append("réservé")
            except InsufficientCredits as e:
                b.rollback()
                outcome.append(e.available)

    a = sf()
    t = threading.Thread(target=other)
    try:
        credits.reserve(a, a.get(AppUser, uid), a.get(Video, a_id), 6)   # verrou pris, pas encore validé
        t.start()
        t.join(0.5)
        assert t.is_alive()                 # la seconde session attend le verrou du solde
        a.commit()
    finally:
        a.rollback()                        # échec du test : le verrou ne bloque pas le TRUNCATE du test suivant
        a.close()
        if t.is_alive() or t.ident is not None:
            t.join(5)
    assert outcome == [4]
    with sf() as s:
        assert credits.balance(s, uid) == (0, 4)
        assert credits.check(s) == []
