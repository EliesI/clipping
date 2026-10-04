"""Facture RunPod par jour et écart avec la somme des tâches (facture simulée, aucun réseau)."""
from datetime import date, datetime, timezone

import pytest

from clipfactory import costs, runpod_billing
from clipfactory.db.models import RunpodBillingDay, UsageCost
from clipfactory.settings import get_settings
from tests.gpu_fakes import FakeRunPod

NOW = datetime(2026, 10, 3, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def usd_eur_half(tmp_path, monkeypatch):
    (tmp_path / "costs.yaml").write_text("usd_eur: 0.5\nbrain: {}\n")
    monkeypatch.setenv("CF_CONFIG_DIR", str(tmp_path))
    get_settings.cache_clear()
    costs.load_costs.cache_clear()
    yield
    get_settings.cache_clear()
    costs.load_costs.cache_clear()


def test_sync_sums_records_per_day_and_converts_to_euros(sf, usd_eur_half):
    rp = FakeRunPod()
    rp.billing_records = [
        {"amount": 1.0, "time": "2026-10-02T00:00:00Z", "timeBilledMs": 3_600_000, "endpointId": "ep123"},
        {"amount": 0.5, "time": "2026-10-02T00:00:00Z", "timeBilledMs": 600_000},
        {"amount": 9.0, "time": "2026-10-02T00:00:00Z", "timeBilledMs": 1, "endpointId": "autre"},
        {"amount": 2.0, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 7_200_000, "endpointId": "ep123"},
    ]
    rp.endpoint_id = "ep123"
    assert runpod_billing.sync(sf, rp, NOW) == 2
    assert runpod_billing.sync(sf, rp, NOW) == 2                          # relu chaque heure : mise à jour
    with sf() as s:
        rows = {r.day: r for r in s.query(RunpodBillingDay)}
    assert set(rows) == {date(2026, 10, 2), date(2026, 10, 3)}
    d2 = rows[date(2026, 10, 2)]
    assert (d2.amount_usd, d2.amount_eur, d2.billed_ms) == (1.5, 0.75, 4_200_000)


def test_report_shows_the_gap_with_the_tasks(session):
    session.add(RunpodBillingDay(day=date(2026, 10, 2), amount_usd=2.0, amount_eur=1.72, billed_ms=40_000_000,
                                 fetched_at=NOW))
    for eur, ms, when in ((0.5, 3_000_000, datetime(2026, 10, 2, 9, tzinfo=timezone.utc)),
                          (0.7, 4_000_000, datetime(2026, 10, 2, 23, 30, tzinfo=timezone.utc)),
                          (0.3, 2_000_000, datetime(2026, 10, 3, 1, tzinfo=timezone.utc))):
        session.add(UsageCost(kind="render", duration_ms=ms, worker="runpod", billed_ms=ms, gpu_eur=eur,
                              created_at=when))
    session.add(UsageCost(kind="render", duration_ms=1, worker="local", gpu_eur=5.0,
                          created_at=datetime(2026, 10, 2, 10, tzinfo=timezone.utc)))        # PC : hors facture
    session.commit()
    rep = runpod_billing.report(session, today=date(2026, 10, 3))
    assert rep["since"] == "2026-10-01"
    d2, d3 = rep["days"]
    assert d2 == {"day": "2026-10-02", "billed_eur": 1.72, "billed_s": 40000, "tasks_eur": 1.2, "tasks_s": 7000,
                  "gap_eur": 0.52, "gap_pct": 30.2}
    assert d3["billed_eur"] is None and d3["tasks_eur"] == 0.3 and d3["gap_eur"] is None   # facture pas encore lue
    assert rep["total"] == {"billed_eur": 1.72, "tasks_eur": 1.2, "gap_eur": 0.52, "gap_pct": 30.2}


def test_dispatcher_reads_the_bill_once_an_hour(sf, usd_eur_half):
    from datetime import timedelta

    from clipfactory.gpu_dispatch import Dispatcher
    rp = FakeRunPod()
    rp.endpoint_id = "ep123"
    rp.billing_records = [{"amount": 1.0, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 1000}]
    d = Dispatcher(sf, rp)
    d.sync_billing(NOW)
    rp.billing_records = [{"amount": 3.0, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 1000}]
    d.sync_billing(NOW + timedelta(minutes=30))
    with sf() as s:
        assert s.get(RunpodBillingDay, date(2026, 10, 3)).amount_usd == 1.0
    d.sync_billing(NOW + timedelta(minutes=61))
    with sf() as s:
        assert s.get(RunpodBillingDay, date(2026, 10, 3)).amount_usd == 3.0
    rp.down = True
    d.sync_billing(NOW + timedelta(hours=3))                              # panne : journalisée, sans lever
