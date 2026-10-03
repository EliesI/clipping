from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, EmailOutbox, EmailToken, UserSession
from tests.api.conftest import ORIGIN, login, make_user
from tests.stripe_fakes import fake_stripe  # noqa: F401  (fixture)


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def mails(sf, email: str, template: str) -> list[EmailOutbox]:
    with sf() as s:
        return s.query(EmailOutbox).filter_by(to_email=email, template=template).order_by(EmailOutbox.id).all()


def token_of(row: EmailOutbox) -> str:
    return parse_qs(urlsplit(row.context["link"]).query)["jeton"][0]


SIGNUP = {"email": "neuf@ex.fr", "password": "motdepasse", "username": "neuf"}


def test_signup_requires_terms_and_sends_confirmation_in_account_language(client, sf):
    r = client.post("/auth/signup", json=SIGNUP)
    assert r.status_code == 422 and "accept_terms" in r.text
    assert client.post("/auth/signup", json={**SIGNUP, "accept_terms": False}).status_code == 422
    r = client.post("/auth/signup", json={**SIGNUP, "accept_terms": True, "locale": "en"})
    assert r.status_code == 201 and r.json()["email_verified"] is False
    with sf() as s:
        u = s.query(AppUser).one()
        assert u.locale == "en" and u.terms_accepted_at is not None and u.terms_version
        assert u.email_verified_at is None
    [row] = mails(sf, "neuf@ex.fr", "verify_email")
    assert row.locale == "en" and "/en/confirm-email?jeton=" in row.context["link"]


def test_verify_link_once_and_expiry(client, sf):
    client.post("/auth/signup", json={**SIGNUP, "accept_terms": True})
    token = token_of(mails(sf, "neuf@ex.fr", "verify_email")[0])
    client.cookies.clear()                                   # le lien marche sans session
    assert client.post("/auth/verify", json={"token": token}).json() == {"verified": True}
    assert client.post("/auth/verify", json={"token": token}).json()["detail"] == {"code": "invalid_token"}
    with sf() as s:
        assert s.query(AppUser).one().email_verified_at is not None
    assert client.post("/auth/verify", json={"token": "x" * 43}).json()["detail"] == {"code": "invalid_token"}
    # lien expiré
    make_user(sf, "vieux@ex.fr", verified=False)
    login(client, "vieux@ex.fr")
    assert client.post("/auth/verify/resend").status_code == 204
    with sf() as s:
        s.query(EmailToken).filter_by(used_at=None).update(
            {EmailToken.expires_at: datetime.now(timezone.utc) - timedelta(seconds=1)})
        s.commit()
    old = token_of(mails(sf, "vieux@ex.fr", "verify_email")[-1])
    assert client.post("/auth/verify", json={"token": old}).json()["detail"] == {"code": "expired_token"}


def test_resend_replaces_previous_link_and_is_limited(client, sf):
    make_user(sf, "moi@ex.fr", verified=False)
    login(client, "moi@ex.fr")
    for _ in range(3):
        assert client.post("/auth/verify/resend").status_code == 204
    assert client.post("/auth/verify/resend").status_code == 429
    first, *_, last = mails(sf, "moi@ex.fr", "verify_email")
    assert client.post("/auth/verify", json={"token": token_of(first)}).json()["detail"] == {"code": "invalid_token"}
    assert client.post("/auth/verify", json={"token": token_of(last)}).status_code == 200
    assert client.post("/auth/verify/resend").json()["detail"] == {"code": "already_verified"}


def test_unverified_account_blocked_from_checkout_and_videos(client, sf, fake_stripe):
    make_user(sf, "moi@ex.fr", verified=False)
    login(client, "moi@ex.fr")
    for method, path, body in [("POST", "/billing/checkout", {"plan": "clippeur"}),
                               ("POST", "/me/videos", {"url": "https://www.youtube.com/watch?v=abcdefghijk",
                                                       "profile": "default"}),
                               ("POST", "/me/videos/probe", {"url": "https://www.youtube.com/watch?v=abcdefghijk"}),
                               ("POST", "/me/uploads", {"filename": "a.mp4", "size": 10})]:
        r = client.request(method, path, json=body)
        assert r.status_code == 403, path
        assert r.json()["detail"] == {"code": "email_unverified", "message": "Confirme ton adresse e-mail"}
    assert client.get("/me").status_code == 200                # le tableau de bord reste accessible
    client.post("/auth/verify/resend")
    client.post("/auth/verify", json={"token": token_of(mails(sf, "moi@ex.fr", "verify_email")[-1])})
    r = client.post("/billing/checkout", json={"plan": "clippeur"})
    assert r.status_code == 200 and r.json()["url"].startswith("https://checkout.stripe.test/")


