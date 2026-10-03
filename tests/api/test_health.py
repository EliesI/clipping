from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory import blobstore
from clipfactory.api.app import app, get_session
from clipfactory.db.models import Task


@pytest.fixture
def client(sf, data_dir):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_ok_and_oldest_pending(client, sf):
    assert client.get("/health").json() == {"status": "ok", "db": True, "storage": True, "oldest_pending_s": 0}
    with sf() as s:
        now = datetime.now(timezone.utc)
        s.add_all([Task(kind="render", created_at=now - timedelta(minutes=10)),
                   Task(kind="render", created_at=now - timedelta(hours=5), not_before=now + timedelta(hours=1)),
                   Task(kind="render", state="done", created_at=now - timedelta(days=1))])
        s.commit()
    oldest = client.get("/health").json()["oldest_pending_s"]
    assert 595 <= oldest <= 660            # la tâche reportée et la tâche finie ne comptent pas


def test_health_503_when_storage_down(client, monkeypatch):
    monkeypatch.setattr(blobstore, "ping", lambda: False)
    r = client.get("/health")
    assert r.status_code == 503 and r.json()["status"] == "error" and r.json()["storage"] is False


def test_ping(store):
    assert blobstore.ping() is True
