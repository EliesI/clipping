from datetime import datetime, timedelta, timezone

import pytest

from clipfactory import affiliates, billing
from clipfactory.db.models import AppUser, Commission, Referral, Subscription
from tests.stripe_fakes import checkout_session, event, fake_stripe, invoice, subscription  # noqa: F401

T0 = 1_790_000_000
NOW = datetime.fromtimestamp(T0, timezone.utc)


def user(s, name):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name)
    s.add(u)
    s.flush()
    return u


def customer(s, u):
    s.add(Subscription(user_id=u.id, stripe_customer_id=f"cus_{u.id}"))
    s.flush()
    return f"cus_{u.id}"


def paid(s, u, invoice_id, cents, at=T0):
    """Facture payée du client (abonnement ou pack) : webhook invoice.paid."""
    inv = invoice(invoice_id, "manual", None, f"cus_{u.id}", amount_paid=cents, paid_at=at)
    inv["parent"] = None
    billing.handle_event(s, event("invoice.paid", inv))
    return inv


@pytest.fixture
def setup(session, fake_stripe):
    s = session
    aff = affiliates.create(s, user(s, "toto"), "toto")
    client = user(s, "client")
    customer(s, client)
    return s, aff, client


def test_create_makes_a_promotion_code_and_validates(session, fake_stripe):
    s = session
    aff = affiliates.create(s, user(s, "toto"), "Toto", discount_months=3)
    assert (aff.slug, aff.code, aff.rate, aff.months, aff.stripe_promotion_code_id) == \
        ("toto", "TOTO", 25, 12, "promo_TOTO")
    assert ("create_promotion_code", "TOTO", 20, 3) in fake_stripe.calls
    without = affiliates.create(s, user(s, "lulu"), "lulu", discount_percent=0)
    assert without.stripe_promotion_code_id is None
    with pytest.raises(affiliates.AffiliateError, match="déjà"):
        affiliates.create(s, user(s, "autre"), "toto")
    with pytest.raises(affiliates.AffiliateError, match="slug"):
        affiliates.create(s, user(s, "x1"), "a b")
    with pytest.raises(affiliates.AffiliateError, match="taux"):
        affiliates.create(s, user(s, "x2"), "x2x", rate=0)


def test_link_attribution_rules(setup):
    s, aff, client = setup
    assert affiliates.attach_from_cookie(s, client, "TOTO").source == "link"
    other = affiliates.create(s, user(s, "lulu"), "lulu")
    assert affiliates.attach(s, client.id, other, "link") is None            # déjà rattaché : le premier reste
    assert affiliates.attach(s, aff.user_id, aff, "link") is None            # jamais à soi-même
    assert affiliates.attach_from_cookie(s, user(s, "x"), "inconnu") is None
    affiliates.set_status(s, aff, "paused")
    assert affiliates.attach(s, user(s, "y").id, aff, "link") is None        # en pause : plus de nouveau client
    assert fake_stripe_promo_active(aff) is False


def fake_stripe_promo_active(aff):
    return billing.api.promotion_codes[aff.stripe_promotion_code_id]["active"]


def test_manual_attribution_overrides(setup):
    s, aff, client = setup
    other = affiliates.create(s, user(s, "lulu"), "lulu")
    affiliates.attach(s, client.id, aff, "link")
    ref = affiliates.attach(s, client.id, other, "manual")
    assert (ref.affiliate_id, ref.source) == (other.id, "manual")
    with pytest.raises(affiliates.AffiliateError):
        affiliates.attach(s, aff.user_id, aff, "manual")
    assert affiliates.detach(s, client.id) and affiliates.referral_of(s, client.id) is None


def test_commission_on_each_paid_invoice_within_the_window(setup):
    s, aff, client = setup
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 2900)
    paid(s, client, "in_1", 2900)                                             # rejoué : une seule commission
    paid(s, client, "in_pack", 1899, at=T0 + 86400)                           # pack : commissionné aussi
    paid(s, client, "in_late", 2900, at=T0 + 86400 * 370)                     # au-delà de 12 mois : rien
    coms = s.query(Commission).order_by(Commission.id).all()
    assert [(c.stripe_invoice_id, c.amount_cents) for c in coms] == [("in_1", 725), ("in_pack", 475)]
    assert coms[0].available_at == NOW + timedelta(days=30)
    assert s.query(Referral).one().first_paid_at == NOW


