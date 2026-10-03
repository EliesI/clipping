import threading

import pytest

from clipfactory import credits
from clipfactory.credits import InsufficientCredits, NegativeBalance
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
    return [(e.kind, e.pool, e.delta) for e in s.query(CreditEntry).filter_by(user_id=user.id).order_by(CreditEntry.id)]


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
    credits.renew(session, u.id, 10, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)
    assert credits.balance(session, u.id) == (0, 85)
    assert kinds(session, u)[-2:] == [("reserve", "monthly", -10), ("reserve", "pack", -15)]


def test_reserve_refuses_when_balance_too_low(session, profile):
    u = make_user(session)
    credits.grant_pack(session, u.id, 5, "cs_1")
    with pytest.raises(InsufficientCredits) as e:
        credits.reserve(session, u, make_video(session, profile, u), 6)
    assert (e.value.needed, e.value.available) == (6, 5)
    assert credits.balance(session, u.id) == (0, 5)


def test_unlimited_account_is_traced_without_debit(session, profile):
    u = make_user(session, unlimited=True)
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 42)
    assert credits.balance(session, u.id) == (0, 0)
    assert kinds(session, u) == [("usage_unlimited", "none", -42)]
    assert credits.refund(session, v, "échec") == 0          # rien à rendre : rien n'a été pris


def test_refund_returns_each_pool_once(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)
    assert credits.refund(session, v, "doublon") == 25
    assert credits.balance(session, u.id) == (10, 100)
    assert credits.refund(session, v, "doublon") == 0         # une seule fois par vidéo
    assert credits.balance(session, u.id) == (10, 100)


def test_refund_after_reset_returns_pack_part_only_once(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 25)                        # 10 du mois, 15 des packs
    credits.renew(session, u.id, 600, "in_2")                 # remise à zéro entre la réservation et l'échec
    assert credits.refund(session, v, "échec : ingest") == 15  # la part du mois aurait expiré
    assert credits.balance(session, u.id) == (600, 100)
    assert credits.refund(session, v, "échec : ingest") == 0
    assert credits.balance(session, u.id) == (600, 100)


def test_refund_after_reset_with_monthly_only_leaves_marker(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 10, "in_1")
    v = make_video(session, profile, u)
    credits.reserve(session, u, v, 5)
    credits.renew(session, u.id, 10, "in_2")
    assert credits.refund(session, v, "échec") == 0
    assert credits.refund(session, v, "échec") == 0
    assert [k for k in kinds(session, u) if k[0] == "refund"] == [("refund", "monthly", 0)]   # trace unique


def test_refund_of_video_without_owner_is_noop(session, profile):
    v = Video(profile_id=profile.id)
    session.add(v)
    session.flush()
    assert credits.refund(session, v, "échec") == 0


def test_renew_resets_monthly_and_is_idempotent(session):
    u = make_user(session)
    assert credits.renew(session, u.id, 600, "in_1") is True
    credits.grant_pack(session, u.id, 100, "cs_1")
    assert credits.renew(session, u.id, 600, "in_1") is False      # même facture : ignorée
    assert credits.balance(session, u.id) == (600, 100)
    assert credits.renew(session, u.id, 120, "in_2") is True       # formule inférieure au renouvellement
    assert credits.balance(session, u.id) == (120, 100)
    assert kinds(session, u)[-2:] == [("expire_monthly", "monthly", -600), ("grant_monthly", "monthly", 120)]


def test_upgrade_grants_difference_once(session):
    u = make_user(session)
    credits.renew(session, u.id, 120, "in_1")
    assert credits.upgrade(session, u.id, 120, 2000, "upgrade:evt_1") is True
    assert credits.upgrade(session, u.id, 120, 2000, "upgrade:evt_1") is False
    assert credits.upgrade(session, u.id, 2000, 600, "upgrade:evt_2") is False   # baisse : rien
    assert credits.balance(session, u.id) == (2000, 0)


@pytest.mark.parametrize("remaining, period, granted", [
    (30, 30, 1880), (29, 30, 1818), (15, 30, 940), (1, 30, 63), (-5, 30, 1880), (10, None, 1880)])
def test_upgrade_prorates_to_remaining_time(session, remaining, period, granted):
    u = make_user(session)
    credits.renew(session, u.id, 120, "in_1")
    assert credits.upgrade(session, u.id, 120, 2000, "upgrade:evt_1", remaining_s=remaining, period_s=period)
    assert credits.balance(session, u.id) == (120 + granted, 0)


def test_expire_on_cancellation_keeps_packs(session):
    u = make_user(session)
    credits.renew(session, u.id, 600, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    assert credits.expire(session, u.id, "deleted:sub_1") is True
    assert credits.expire(session, u.id, "deleted:sub_1") is False
    assert credits.balance(session, u.id) == (0, 100)
    assert kinds(session, u)[-1] == ("expire_monthly", "monthly", -600)


def test_grant_pack_is_idempotent(session):
    u = make_user(session)
    assert credits.grant_pack(session, u.id, 500, "cs_1") is True
    assert credits.grant_pack(session, u.id, 500, "cs_1") is False
    assert credits.balance(session, u.id) == (0, 500)


def test_adjust_and_negative_refused(session):
    u = make_user(session)
    credits.adjust(session, u.id, 50, "pack", "geste commercial")
    credits.adjust(session, u.id, -20, "pack", "correction")
    assert credits.balance(session, u.id) == (0, 30)
    with pytest.raises(NegativeBalance):
        credits.adjust(session, u.id, -31, "pack", "trop")
    with pytest.raises(ValueError):
        credits.adjust(session, u.id, 5, "none", "pool interdit")
    assert kinds(session, u)[-1] == ("adjust", "pack", -20)


def test_check_finds_tampered_balance(session, profile):
    u = make_user(session)
    credits.renew(session, u.id, 600, "in_1")
    credits.grant_pack(session, u.id, 100, "cs_1")
    credits.reserve(session, u, make_video(session, profile, u), 30)
    assert credits.check(session) == []
    credits.lock_balance(session, u.id).pack += 7               # écart volontaire
    session.flush()
    assert credits.check(session) == [{"user_id": u.id, "stored": (570, 107), "ledger": (570, 100)}]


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
        credits.grant_pack(s, u.id, 10, "cs_1")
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
