from datetime import date, timedelta

from clipfactory import credits, usage
from clipfactory.db.models import AppUser, Clip, Moment, UsageCost, Video
from clipfactory.queue import utcnow


def test_video_rows_and_totals(session, profile):
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    credits.grant_pack(session, u.id, 100, "cs_1")
    ok = Video(profile_id=profile.id, owner_id=u.id, title="Bonne", credits_reserved=12)
    bad = Video(profile_id=profile.id, owner_id=u.id, title="Ratée", credits_reserved=5, state="failed")
    old = Video(profile_id=profile.id, owner_id=u.id, title="Ancienne", credits_reserved=1,
                created_at=utcnow() - timedelta(days=40))
    session.add_all([ok, bad, old])
    session.flush()
    credits.reserve(session, u, ok, 12)
    credits.reserve(session, u, bad, 5)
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
    v = Video(profile_id=profile.id, owner_id=u.id, credits_reserved=30)
    session.add(v)
    session.flush()
    credits.reserve(session, u, v, 30)
    row = usage.video_rows(session, u.id)[0]
    assert (row["minutes"], row["reserved"], row["unlimited_minutes"]) == (30, 0, 30)
