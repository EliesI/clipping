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
    assert {"email": "moi@ex.fr", "locale": "en", "username": "moi", "display_name": None, "email_verified": True,
            "notify_clips_ready": True}.items() <= client.get("/me").json().items()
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
    for _ in range(5):
        r = client.post("/auth/password", json={"current_password": "mauvais!!", "new_password": "nouveaumdp"})
        assert r.status_code == 400
    r = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"})
    assert r.status_code == 429


def test_patch_me_username_and_display_name(client, sf):
    make_user(sf, "moi@ex.fr", username="moi")
    make_user(sf, "autre@ex.fr", username="autre")
    login(client, "moi@ex.fr")
    r = client.patch("/me", json={"username": "Nouveau_1", "display_name": "  Élodie D.  "})
    assert r.status_code == 200
    assert r.json()["username"] == "nouveau_1" and r.json()["display_name"] == "Élodie D."
    assert client.get("/me").json()["username"] == "nouveau_1"
    assert client.patch("/me", json={"locale": "en"}).json()["display_name"] == "Élodie D."   # champs absents : inchangés
    assert client.patch("/me", json={"username": "NOUVEAU_1"}).status_code == 200            # le sien : pas un conflit
    r = client.patch("/me", json={"username": "Autre"})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "username_taken"}
    assert client.get("/me").json()["username"] == "nouveau_1"
    for bad in ("ab", "admin", "a__b", "_x_y", None, "", "abc\n", "\u212aelvin", "café"):
        assert client.patch("/me", json={"username": bad}).status_code == 422, bad
    assert client.patch("/me", json={"locale": None}).status_code == 422
    assert client.patch("/me", json={"display_name": "x" * 51}).status_code == 422
    assert client.patch("/me", json={"display_name": "a\nb"}).status_code == 422
    assert client.patch("/me", json={"display_name": None}).json()["display_name"] is None
    client.patch("/me", json={"display_name": "Zoé"})
    assert client.patch("/me", json={"display_name": "   "}).json()["display_name"] is None


def test_patch_me_requires_origin_and_login(client, sf):
    make_user(sf, "moi@ex.fr")
    assert client.patch("/me", json={"username": "zzz"}).status_code == 401
    login(client, "moi@ex.fr")
    r = client.patch("/me", json={"username": "zzz"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.get("/me").json()["username"] == "moi"
