from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory import alerts, billing
from clipfactory.db.models import EmailOutbox, Task, TaskState
from clipfactory.settings import get_settings
from tests.stripe_fakes import event, fake_stripe, signed  # noqa: F401


@pytest.fixture
def admin_email(monkeypatch):
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    yield "admin@clipy.fr"
    get_settings.cache_clear()


def failed(s, n, ago=timedelta(minutes=5)):
    for _ in range(n):
        s.add(Task(kind="ingest", state=TaskState.FAILED, finished_at=datetime.now(timezone.utc) - ago, error="x"))
    s.flush()


def test_failed_tasks_alert_above_five_per_hour_and_throttled(session, admin_email):
    failed(session, 5)
    failed(session, 3, ago=timedelta(hours=2))                     # hors de l'heure
    assert alerts.check_failed_tasks(session) is False
    failed(session, 1)
    assert alerts.check_failed_tasks(session) is True
    [mail] = session.query(EmailOutbox).filter_by(template="admin_alert").all()
    assert mail.to_email == "admin@clipy.fr" and mail.context["kind"] == "failed_tasks" and "6" in mail.context["text"]
    assert alerts.check_failed_tasks(session) is False             # au plus une par heure
    assert alerts.admin_alert(session, "backup", "pg_dump") is True   # autre sujet : envoyée


def test_failed_tasks_alert_ignores_agent_tasks(session, admin_email, video):
    from clipfactory.db.models import AgentRun
    run = AgentRun(state="done", started_at=datetime.now(timezone.utc), deadline_at=datetime.now(timezone.utc))
    session.add(run)
    session.flush()
    video.agent_run_id = run.id
    for _ in range(6):                                             # tâches de l'agent closes à l'échéance
        session.add(Task(kind="render", state=TaskState.FAILED, video_id=video.id, error="échéance de la passe",
                         finished_at=datetime.now(timezone.utc) - timedelta(minutes=5)))
    failed(session, 5)
    assert alerts.check_failed_tasks(session) is False
    failed(session, 1)
    assert alerts.check_failed_tasks(session) is True


def test_without_admin_email_only_logs(session, caplog, monkeypatch):
    monkeypatch.delenv("CF_ADMIN_EMAIL", raising=False)
    get_settings.cache_clear()
    assert alerts.admin_alert(session, "backup", "pg_dump") is False
    assert session.query(EmailOutbox).count() == 0 and "pg_dump" in caplog.text


def test_webhook_error_alerts_admin(sf, data_dir, admin_email, fake_stripe, monkeypatch):
    from clipfactory.api.app import app, get_session

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override

    def boom(s, ev):
        raise RuntimeError("base injoignable")
    monkeypatch.setattr(billing, "handle_event", boom)
    try:
        client = TestClient(app, raise_server_exceptions=False)
        payload, signature = signed(event("invoice.paid", {"id": "in_1", "object": "invoice"}))
        r = client.post("/billing/webhook", content=payload, headers={"stripe-signature": signature})
        assert r.status_code == 500
    finally:
        app.dependency_overrides.clear()
    with sf() as s:
        [mail] = s.query(EmailOutbox).filter_by(template="admin_alert").all()
        assert mail.context["kind"] == "stripe_webhook" and "invoice.paid" in mail.context["text"]