def test_no_commission_without_referral_free_invoice_or_paused(setup):
    s, aff, client = setup
    paid(s, client, "in_0", 2900)                                             # pas rattaché
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_free", 0)
    affiliates.set_status(s, aff, "paused")
    paid(s, client, "in_paused", 2900)
    assert s.query(Commission).count() == 0


def test_lifetime_commission(setup):
    s, aff, client = setup
    aff.months = None
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 900)
    paid(s, client, "in_2", 900, at=T0 + 86400 * 800)
    assert s.query(Commission).count() == 2


def test_code_attribution_at_checkout_then_late_commission(setup, fake_stripe):
    s, aff, client = setup
    cs = checkout_session("cs_1", client.id, "plan_clippeur", mode="subscription", invoice_id="in_1")
    cs["customer"] = f"cus_{client.id}"
    cs["discounts"] = [{"coupon": None, "promotion_code": "promo_TOTO"}]
    fake_stripe.invoices["in_1"] = {**invoice("in_1", "subscription_create", "sub_1", f"cus_{client.id}",
                                              amount_paid=2320, paid_at=T0)}
    billing.handle_event(s, event("checkout.session.completed", cs))
    assert affiliates.referral_of(s, client.id).source == "code"
    assert s.query(Commission).one().amount_cents == 580                     # invoice.paid arrivé avant : rattrapée
    fake_stripe.subscriptions["sub_1"] = subscription("sub_1", f"cus_{client.id}")
    billing.handle_event(s, event("invoice.paid", fake_stripe.invoices["in_1"]))
    assert s.query(Commission).count() == 1


def test_checkout_applies_the_link_discount_once(setup, fake_stripe):
    s, aff, client = setup
    billing.checkout_url(s, client, plan="clippeur")
    assert fake_stripe.calls[-1][1]["allow_promotion_codes"] is True          # pas rattaché : saisie possible
    affiliates.attach(s, client.id, aff, "link")
    billing.checkout_url(s, client, plan="clippeur")
    params = fake_stripe.calls[-1][1]
    assert params["discounts"] == [{"promotion_code": "promo_TOTO"}] and "allow_promotion_codes" not in params
    paid(s, client, "in_1", 2320)
    s.query(Subscription).one().stripe_subscription_id = "sub_1"
    s.query(Subscription).one().status = "canceled"
    billing.checkout_url(s, client, plan="clippeur")
    assert "discounts" not in fake_stripe.calls[-1][1]                        # déjà payé une fois : plus de réduction


def refund(s, fake, invoice_id, amount, refunded, pi="pi_1"):
    fake.payment_invoices[pi] = invoice_id
    billing.handle_event(s, event("charge.refunded", {"id": "ch_1", "object": "charge", "payment_intent": pi,
                                                      "amount": amount, "amount_refunded": refunded}))


def test_refund_before_payout_reduces_the_commission(setup, fake_stripe):
    s, aff, client = setup
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 2900)
    refund(s, fake_stripe, "in_1", 2900, 1450)
    refund(s, fake_stripe, "in_1", 2900, 1450)                                 # même état : rien de plus
    assert affiliates.balance(s, aff, NOW + timedelta(days=31)).due_cents == 363
    refund(s, fake_stripe, "in_1", 2900, 2900)
    b = affiliates.balance(s, aff, NOW + timedelta(days=31))
    assert (b.due_cents, b.pending_cents) == (0, 0)
    assert affiliates.pay_manual(s, aff, None, NOW + timedelta(days=31)) is None


def test_refund_after_payout_is_taken_from_the_next_one(setup, fake_stripe):
    s, aff, client = setup
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 2900)
    paid(s, client, "in_2", 2900, at=T0 + 86400 * 30)
    p = affiliates.pay_manual(s, aff, "virement 1", NOW + timedelta(days=31))
    assert p.amount_cents == 725
    refund(s, fake_stripe, "in_1", 2900, 2900)
    later = NOW + timedelta(days=61)
    assert affiliates.balance(s, aff, later).due_cents == 0                    # 725 dus - 725 repris
    assert affiliates.pay_manual(s, aff, None, later) is None


