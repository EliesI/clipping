import pytest
import stripe

from clipfactory import billing, credits
from clipfactory.db.models import AppUser, StripeEvent, Subscription
from clipfactory.settings import get_settings
from tests.stripe_fakes import (  # noqa: F401  (fake_stripe est une fixture)
    PRICE, WEBHOOK_SECRET, checkout_session, event, fake_stripe, invoice, signed, subscription,
)


def make_user(s, name="moi", locale="fr"):
    u = AppUser(email=f"{name}@ex.fr", password_hash="x", username=name, locale=locale)
    s.add(u)
    s.flush()
    return u


def subscribe(s, fake, user, plan="clippeur", sub_id="sub_1"):
    """Client créé par Checkout, abonnement payé : le webhook invoice.paid (création) arrive."""
    row = Subscription(user_id=user.id, stripe_customer_id=f"cus_{user.id}")
    s.add(row)
    s.flush()
    fake.subscriptions[sub_id] = subscription(sub_id, row.stripe_customer_id, plan)
    assert billing.handle_event(s, event("invoice.paid", invoice(f"in_{sub_id}_1", "subscription_create", sub_id,
                                                                 row.stripe_customer_id)))
    return row


def updated(s, fake, row, **sub):
    fake.subscriptions[row.stripe_subscription_id] = subscription(row.stripe_subscription_id, row.stripe_customer_id,
                                                                  **sub)
    return billing.handle_event(s, event("customer.subscription.updated",
                                         fake.subscriptions[row.stripe_subscription_id]))


def test_catalog_reads_credits_and_caches_ten_minutes(fake_stripe):
    cat = billing.catalog(now=1000.0)
    assert {k: p.credits for k, p in cat.items()} == {"plan_decouverte": 120, "plan_clippeur": 600, "plan_pro": 2000,
                                                      "pack_100": 100, "pack_500": 500, "pack_1500": 1500}
    assert cat["pack_500"].amount_cents == 1899 and cat["plan_pro"].key == "pro" and cat["pack_100"].key == "100"
    billing.catalog(now=1000.0 + 599)
    assert fake_stripe.calls.count(("list_prices",)) == 1
    billing.catalog(now=1000.0 + 601)
    assert fake_stripe.calls.count(("list_prices",)) == 2


def test_catalog_errors(fake_stripe):
    fake_stripe.prices = [p for p in fake_stripe.prices if p["lookup_key"] != "pack_1500"]
    with pytest.raises(billing.BillingError, match="pack_1500"):
        billing.catalog()
    fake_stripe.prices = [dict(p) for p in PRICE.values()]
    fake_stripe.prices[0]["metadata"] = {}
    with pytest.raises(billing.BillingError, match="credits"):
        billing.catalog()


def test_without_secret_key_stripe_is_unavailable(monkeypatch):
    monkeypatch.setenv("CF_STRIPE_SECRET_KEY", "")
    get_settings.cache_clear()
    billing.clear_cache()
    with pytest.raises(billing.BillingUnavailable, match="CF_STRIPE_SECRET_KEY"):
        billing.catalog()
    get_settings.cache_clear()


def test_checkout_plan_creates_customer_once(session, fake_stripe):
    u = make_user(session, locale="en")
    assert billing.checkout_url(session, u, plan="clippeur") == "https://checkout.stripe.test/cs_1"
    billing.checkout_url(session, u, plan="pro")
    assert fake_stripe.customers == 1 and ("create_customer", u.email, u.id) in fake_stripe.calls
    p = fake_stripe.sessions["cs_1"]
    assert p["mode"] == "subscription" and p["customer"] == "cus_1" and p["locale"] == "en"
    assert p["line_items"] == [{"price": "price_plan_clippeur", "quantity": 1}]
    assert p["success_url"] == "http://localhost:3010/en/app/billing/success?session_id={CHECKOUT_SESSION_ID}"
    assert p["cancel_url"] == "http://localhost:3010/en/app/settings?onglet=billing"
    assert p["subscription_data"] == {"metadata": {"user_id": str(u.id)}}
    assert p["metadata"] == {"user_id": str(u.id), "lookup_key": "plan_clippeur"}
    assert session.query(Subscription).one().stripe_customer_id == "cus_1"


def test_plan_and_pack_rules(session, fake_stripe):
    u = make_user(session)
    with pytest.raises(billing.SubscriptionRequired):
        billing.checkout_url(session, u, pack="100")
    row = subscribe(session, fake_stripe, u)
    with pytest.raises(billing.AlreadySubscribed):
        billing.checkout_url(session, u, plan="pro")
    url = billing.checkout_url(session, u, pack="500")
    p = fake_stripe.sessions[url.rsplit("/", 1)[1]]
    assert p["mode"] == "payment" and p["customer"] == f"cus_{u.id}"
    assert p["invoice_creation"] == {"enabled": True, "invoice_data": {"footer": billing.FOOTER}}
    assert "payment_method_types" not in p      # refusé par Stripe : les moyens se règlent dans le tableau de bord
    row.status = "past_due"
    with pytest.raises(billing.SubscriptionRequired):
        billing.checkout_url(session, u, pack="100")
    with pytest.raises(billing.AlreadySubscribed):
        billing.checkout_url(session, u, plan="decouverte")


