import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import AffiliateClick, Referral, Subscription
from tests.api.conftest import ORIGIN, admin_token, login, make_user  # noqa: F401
from tests.stripe_fakes import event, fake_stripe, invoice, signed  # noqa: F401


@pytest.fixture
def client(sf):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def admin(client, admin_token, method, path, **kw):
    return client.request(method, path, headers={"X-Admin-Token": admin_token}, **kw)


@pytest.fixture
def toto(client, sf, admin_token, fake_stripe):
    make_user(sf, "toto@ex.fr")
    r = admin(client, admin_token, "POST", "/admin/affiliates", json={"email": "toto@ex.fr", "slug": "toto"})
    assert r.status_code == 201, r.text
    return r.json()


def test_admin_routes_need_the_token(client):
    assert client.get("/admin/affiliates").status_code in (401, 403)


def test_admin_create_list_update(client, sf, admin_token, toto):
    assert (toto["slug"], toto["code"], toto["rate"], toto["months"], toto["status"]) == ("toto", "TOTO", 25, 12,
                                                                                         "active")
    r = admin(client, admin_token, "POST", "/admin/affiliates", json={"email": "toto@ex.fr", "slug": "autre"})
    assert r.status_code == 409
    assert admin(client, admin_token, "POST", "/admin/affiliates",
                 json={"email": "inconnu@ex.fr", "slug": "x"}).status_code == 404
    r = admin(client, admin_token, "PATCH", "/admin/affiliates/toto", json={"rate": 30, "lifetime": True,
                                                                             "status": "paused", "payout_mode": "manual"})
    assert (r.json()["rate"], r.json()["months"], r.json()["status"], r.json()["payout_mode"]) == \
        (30, None, "paused", "manual")
    assert [a["slug"] for a in admin(client, admin_token, "GET", "/admin/affiliates").json()] == ["toto"]


def test_signup_with_the_link_cookie_is_attached(client, sf, toto):
    client.cookies.set("clipy_ref", "toto")
    r = client.post("/auth/signup", json={"email": "client@ex.fr", "password": "motdepasse", "username": "client",
                                          "accept_terms": True})
    assert r.status_code == 201
    with sf() as s:
        assert s.query(Referral).one().source == "link"


def test_manual_attach_and_detail(client, sf, admin_token, toto):
    make_user(sf, "client@ex.fr")
    r = admin(client, admin_token, "POST", "/admin/affiliates/attach", json={"email": "client@ex.fr", "slug": "toto"})
    assert r.json() == {"email": "client@ex.fr", "slug": "toto"}
    detail = admin(client, admin_token, "GET", "/admin/affiliates/toto").json()
    assert [(x["email"], x["source"]) for x in detail["referrals"]] == [("client@ex.fr", "manual")]
    assert admin(client, admin_token, "POST", "/admin/affiliates/attach",
                 json={"email": "toto@ex.fr", "slug": "toto"}).status_code == 409
    r = admin(client, admin_token, "POST", "/admin/affiliates/attach", json={"email": "client@ex.fr", "slug": None})
    assert r.json()["detached"] is True


def test_affiliate_page_connect_and_manual_payout(client, sf, admin_token, toto, fake_stripe):
    assert client.get("/affiliate").status_code == 401
    make_user(sf, "client@ex.fr")
    login(client, "client@ex.fr")
    assert client.get("/affiliate").json()["detail"] == {"code": "not_affiliate"}
    client.cookies.clear()
    login(client, "toto@ex.fr")
    assert client.post("/affiliate/dashboard").json()["detail"] == {"code": "no_stripe_account"}
    page = client.get("/affiliate").json()
    assert page["link"].endswith("/?ref=toto") and page["code"] == "TOTO" and page["connect"] == "none"
    assert page["stats"]["signups"] == 0 and page["commissions"] == [] and page["hold_days"] == 30
    r = client.post("/affiliate/connect")
    assert r.json() == {"url": "https://connect.stripe.test/acct_1"}
    assert fake_stripe.calls[-1][3].endswith("/fr/app/affiliation?stripe=retour")
    assert client.get("/affiliate").json()["connect"] == "pending"
    assert client.post("/affiliate/dashboard").json() == {"url": "https://connect.stripe.test/express/acct_1"}
    client.post("/affiliate/connect")
    assert [c for c in fake_stripe.calls if c[0] == "create_account"] == [("create_account", "toto@ex.fr")]
    # client rattaché, paiement, versement manuel (rien de payable pendant la garantie)
    admin(client, admin_token, "POST", "/admin/affiliates/attach", json={"email": "client@ex.fr", "slug": "toto"})
    with sf() as s:
        uid = s.query(Referral).one().user_id
        s.add(Subscription(user_id=uid, stripe_customer_id="cus_client"))
        s.commit()
    inv = invoice("in_1", "manual", None, "cus_client", amount_paid=2900)
    inv["parent"] = None
    body, sig = signed(event("invoice.paid", inv))
    assert client.post("/billing/webhook", content=body, headers={"Stripe-Signature": sig}).status_code == 200
    page = client.get("/affiliate").json()
    assert page["stats"]["pending_cents"] == 725 and page["commissions"][0]["paid"] is False
    r = admin(client, admin_token, "POST", "/admin/affiliates/toto/pay", json={"reference": "VIR"})
    assert r.json()["payout"] is None and r.json()["pending_cents"] == 725


def test_click_counts_then_ignores_flood(client, sf, toto):
    for _ in range(32):
        assert client.post("/affiliate/click", json={"slug": "toto"}).status_code == 204
    assert client.post("/affiliate/click", json={"slug": "inconnu"}).status_code == 204
    with sf() as s:
        assert s.query(AffiliateClick).one().count == 30


def test_auto_payout_route(client, admin_token, toto):
    assert admin(client, admin_token, "POST", "/admin/affiliates/payouts/auto").json() == {"payouts": [],
                                                                                          "errors": []}
