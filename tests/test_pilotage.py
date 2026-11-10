import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from clipfactory import billing, pilotage
from clipfactory.api.app import app, get_session
from tests.api.conftest import ORIGIN
from tests.stripe_fakes import checkout_session, event, fake_stripe, invoice, subscription  # noqa: F401
from tests.test_billing import make_user, subscribe, updated


@pytest.fixture
def sent(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(pilotage, "_start", out.extend)
    return out


def test_sent_only_after_commit(sf, sent):
    with sf() as s:
        s.execute(text("select 1"))                     # transaction ouverte, comme après l'inscription
        pilotage.notify(s, "annulé")
        s.rollback()
        pilotage.notify(s, "gardé")
        assert sent == []
        s.commit()
    assert sent == ["gardé"]


def test_signup_by_email_is_notified(sf, data_dir, sent):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app, headers={"Origin": ORIGIN})
        r = client.post("/auth/signup", json={"email": "moi@ex.fr", "password": "motdepasse", "username": "moi",
                                              "accept_terms": True})
        assert r.status_code == 201
        client.post("/auth/signup", json={"email": "moi@ex.fr", "password": "motdepasse", "username": "autre",
                                          "accept_terms": True})          # refusé : rien
    finally:
        app.dependency_overrides.clear()
    assert len(sent) == 1 and "Nouvel inscrit n° 1 : @moi (moi@ex.fr)" in sent[0] and "via e-mail" in sent[0]


def test_subscription_lifecycle_is_notified_once_per_change(session, fake_stripe, sent):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u, plan="decouverte")
    billing.handle_event(session, event("invoice.paid", invoice("in_sub_1_1", "subscription_create", "sub_1",
                                                                row.stripe_customer_id)))   # même facture
    updated(session, fake_stripe, row, plan="pro")
    updated(session, fake_stripe, row, plan="pro")                                           # rien de neuf
    updated(session, fake_stripe, row, plan="pro", next_plan="clippeur")
    updated(session, fake_stripe, row, plan="pro", cancel=True)
    billing.handle_event(session, event("invoice.payment_failed", invoice("in_2", "subscription_cycle", "sub_1",
                                                                          row.stripe_customer_id)))
    billing.handle_event(session, event("customer.subscription.deleted",
                                        subscription("sub_1", row.stripe_customer_id, status="canceled")))
    billing.handle_event(session, event("checkout.session.completed", checkout_session("cs_9", u.id, "pack_clips_20")))
    titles = [t.split(" : ")[0] for t in session.info["pilotage"]]
    assert titles == ["💳 Nouvel abonnement", "⬆️ Formule supérieure", "⏳ Changement de formule prévu",
                      "⚠️ Résiliation demandée", "🚫 Paiement refusé", "❌ Abonnement terminé",
                      "📦 Pack clips 20 acheté"]
    assert "Découverte → Pro" in session.info["pilotage"][1] and "@moi (moi@ex.fr)" in session.info["pilotage"][0]
    session.commit()
    assert len(sent) == 7


def test_renewal_is_notified(session, fake_stripe, sent):
    u = make_user(session)
    row = subscribe(session, fake_stripe, u)
    billing.handle_event(session, event("invoice.paid", invoice("in_2", "subscription_cycle", "sub_1",
                                                                row.stripe_customer_id, amount_paid=2900)))
    assert "🔁 Abonnement renouvelé" in session.info["pilotage"][-1]
    assert "29,00 € payés" in session.info["pilotage"][-1] and "abonnés actifs : 1" in session.info["pilotage"][-1]