def test_forgot_password_same_answer_and_no_mail_for_unknown(client, sf):
    make_user(sf, "moi@ex.fr")
    known = client.post("/auth/password/forgot", json={"email": " Moi@Ex.fr "})
    unknown = client.post("/auth/password/forgot", json={"email": "personne@ex.fr"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json() == {"sent": True}
    assert len(mails(sf, "moi@ex.fr", "reset_password")) == 1
    assert mails(sf, "personne@ex.fr", "reset_password") == []
    for _ in range(3):
        client.post("/auth/password/forgot", json={"email": "moi@ex.fr"})
    assert client.post("/auth/password/forgot", json={"email": "moi@ex.fr"}).status_code == 429   # 5/h par IP
    assert len(mails(sf, "moi@ex.fr", "reset_password")) == 3                                      # 3/h par e-mail


def test_reset_token_single_use_and_closes_sessions(client, sf):
    make_user(sf, "moi@ex.fr")
    other = TestClient(app, headers={"Origin": ORIGIN})
    login(client, "moi@ex.fr")
    login(other, "moi@ex.fr")
    with sf() as s:
        assert s.query(UserSession).count() == 2
    client.post("/auth/password/forgot", json={"email": "moi@ex.fr"})
    token = token_of(mails(sf, "moi@ex.fr", "reset_password")[-1])
    # un lien de confirmation ne vaut pas pour la réinitialisation
    client.post("/auth/verify/resend")                                   # déjà confirmé : 409, aucun jeton
    with sf() as s:
        u = s.query(AppUser).one()
        u.email_verified_at = None
        s.commit()
    client.post("/auth/verify/resend")
    verify_token = token_of(mails(sf, "moi@ex.fr", "verify_email")[-1])
    r = client.post("/auth/password/reset", json={"token": verify_token, "new_password": "nouveaumdp"})
    assert r.status_code == 400 and r.json()["detail"] == {"code": "invalid_token"}
    r = client.post("/auth/password/reset", json={"token": token, "new_password": "nouveaumdp"})
    assert r.status_code == 204
    with sf() as s:
        assert s.query(UserSession).count() == 0                           # toutes les sessions fermées
        assert s.query(AppUser).one().email_verified_at is not None        # le lien est arrivé dans la boîte
    assert other.get("/me").status_code == 401
    r = client.post("/auth/password/reset", json={"token": token, "new_password": "encoreunautre"})
    assert r.status_code == 400 and r.json()["detail"] == {"code": "invalid_token"}   # usage unique
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "motdepasse"}).status_code == 401
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "nouveaumdp"}).status_code == 200
    # lien expiré (1 h)
    client.post("/auth/password/forgot", json={"email": "moi@ex.fr"})
    with sf() as s:
        s.query(EmailToken).filter_by(purpose="reset", used_at=None).update(
            {EmailToken.expires_at: datetime.now(timezone.utc) - timedelta(seconds=1)})
        s.commit()
    late = token_of(mails(sf, "moi@ex.fr", "reset_password")[-1])
    r = client.post("/auth/password/reset", json={"token": late, "new_password": "nouveaumdp2"})
    assert r.json()["detail"] == {"code": "expired_token"}


def test_notify_flag_and_admin_verify(client, sf, admin_token):
    make_user(sf, "moi@ex.fr", verified=False)
    login(client, "moi@ex.fr")
    me = client.get("/me").json()
    assert me["email_verified"] is False and me["notify_clips_ready"] is True
    assert client.patch("/me", json={"notify_clips_ready": False}).json()["notify_clips_ready"] is False
    assert client.patch("/me", json={"notify_clips_ready": None}).status_code == 422
    r = client.post("/admin/users/moi@ex.fr/verify", headers={"X-Admin-Token": admin_token})
    assert r.status_code == 204 and client.get("/me").json()["email_verified"] is True
    assert client.post("/admin/users/absent@ex.fr/verify", headers={"X-Admin-Token": admin_token}).status_code == 404
