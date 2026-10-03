from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from clipfactory import ratelimit
from clipfactory.db.models import RateHit


def req(peer: str, xff: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": (peer, 1234)})


def test_client_ip_trusts_forwarded_only_from_private_peers():
    # Caddy (réseau Docker) → Next → API : le premier X-Forwarded-For est le client réel
    assert ratelimit.client_ip(req("172.18.0.5", "203.0.113.7, 172.18.0.3")) == "203.0.113.7"
    # client direct (adresse publique) : son en-tête est ignoré, il ne choisit pas son compteur
    assert ratelimit.client_ip(req("203.0.113.9", "1.2.3.4")) == "203.0.113.9"
    assert ratelimit.client_ip(req("172.18.0.5", "pas-une-ip")) == "172.18.0.5"
    assert ratelimit.client_ip(req("127.0.0.1")) == "127.0.0.1"
    assert ratelimit.client_ip(req("172.18.0.5", " 2001:db8::1 ")) == "2001:db8::1"


def test_window_retry_after_and_separate_buckets(session):
    for _ in range(5):
        ratelimit.enforce(session, "signup_ip", "203.0.113.7")
    with pytest.raises(HTTPException) as e:
        ratelimit.enforce(session, "signup_ip", "203.0.113.7")
    assert e.value.status_code == 429
    assert e.value.detail == {"code": "rate_limited", "message": ratelimit.MESSAGE}
    assert e.value.headers == {"Retry-After": "3600"}
    ratelimit.enforce(session, "signup_ip", "203.0.113.8")       # autre adresse
    ratelimit.enforce(session, "login_ip", "203.0.113.7")        # autre compteur
    session.query(RateHit).filter_by(bucket="signup_ip").update(
        {RateHit.at: datetime.now(timezone.utc) - timedelta(hours=2)})
    session.commit()
    ratelimit.enforce(session, "signup_ip", "203.0.113.7")       # hors fenêtre : de nouveau permis


def test_record_over_and_clear(session):
    for _ in range(5):
        assert not ratelimit.over(session, "password_change_user", "u1")
        ratelimit.record(session, "password_change_user", "u1")
    assert ratelimit.over(session, "password_change_user", "u1")
    ratelimit.clear(session, "password_change_user", "u1")
    assert not ratelimit.over(session, "password_change_user", "u1")


def test_private_addresses_exempt_outside_prod_only(session, monkeypatch):
    for _ in range(10):
        ratelimit.enforce(session, "signup_ip", "172.18.0.9")    # local : réseau Docker non limité
    monkeypatch.setattr(ratelimit, "_is_prod", lambda: True)
    with pytest.raises(HTTPException):
        ratelimit.enforce(session, "signup_ip", "172.18.0.9")
    monkeypatch.setattr(ratelimit, "_is_prod", lambda: False)
    for _ in range(10):                                          # les seaux par compte ne sont jamais exemptés
        ratelimit.record(session, "feedback_user", "172.18.0.9")
    assert ratelimit.over(session, "feedback_user", "172.18.0.9")


def test_purge_keeps_one_day(session):
    session.add_all([RateHit(bucket="signup_ip", key="a", at=datetime.now(timezone.utc) - timedelta(days=2)),
                     RateHit(bucket="signup_ip", key="b")])
    session.commit()
    assert ratelimit.purge(session) == 1
    assert [h.key for h in session.query(RateHit)] == ["b"]
