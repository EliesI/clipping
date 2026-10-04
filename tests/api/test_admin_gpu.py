"""Routes d'administration du calcul GPU : état, mode, facture RunPod."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.db.models import RunpodBillingDay
from clipfactory.settings import get_settings


@pytest.fixture
def client(sf, admin_token):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


def test_admin_token_required(sf, admin_token):
    plain = TestClient(app)
    assert plain.get("/admin/gpu").status_code == 403
    assert plain.put("/admin/gpu/mode", json={"mode": "local"}).status_code == 403


def test_status_and_mode(client, monkeypatch):
    assert client.get("/admin/gpu").json()["mode"] == "local"
    r = client.put("/admin/gpu/mode", json={"mode": "runpod"})
    assert r.status_code == 409 and r.json()["detail"] == "RunPod non configuré (CF_RUNPOD_API_KEY, " \
                                                          "CF_RUNPOD_ENDPOINT_ID)"
    assert client.put("/admin/gpu/mode", json={"mode": "turbo"}).status_code == 422
    monkeypatch.setenv("CF_RUNPOD_API_KEY", "rpa_x")
    monkeypatch.setenv("CF_RUNPOD_ENDPOINT_ID", "ep1")
    get_settings.cache_clear()
    r = client.put("/admin/gpu/mode", json={"mode": "hybride"})
    assert r.status_code == 200 and r.json()["mode"] == "hybride" and r.json()["runpod_configured"] is True
    assert client.get("/admin/gpu").json()["mode"] == "hybride"


def test_runpod_billing_route(client, sf):
    with sf() as s:
        s.add(RunpodBillingDay(day=date(2026, 10, 2), amount_usd=1.0, amount_eur=0.86, billed_ms=1000,
                               fetched_at=datetime(2026, 10, 3, tzinfo=timezone.utc)))
        s.commit()
    rep = client.get("/admin/runpod-billing", params={"since": "2026-10-01"}).json()
    assert rep["since"] == "2026-10-01" and rep["days"][0]["billed_eur"] == 0.86
