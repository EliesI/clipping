from datetime import timedelta

from clipfactory import pricing
from clipfactory.db.models import AppUser, Subscription, Video
from clipfactory.queue import utcnow


def user_with(s, profile, plan=None, unlimited=False, used_s=0):
    u = AppUser(email=f"{plan}{unlimited}@ex.fr", password_hash="x", username=f"u{plan}{unlimited}", unlimited=unlimited)
    s.add(u)
    s.flush()
    if plan:
        s.add(Subscription(user_id=u.id, stripe_customer_id=f"cus_{u.id}", plan=plan, status="active",
                           current_period_end=utcnow() + timedelta(days=10)))
    if used_s:
        s.add(Video(profile_id=profile.id, owner_id=u.id, preanalysis_s=used_s))
        s.add(Video(profile_id=profile.id, owner_id=u.id, preanalysis_s=99999,       # période précédente : ignorée
                    created_at=utcnow() - timedelta(days=40)))
    s.flush()
    return u


def test_included_hours_then_one_credit_per_two_minutes(session, profile):
    u = user_with(session, profile, plan="decouverte", used_s=3600)      # 1 h sur 1 h 30
    assert pricing.preanalysis_left_s(session, u) == 1800
    assert pricing.preanalysis_cost(session, u, 1800) == (1800, 0)
    assert pricing.preanalysis_cost(session, u, 1800 + 61) == (1800, 1)  # 1 min 1 s hors forfait → 1 crédit
    assert pricing.preanalysis_cost(session, u, 1800 + 300) == (1800, 3)


def test_packs_only_pay_everything_and_unlimited_pays_nothing(session, profile):
    assert pricing.preanalysis_cost(session, user_with(session, profile), 3600) == (0, 30)
    assert pricing.preanalysis_cost(session, user_with(session, profile, unlimited=True), 3600) == (3600, 0)


def test_failed_or_empty_search_gives_the_hours_back(session, profile):
    u = user_with(session, profile, plan="decouverte")
    session.add_all([Video(profile_id=profile.id, owner_id=u.id, preanalysis_s=3000, state="failed"),
                     Video(profile_id=profile.id, owner_id=u.id, preanalysis_s=3000, state="no_clips")])
    session.flush()
    assert pricing.preanalysis_left_s(session, u) == 5400