def test_cancel_for_deletion(session, fake_stripe):
    u = make_user(session)
    billing.cancel_for_deletion(session, u.id)                         # pas de client : rien à résilier
    row = subscribe(session, fake_stripe, u)
    billing.cancel_for_deletion(session, u.id)
    assert fake_stripe.calls[-1] == ("cancel_subscription", "sub_1")
    row.status = "canceled"
    calls = len(fake_stripe.calls)
    billing.cancel_for_deletion(session, u.id)
    assert len(fake_stripe.calls) == calls


def test_portal_url(session, fake_stripe):
    u = make_user(session)
    with pytest.raises(billing.NoCustomer):
        billing.portal_url(session, u)
    subscribe(session, fake_stripe, u)
    assert billing.portal_url(session, u) == f"https://billing.stripe.test/cus_{u.id}"
    assert fake_stripe.calls[-1] == ("create_portal", f"cus_{u.id}",
                                     "http://localhost:3010/fr/app/settings?onglet=billing", None)
    conf = billing.setup_portal()
    billing.portal_url(session, u)
    assert fake_stripe.calls[-1][3] == conf


def test_signature_is_verified(fake_stripe):
    evt = event("invoice.paid", invoice("in_1", "subscription_cycle"))
    body, sig = signed(evt)
    assert billing.construct(body, sig)["id"] == evt["id"]
    with pytest.raises(stripe.SignatureVerificationError):
        billing.construct(body, signed(evt, secret="whsec_autre")[1])
    with pytest.raises(stripe.SignatureVerificationError):
        billing.construct(body, signed(evt, timestamp=1)[1])            # trop ancien : rejoué
    with pytest.raises((stripe.SignatureVerificationError, ValueError)):
        billing.construct(body, "pas une signature")


def test_without_webhook_secret_webhooks_are_unavailable(monkeypatch):
    monkeypatch.setenv("CF_STRIPE_WEBHOOK_SECRET", "")
    get_settings.cache_clear()
    body, sig = signed(event("invoice.paid", {}))
    with pytest.raises(billing.BillingUnavailable):
        billing.construct(body, sig)
    get_settings.cache_clear()


