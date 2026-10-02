import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Feedback, UserSession
from tests.api.conftest import ORIGIN, login, make_user


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def test_me_and_locale(client, sf):
    make_user(sf, "moi@ex.fr")
    assert client.get("/me").status_code == 401
    login(client, "moi@ex.fr")
    assert client.get("/me").json()["locale"] == "fr"
    r = client.patch("/me", json={"locale": "en"})
    assert r.status_code == 200 and r.json()["locale"] == "en"
    assert client.get("/me").json() == {"id": r.json()["id"], "email": "moi@ex.fr", "locale": "en"}
    assert client.patch("/me", json={"locale": "de"}).status_code == 422


def test_change_password_closes_other_sessions(client, sf):
    make_user(sf, "moi@ex.fr")
    other = TestClient(app, headers={"Origin": ORIGIN})
    login(other, "moi@ex.fr")                       # autre appareil
    login(client, "moi@ex.fr")
    bad = client.post("/auth/password", json={"current_password": "mauvais!!", "new_password": "nouveaumdp"})
    assert bad.status_code == 400
    assert client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "court"}).status_code == 422
    ok = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"})
    assert ok.status_code == 204
    assert client.get("/me").status_code == 200       # session courante conservée
    assert other.get("/me").status_code == 401        # l'autre est fermée
    with sf() as s:
        assert s.query(UserSession).count() == 1
    client.cookies.clear()
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "nouveaumdp"}).status_code == 200


def test_password_requires_origin(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    r = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_feedback(client, sf, admin_token):
    make_user(sf, "moi@ex.fr")
    body = {"kind": "bug", "message": "Le bouton ne marche pas", "page": "/fr/app/clips"}
    assert client.post("/feedback", json=body).status_code == 401
    login(client, "moi@ex.fr")
    assert client.post("/feedback", json={**body, "message": "court"}).status_code == 422
    assert client.post("/feedback", json={**body, "kind": "autre"}).status_code == 422
    assert client.post("/feedback", json={**body, "message": "x" * 2001}).status_code == 422
    r = client.post("/feedback", json=body)
    assert r.status_code == 201
    with sf() as s:
        assert s.query(Feedback).one().page == "/fr/app/clips"
    assert client.get("/admin/feedback").status_code == 403          # une session ne suffit pas
    rows = client.get("/admin/feedback", headers={"X-Admin-Token": admin_token}).json()
    assert client.get("/admin/feedback?limit=0", headers={"X-Admin-Token": admin_token}).status_code == 422
    assert rows[0]["email"] == "moi@ex.fr" and rows[0]["kind"] == "bug"


def test_password_attempts_are_limited(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    for _ in range(10):
        r = client.post("/auth/password", json={"current_password": "mauvais!!", "new_password": "nouveaumdp"})
        assert r.status_code == 400
    r = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"})
    assert r.status_code == 429