def test_hold_period_before_payout(setup):
    s, aff, client = setup
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 2900)
    b = affiliates.balance(s, aff, NOW + timedelta(days=29))
    assert (b.pending_cents, b.due_cents) == (725, 0)
    assert affiliates.pay_manual(s, aff, None, NOW + timedelta(days=29)) is None
    p = affiliates.pay_manual(s, aff, "VIR-1", NOW + timedelta(days=30))
    assert (p.mode, p.amount_cents, p.reference) == ("manual", 725, "VIR-1")
    assert affiliates.balance(s, aff, NOW + timedelta(days=30)).paid_cents == 725


def test_auto_payout_needs_ready_account_and_minimum(setup, fake_stripe, sf):
    s, aff, client = setup
    affiliates.attach(s, client.id, aff, "link")
    for i in range(3):
        paid(s, client, f"in_{i}", 7900, at=T0 + i * 3600)                    # 3 × 19,75 € = 59,25 €
    later = NOW + timedelta(days=31)
    assert affiliates.pay_auto(s, aff, later) is None                         # pas de compte Stripe
    affiliates.connect_link(s, aff, "https://r", "https://f")
    assert affiliates.connect_status(aff) == "pending"
    assert affiliates.pay_auto(s, aff, later) is None                         # inscription pas finie
    fake_stripe.activate(aff.stripe_account_id)
    assert affiliates.connect_status(aff) == "active"
    p = affiliates.pay_auto(s, aff, later)
    assert (p.mode, p.amount_cents, p.stripe_transfer_id) == ("auto", 5925, "tr_1")
    ids = sorted(c.id for c in s.query(Commission).all())
    assert fake_stripe.transfers[0] == {"id": "tr_1", "amount": 5925, "destination": "acct_1",
                                        "key": f"clipy-payout-{aff.id}-{ids[0]}-{ids[-1]}-3-5925"}
    assert affiliates.pay_auto(s, aff, later) is None                         # plus rien de dû


def test_auto_payout_below_minimum_or_manual_mode(setup, fake_stripe):
    s, aff, client = setup
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 2900)
    affiliates.connect_link(s, aff, "https://r", "https://f")
    fake_stripe.activate(aff.stripe_account_id)
    later = NOW + timedelta(days=31)
    assert affiliates.pay_auto(s, aff, later) is None                         # 7,25 € < 50 €
    aff.payout_mode = "manual"
    assert affiliates.pay_auto(s, aff, later) is None


def test_run_auto_payouts_reports_failures(sf, fake_stripe):
    with sf() as s:
        aff = affiliates.create(s, user(s, "toto"), "toto")
        client = user(s, "client")
        customer(s, client)
        affiliates.attach(s, client.id, aff, "link")
        paid(s, client, "in_1", 79_00 * 3)
        aff.stripe_account_id = fake_stripe.create_account("toto@ex.fr", {})
        fake_stripe.activate(aff.stripe_account_id)
        s.commit()
    fake_stripe.fail_transfer = True
    done, errors = affiliates.run_auto_payouts(sf, NOW + timedelta(days=31))
    assert done == [] and "solde insuffisant" in errors[0]
    with sf() as s:
        assert affiliates.balance(s, affiliates.by_slug(s, "toto"), NOW + timedelta(days=31)).due_cents == 5925
    fake_stripe.fail_transfer = False
    done, errors = affiliates.run_auto_payouts(sf, NOW + timedelta(days=31))
    assert [p.amount_cents for p in done] == [5925] and errors == []


def test_clicks_and_stats(setup):
    s, aff, client = setup
    assert affiliates.record_click(s, "toto") and affiliates.record_click(s, "TOTO")
    assert not affiliates.record_click(s, "inconnu")
    affiliates.attach(s, client.id, aff, "link")
    paid(s, client, "in_1", 2900)
    st = affiliates.stats(s, aff, NOW)
    assert (st["signups"], st["paying"], st["pending_cents"]) == (1, 1, 725)
    assert st["clicks"] == 2
