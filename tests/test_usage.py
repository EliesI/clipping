from datetime import date, timedelta

import pytest

from clipfactory import credits, landing, usage
from clipfactory.credits import MINUTES, Quota
from clipfactory.db.models import AppUser, Clip, Moment, Subscription, UsageCost, Video
from clipfactory.queue import utcnow


def test_video_rows_and_totals(session, profile):
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    credits.grant_pack(session, u.id, Quota(clips=100, minutes=600), "cs_1")
    ok = Video(profile_id=profile.id, owner_id=u.id, title="Bonne", minutes_reserved=12)
    bad = Video(profile_id=profile.id, owner_id=u.id, title="Ratée", minutes_reserved=5, state="failed")
    old = Video(profile_id=profile.id, owner_id=u.id, title="Ancienne", minutes_reserved=1,
                created_at=utcnow() - timedelta(days=40))
    session.add_all([ok, bad, old])
    session.flush()
    credits.reserve(session, u, ok, 12, MINUTES)
    credits.reserve(session, u, bad, 5, MINUTES)
    credits.refund(session, bad, "échec")
    for state in ("to_review", "approved", "auto_rejected"):
        m = Moment(video_id=ok.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
                   selected=True, prompt_version="v")
        session.add(Clip(video_id=ok.id, moment=m, start_s=0, end_s=30, state=state))
    session.add_all([
        UsageCost(video_id=ok.id, user_id=u.id, kind="transcribe", duration_ms=120_000, gpu_eur=0.02, brain_eur=0),
        UsageCost(video_id=ok.id, user_id=u.id, kind="select", duration_ms=60_000, gpu_eur=0, brain_eur=0.15,
                  brain_model="claude-opus-5-5", brain_input_tokens=30_000, brain_output_tokens=2_000)])
    session.flush()
    rows = usage.video_rows(session, u.id, since=date.today() - timedelta(days=7))
    assert [r["title"] for r in rows] == ["Bonne", "Ratée"]
    good = rows[0]
    assert (good["minutes"], good["reserved"], good["refunded"], good["clips"]) == (12, 12, 0, 2)
    assert (good["gpu_s"], good["gpu_eur"], good["brain_eur"], good["total_eur"]) == (120.0, 0.02, 0.15, 0.17)
    assert (rows[1]["reserved"], rows[1]["refunded"]) == (5, 5)
    t = usage.totals(rows)
    assert (t["minutes"], t["reserved"], t["refunded"], t["total_eur"]) == (17, 17, 5, 0.17)
    assert len(usage.video_rows(session, u.id)) == 3                       # sans date : tout
    acc = usage.account_rows(session)
    assert acc == [{"email": "a@ex.fr", "is_unlimited": False, "videos": 3, **usage.totals(usage.video_rows(session, u.id))}]


def test_unlimited_account_shows_what_it_would_have_paid(session, profile):
    u = AppUser(email="vip@ex.fr", password_hash="x", username="vip", unlimited=True)
    session.add(u)
    session.flush()
    v = Video(profile_id=profile.id, owner_id=u.id, minutes_reserved=30)
    session.add(v)
    session.flush()
    credits.reserve(session, u, v, 30, MINUTES)
    row = usage.video_rows(session, u.id)[0]
    assert (row["minutes"], row["reserved"], row["unlimited_minutes"]) == (30, 0, 30)


def test_margin_rows_per_plan(session, profile, monkeypatch):
    monkeypatch.setattr(landing, "load_landing", lambda config_dir: landing.Landing())   # 10, 29 et 59 €
    users = {}
    for name, plan, status, extra in [("a", "clippeur", "active", {}), ("b", "clippeur", "past_due", {}),
                                      ("test", "pro", "active", {"exclude_from_stats": True}),
                                      ("vip", "decouverte", "active", {"unlimited": True}),
                                      ("parti", "pro", "canceled", {})]:
        u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=f"u{name}", **extra)
        session.add(u)
        session.flush()
        session.add(Subscription(user_id=u.id, stripe_customer_id=f"cus_{u.id}", plan=plan, status=status))
        v = Video(profile_id=profile.id, owner_id=u.id)
        session.add(v)
        session.flush()
        users[name] = (u, v)
    u, v = users["a"]
    session.add_all([
        UsageCost(video_id=v.id, user_id=u.id, kind="render", duration_ms=1, gpu_eur=1.0, brain_eur=1.9),
        UsageCost(video_id=v.id, user_id=u.id, kind="render", duration_ms=1, gpu_eur=50, brain_eur=0,
                  created_at=utcnow() - timedelta(days=40))])                       # hors période
    for name in ("test", "vip", "parti"):
        u, v = users[name]
        session.add(UsageCost(video_id=v.id, user_id=u.id, kind="render", duration_ms=1, gpu_eur=9, brain_eur=0))
    session.flush()
    rows = {r["plan"]: r for r in usage.margin_rows(session, 30)}
    assert rows["clippeur"] == {"plan": "clippeur", "subscribers": 2, "revenue_eur": 58.0, "cost_eur": 2.9,
                                "margin": 0.95, "worst_user_margin": 0.9}
    assert rows["decouverte"] == rows["decouverte"] | {"subscribers": 0, "revenue_eur": 0, "margin": None,
                                                       "worst_user_margin": None}
    assert rows["pro"]["subscribers"] == 0 and rows["pro"]["cost_eur"] == 0
    assert usage.margin_rows(session, 15)[1]["revenue_eur"] == pytest.approx(29.0)