def test_subscription_created_grants_monthly_once(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    assert (row.plan, row.status, row.stripe_subscription_id) == ("clippeur", "active", "sub_1")
    assert row.current_period_end.year == 2026 and row.pending_plan is None
    assert credits.balance(session, u.id) == (600, 0)
    replay = event("invoice.paid", invoice("in_sub_1_1", "subscription_create", "sub_1", row.stripe_customer_id),
                   event_id="evt_meme")
    assert billing.handle_event(session, replay) is True                # autre événement, même facture : ignorée
    assert billing.handle_event(session, replay) is False               # même événement : déjà traité
    assert credits.balance(session, u.id) == (600, 0)
    assert session.query(StripeEvent).filter_by(id="evt_meme").count() == 1


def test_renewal_resets_monthly_keeps_packs(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    credits.grant_pack(session, u.id, 100, "cs_x")
    credits.adjust(session, u.id, -50, "monthly", "consommé")
    billing.handle_event(session, event("invoice.paid", invoice("in_2", "subscription_cycle", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (600, 100)


def test_upgrade_invoice_first_grants_once(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    fake_stripe.subscriptions["sub_1"] = subscription("sub_1", row.stripe_customer_id, "pro")
    billing.handle_event(session, event("invoice.paid", invoice("in_up", "subscription_update", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (2000, 0) and row.plan == "pro"
    updated(session, fake_stripe, row, plan="pro")
    assert credits.balance(session, u.id) == (2000, 0)


def test_upgrade_subscription_first_grants_once(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    updated(session, fake_stripe, row, plan="pro")
    assert credits.balance(session, u.id) == (2000, 0)
    billing.handle_event(session, event("invoice.paid", invoice("in_up", "subscription_update", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (2000, 0)


END = 1_790_000_000
PERIOD = 2_592_000


@pytest.mark.parametrize("via", ["invoice", "subscription"])
@pytest.mark.parametrize("at, granted", [
    (END - PERIOD + 60, 1880),          # début de période : presque toute la différence
    (END - PERIOD // 2, 940),           # milieu : la moitié
    (END - 86_400, 63),                 # veille de la fin : ceil(1880 × 1/30)
])
def test_upgrade_grants_difference_prorated_to_remaining_time(session, fake_stripe, via, at, granted):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    fake_stripe.subscriptions["sub_1"] = subscription("sub_1", row.stripe_customer_id, "pro", period_end=END)
    if via == "invoice":
        ev = event("invoice.paid", invoice("in_up", "subscription_update", "sub_1", row.stripe_customer_id),
                   created=at)
    else:
        ev = event("customer.subscription.updated", fake_stripe.subscriptions["sub_1"], created=at)
    billing.handle_event(session, ev)
    assert credits.balance(session, u.id) == (120 + granted, 0) and row.plan == "pro"


def test_upgrade_without_period_dates_grants_full_difference(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    sub = subscription("sub_1", row.stripe_customer_id, "pro", period_end=END)
    del sub["items"]["data"][0]["current_period_start"]
    fake_stripe.subscriptions["sub_1"] = sub
    billing.handle_event(session, event("customer.subscription.updated", sub, created=END - 86_400))
    assert credits.balance(session, u.id) == (2000, 0)


def test_downgrade_is_scheduled_then_applied_at_renewal(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="pro")
    updated(session, fake_stripe, row, plan="pro", next_plan="decouverte")
    assert (row.plan, row.pending_plan) == ("pro", "decouverte")
    assert credits.balance(session, u.id) == (2000, 0)                  # rien ne change avant la fin de période
    updated(session, fake_stripe, row, plan="decouverte", period_end=1_792_592_000)
    assert (row.plan, row.pending_plan) == ("decouverte", None) and credits.balance(session, u.id) == (2000, 0)
    billing.handle_event(session, event("invoice.paid", invoice("in_2", "subscription_cycle", "sub_1",
                                                                row.stripe_customer_id)))
    assert credits.balance(session, u.id) == (120, 0)


def test_cancel_at_period_end_then_deleted_keeps_packs(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    billing.handle_event(session, event("checkout.session.completed", checkout_session("cs_9", u.id, "pack_100")))
    updated(session, fake_stripe, row, plan="clippeur", cancel=True)
    assert row.cancel_at_period_end is True and row.status == "active"
    billing.handle_event(session, event("customer.subscription.deleted",
                                        subscription("sub_1", row.stripe_customer_id, status="canceled")))
    assert row.status == "canceled" and row.cancel_at_period_end is False
    assert credits.balance(session, u.id) == (0, 100)                   # le mois expire, les packs restent
    with pytest.raises(billing.SubscriptionRequired):
        billing.checkout_url(session, u, pack="100")


def test_payment_failed_sets_past_due_without_credits(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    billing.handle_event(session, event("invoice.payment_failed", invoice("in_2", "subscription_cycle", "sub_1",
                                                                          row.stripe_customer_id)))
    assert row.status == "past_due" and credits.balance(session, u.id) == (600, 0)


def test_pack_checkout_completed_grants_once(session, fake_stripe):
    u = make_user(session)
    subscribe(session, fake_stripe, u)
    cs = checkout_session("cs_9", u.id, "pack_500")
    billing.handle_event(session, event("checkout.session.completed", cs))
    billing.handle_event(session, event("checkout.session.completed", cs))   # autre livraison, même session
    billing.handle_event(session, event("checkout.session.completed",
                                        checkout_session("cs_10", u.id, "plan_pro", mode="subscription")))
    billing.handle_event(session, event("checkout.session.completed",
                                        checkout_session("cs_11", u.id, "pack_100", paid=False)))
    assert credits.balance(session, u.id) == (600, 500)


@pytest.mark.parametrize("reason", ["subscription_create", "subscription_cycle"])
def test_renewal_with_unknown_plan_raises(session, fake_stripe, caplog, reason):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    sub = subscription("sub_1", row.stripe_customer_id)
    sub["items"]["data"][0]["price"] = {**PRICE["plan_clippeur"], "id": "price_nouveau", "lookup_key": None}
    fake_stripe.subscriptions["sub_1"] = sub
    with pytest.raises(billing.BillingError):
        billing.handle_event(session, event("invoice.paid", invoice("in_2", reason, "sub_1",
                                                                    row.stripe_customer_id)))
    assert "formule introuvable" in caplog.text


def test_paid_invoice_of_a_canceled_subscription_keeps_it_canceled(session, fake_stripe):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    fake_stripe.subscriptions["sub_1"] = subscription("sub_1", row.stripe_customer_id, status="canceled")
    billing.handle_event(session, event("invoice.paid", invoice("in_late", "manual", "sub_1",
                                                                row.stripe_customer_id)))
    assert row.status == "canceled"


@pytest.mark.parametrize("key, clock", [("sk_test_x", True), ("sk_live_x", False), ("rk_live_x", False)])
def test_test_clock_only_with_a_test_key(monkeypatch, key, clock):
    seen = {}
    monkeypatch.setattr(stripe.Customer, "create", lambda **p: seen.update(p) or {"id": "cus_9"})
    monkeypatch.setenv("CF_STRIPE_SECRET_KEY", key)
    monkeypatch.setenv("CF_STRIPE_TEST_CLOCK", "clock_1")
    get_settings.cache_clear()
    try:
        assert billing.StripeApi().create_customer("a@ex.fr", 1) == "cus_9"
    finally:
        get_settings.cache_clear()
    assert ("test_clock" in seen) is clock


def test_unknown_customer_and_other_events_are_recorded_only(session, fake_stripe):
    assert billing.handle_event(session, event("invoice.paid", invoice("in_1", "subscription_create", "sub_x",
                                                                       "cus_inconnu"))) is True
    assert billing.handle_event(session, event("customer.created", {"id": "cus_2"})) is True
    assert session.query(StripeEvent).count() == 2


def test_setup_portal_creates_then_updates(fake_stripe):
    conf_id = billing.setup_portal()
    conf = fake_stripe.configurations[0]
    f = conf["features"]
    assert f["subscription_update"]["proration_behavior"] == "always_invoice"
    assert f["subscription_update"]["schedule_at_period_end"] == {"conditions": [{"type": "decreasing_item_amount"}]}
    assert f["subscription_update"]["default_allowed_updates"] == ["price"]
    assert sorted(p["product"] for p in f["subscription_update"]["products"]) == \
        ["prod_clippeur", "prod_decouverte", "prod_pro"]
    assert f["subscription_cancel"] == {"enabled": True, "mode": "at_period_end", "proration_behavior": "none"}
    assert f["payment_method_update"] == {"enabled": True} and f["invoice_history"] == {"enabled": True}
    assert conf["metadata"] == {"app": "clipy"}
    assert billing.setup_portal() == conf_id and len(fake_stripe.configurations) == 1
    assert billing.portal_configuration_id() == conf_id


def test_checkout_done(session, fake_stripe):
    u, other = make_user(session), make_user(session, "autre")
    subscribe(session, fake_stripe, u)
    sid = billing.checkout_url(session, u, pack="100").rsplit("/", 1)[1]
    assert billing.checkout_done(session, u, sid) is False
    assert billing.checkout_done(session, other, sid) is None
    assert billing.checkout_done(session, u, "cs_inconnue") is None
    billing.handle_event(session, event("checkout.session.completed", checkout_session(sid, u.id, "pack_100")))
    assert billing.checkout_done(session, u, sid) is True
    fake_stripe.sessions["cs_sub"] = checkout_session("cs_sub", u.id, "plan_clippeur", mode="subscription",
                                                      invoice_id="in_sub_1_1")
    assert billing.checkout_done(session, u, "cs_sub") is True          # facture de création déjà créditée


def test_plain_converts_decimal_from_stripe_library():
    """Un prix réel de la bibliothèque stripe porte `unit_amount_decimal` en Decimal : conversion en chaîne."""
    from decimal import Decimal

    class Obj:
        def to_dict(self):
            return {"unit_amount_decimal": Decimal("2900"), "metadata": {"credits": "600"}}

    assert billing._plain({"data": [Obj()]}) == {"data": [{"unit_amount_decimal": "2900", "metadata": {"credits": "600"}}]}


@pytest.mark.parametrize("locale, waiver, link", [
    ("fr", "je renonce à mon droit de rétractation", "(http://localhost:3010/fr/cgv)"),
    ("en", "waive my right of withdrawal", "(http://localhost:3010/en/terms)"),
])
def test_checkout_requires_terms_and_waiver(session, fake_stripe, locale, waiver, link):
    u = make_user(session, locale=locale)
    url = billing.checkout_url(session, u, plan="clippeur")
    p = fake_stripe.sessions[url.rsplit("/", 1)[1]]
    assert p["consent_collection"] == {"terms_of_service": "required"}
    message = p["custom_text"]["terms_of_service_acceptance"]["message"]
    assert waiver in message and link in message


def test_pack_paid_later_is_granted_once_on_async_success(session, fake_stripe):
    u = make_user(session)
    subscribe(session, fake_stripe, u)
    billing.handle_event(session, event("checkout.session.completed",
                                        checkout_session("cs_20", u.id, "pack_100", paid=False)))
    assert credits.balance(session, u.id) == (600, 0)                  # prélèvement pas encore encaissé
    paid = checkout_session("cs_20", u.id, "pack_100")
    billing.handle_event(session, event("checkout.session.async_payment_succeeded", paid))
    billing.handle_event(session, event("checkout.session.async_payment_succeeded", paid))
    assert credits.balance(session, u.id) == (600, 100)
