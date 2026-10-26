"""Mesure d'audience : visiteurs par jour sans adresse gardée, provenance des inscriptions, bilan par source."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory import traffic
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Subscription, Video, Visit
from tests.api.conftest import ORIGIN, admin_token  # noqa: F401


@pytest.fixture
def client(sf, data_dir):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def test_sources():
    assert traffic.parse_cookie(None) == ("direct", None)
    assert traffic.parse_cookie("TikTok|Lancement Nov") == ("tiktok", "lancement-nov")
    assert traffic.parse_cookie("@www.google.fr") == ("google", None)
    assert traffic.parse_cookie("@l.instagram.com") == ("instagram", None)
    assert traffic.parse_cookie("@t.co") == ("x", None)
    assert traffic.parse_cookie("@blog.exemple.com") == ("blog.exemple.com", None)
    assert traffic.parse_cookie("@checkout.stripe.com") == ("direct", None)


def test_visit_counts_one_row_per_visitor_and_day(client, sf):
    body = {"path": "/fr/connexion", "ip": "203.0.113.9", "user_agent": "Chrome", "source": "tiktok|lancement",
            "country": "fr"}
    for _ in range(2):
        assert client.post("/visit", json=body).status_code == 204
    assert client.post("/visit", json={**body, "ip": "203.0.113.10"}).status_code == 204
    with sf() as s:
        rows = s.query(Visit).order_by(Visit.pages.desc()).all()
    assert [(r.pages, r.source, r.campaign, r.landing, r.country) for r in rows] == [
        (2, "tiktok", "lancement", "/connexion", "FR"), (1, "tiktok", "lancement", "/connexion", "FR")]
    assert "203.0.113" not in rows[0].visitor
    d = date(2026, 11, 2)
    assert traffic.visitor_id(d, "1.2.3.4", "ua") != traffic.visitor_id(date(2026, 11, 3), "1.2.3.4", "ua")


def test_signup_keeps_source_and_report(client, sf, profile, admin_token):  # noqa: F811
    client.cookies.set("clipy_src", "tiktok|lancement")
    r = client.post("/auth/signup", json={"email": "a@ex.fr", "password": "motdepasse", "username": "abc",
                                          "accept_terms": True})
    assert r.status_code == 201
    client.cookies.clear()
    with sf() as s:
        u = s.query(AppUser).filter_by(email="a@ex.fr").one()
        assert (u.signup_source, u.signup_campaign) == ("tiktok", "lancement")
        s.add(Video(url="https://x.y/v", owner_id=u.id, profile_id=profile.id))
        s.add(Subscription(user_id=u.id, stripe_customer_id="cus_1", plan="clippeur", status="active"))
        s.add(Visit(day=datetime.now(timezone.utc).date(), visitor="v1", source="tiktok", campaign="lancement",
                    landing="/", pages=3))
        s.commit()
    res = client.get("/admin/traffic", headers={"X-Admin-Token": admin_token}).json()
    [row] = res["rows"]
    assert row["key"] == "tiktok"
    assert {k: row[k] for k in ("visitors", "pages", "signups", "active", "paying", "mrr_eur")} == {
        "visitors": 1, "pages": 3, "signups": 1, "active": 1, "paying": 1, "mrr_eur": 29.0}
    assert client.get("/admin/traffic", params={"by": "x"}, headers={"X-Admin-Token": admin_token}).status_code == 422
