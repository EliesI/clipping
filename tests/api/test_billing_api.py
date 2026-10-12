import pytest
from fastapi.testclient import TestClient

from clipfactory import credits
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Subscription, Video
from tests.api.conftest import ORIGIN, login, make_user
from tests.stripe_fakes import checkout_session, event, fake_stripe, invoice, signed, subscription  # noqa: F401


@pytest.fixture
def client(sf):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def subscribed(sf, fake, user_id, plan="clippeur"):
    with sf() as s:
        s.add(Subscription(user_id=user_id, stripe_customer_id=f"cus_{user_id}"))
        s.commit()
    fake.subscriptions["sub_1"] = subscription("sub_1", f"cus_{user_id}", plan)
    return signed(event("invoice.paid", invoice("in_1", "subscription_create", "sub_1", f"cus_{user_id}")))


def test_billing_routes_require_login(client):
    assert client.get("/billing").status_code == 401
    assert client.get("/billing/balance").status_code == 401
    assert client.post("/billing/checkout", json={"plan": "pro"}).status_code == 401


def test_billing_page_data(client, sf, profile, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    with sf() as s:
        for i in range(24):
            credits.adjust(s, u.id, 1, "pack", f"n{i}")
        v = Video(profile_id=profile.id, owner_id=u.id, title="Ma vidéo")
        s.add(v)
        s.flush()
        credits.reserve(s, s.get(AppUser, u.id), v, 3)
        s.commit()
    login(client, "moi@ex.fr")
    d = client.get("/billing").json()
    assert (d["plan"], d["status"], d["unlimited"], d["cancel_at_period_end"]) == (None, None, False, False)
    balance = {"unlimited": False, "clips": {"monthly": 0, "pack": 21, "total": 21, "quota": 0},
               "minutes": {"monthly": 0, "pack": 0, "total": 0, "quota": 0}}
    assert d["balance"] == balance
    assert len(d["entries"]) == 20 and d["has_more"] is True and d["page"] == 1
    assert d["entries"][0] == {**d["entries"][0], "kind": "reserve", "delta": -3, "unit": "clips",
                               "video_title": "Ma vidéo"}
    assert [(p["key"], p["clips"], p["minutes"], p["amount_cents"]) for p in d["catalog"]["plans"]] == \
        [("decouverte", 30, 240, 1000), ("clippeur", 70, 600, 2900), ("pro", 145, 1200, 5900)]
    assert [(p["key"], p["clips"], p["minutes"], p["amount_cents"]) for p in d["catalog"]["packs"]] == \
        [("clips_20", 20, 0, 999), ("hours_5", 0, 300, 599)]
    assert [p["popular"] for p in d["catalog"]["plans"]] == [False, True, False]
    assert [p["popular"] for p in d["catalog"]["packs"]] == [True, False]
    d2 = client.get("/billing?page=2").json()
    assert len(d2["entries"]) == 5 and d2["has_more"] is False
    assert client.get("/billing/balance").json() == balance


def test_billing_without_stripe_still_shows_balances(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    r = client.get("/billing")
    assert r.status_code == 200 and r.json()["catalog"] is None
    r = client.post("/billing/checkout", json={"plan": "pro"})
    assert r.status_code == 503 and r.json()["detail"] == {"code": "billing_unavailable"}


def test_checkout_and_portal_routes(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    assert client.post("/billing/portal").json()["detail"] == {"code": "no_customer"}
    r = client.post("/billing/checkout", json={"plan": "clippeur"})
    assert r.status_code == 200 and r.json() == {"url": "https://checkout.stripe.test/cs_1"}
    with sf() as s:
        assert s.query(Subscription).one().user_id == u.id         # client Stripe gardé (validé)
    assert client.post("/billing/checkout", json={"pack": "clips_20"}).json()["detail"] == \
        {"code": "subscription_required"}
    assert client.post("/billing/checkout", json={"pack": "100"}).status_code == 422        # ancien pack
    assert client.post("/billing/checkout", json={"plan": "inconnue"}).status_code == 422
    assert client.post("/billing/checkout", json={}).status_code == 422
    assert client.post("/billing/checkout", json={"plan": "pro", "pack": "clips_20"}).status_code == 422
    assert client.post("/billing/portal").json() == {"url": "https://billing.stripe.test/cus_1"}
    no_origin = TestClient(app)
    no_origin.cookies = client.cookies
    assert no_origin.post("/billing/checkout", json={"plan": "pro"}).status_code == 403


def test_subscriber_gets_409_for_a_plan(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": sig}).status_code == 200
    login(client, "moi@ex.fr")
    r = client.post("/billing/checkout", json={"plan": "pro"})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "already_subscribed"}
    assert client.post("/billing/checkout", json={"pack": "hours_5"}).status_code == 200


def test_balance_quota_follows_the_plan(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": sig}).status_code == 200
    login(client, "moi@ex.fr")
    assert client.get("/billing/balance").json() == {
        "unlimited": False, "clips": {"monthly": 70, "pack": 0, "total": 70, "quota": 70},
        "minutes": {"monthly": 600, "pack": 0, "total": 600, "quota": 600}}


def test_webhook_signature_and_replay(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    r = client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    assert r.status_code == 200 and r.json() == {"received": True, "duplicate": False}
    r = client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    assert r.json() == {"received": True, "duplicate": True}
    with sf() as s:
        assert credits.balance(s, u.id) == (70, 0) and credits.balance(s, u.id, credits.MINUTES) == (600, 0)
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": "t=1,v1=00"}).status_code == 400
    assert client.post("/billing/webhook", content=body).status_code == 400


def test_webhook_without_secret_is_503(client):
    body, sig = signed(event("invoice.paid", {}))
    assert client.post("/billing/webhook", content=body, headers={"stripe-signature": sig}).status_code == 503


def test_checkout_status(client, sf, fake_stripe):
    u = make_user(sf, "moi@ex.fr")
    body, sig = subscribed(sf, fake_stripe, u.id)
    client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    login(client, "moi@ex.fr")
    sid = client.post("/billing/checkout", json={"pack": "clips_20"}).json()["url"].rsplit("/", 1)[1]
    assert client.get(f"/billing/checkout-status?session_id={sid}").json() == {"done": False}
    body, sig = signed(event("checkout.session.completed", checkout_session(sid, u.id, "pack_clips_20")))
    client.post("/billing/webhook", content=body, headers={"stripe-signature": sig})
    assert client.get(f"/billing/checkout-status?session_id={sid}").json() == {"done": True}
    r = client.get("/billing/checkout-status?session_id=cs_inconnue")
    assert r.status_code == 404 and r.json()["detail"] == {"code": "unknown_session"}
    other = TestClient(app, headers={"Origin": ORIGIN})
    make_user(sf, "autre@ex.fr")
    login(other, "autre@ex.fr")
    r = other.get(f"/billing/checkout-status?session_id={sid}")
    assert r.status_code == 404 and r.json()["detail"] == {"code": "unknown_session"}
