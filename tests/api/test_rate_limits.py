import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from tests.api.conftest import ORIGIN, login, make_user


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})     # pair « testclient » : jamais exempté
    app.dependency_overrides.clear()


def test_username_available_limited(client):
    for _ in range(60):
        assert client.get("/auth/username-available", params={"username": "libre"}).status_code == 200
    assert client.get("/auth/username-available", params={"username": "libre"}).status_code == 429


def test_signup_limited_per_ip(client):
    # accept_terms : ignoré tant que la tâche 5 n'est pas faite (champ inconnu), exigé ensuite
    for i in range(5):
        r = client.post("/auth/signup", json={"email": f"n{i}@ex.fr", "password": "motdepasse",
                                              "username": f"nouveau{i}", "accept_terms": True})
        assert r.status_code == 201, r.text
        client.cookies.clear()
    r = client.post("/auth/signup", json={"email": "n9@ex.fr", "password": "motdepasse", "username": "nouveau9",
                                          "accept_terms": True})
    assert r.status_code == 429 and r.headers["retry-after"] == "3600"
    assert r.json()["detail"]["code"] == "rate_limited"


def test_login_limited_per_ip(client):
    for i in range(30):   # e-mails différents : la limite par e-mail (10 échecs) ne joue pas
        assert client.post("/auth/login", json={"email": f"x{i}@ex.fr", "password": "mauvais!!"}).status_code == 401
    assert client.post("/auth/login", json={"email": "y@ex.fr", "password": "mauvais!!"}).status_code == 429


def test_feedback_limited_per_account(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    body = {"kind": "idea", "message": "Une idée assez longue", "page": "/fr/app"}
    for _ in range(10):
        assert client.post("/feedback", json=body).status_code == 201
    assert client.post("/feedback", json=body).status_code == 429


def test_login_and_password_change_counters_are_separate(client, sf):
    make_user(sf, "moi@ex.fr")
    for _ in range(10):   # 10 échecs de connexion sur cet e-mail : la connexion est bloquée…
        client.post("/auth/login", json={"email": "moi@ex.fr", "password": "mauvais!!"})
    assert client.post("/auth/login", json={"email": "moi@ex.fr", "password": "motdepasse"}).status_code == 429
    make_user(sf, "autre@ex.fr")
    login(client, "autre@ex.fr")
    for _ in range(5):    # …mais 5 mauvais mots de passe actuels ne bloquent que le changement de mot de passe
        r = client.post("/auth/password", json={"current_password": "mauvais!!", "new_password": "nouveaumdp"})
        assert r.status_code == 400
    r = client.post("/auth/password", json={"current_password": "motdepasse", "new_password": "nouveaumdp"})
    assert r.status_code == 429
    client.cookies.clear()
    assert client.post("/auth/login", json={"email": "autre@ex.fr", "password": "motdepasse"}).status_code == 200


def test_add_video_limited_per_account(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    body = {"url": "https://www.youtube.com/watch?v=abcdefghijk", "profile": "profil-inconnu"}
    for _ in range(30):   # refusé pour une autre raison (profil inconnu, 422), mais compté
        assert client.post("/me/videos", json=body).status_code != 429
    assert client.post("/me/videos", json=body).status_code == 429


def test_upload_start_limited_per_account(client, sf):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    body = {"filename": "notes.txt", "size": 10}
    for _ in range(30):   # format refusé (415), mais compté : rien n'est ouvert dans le stockage
        assert client.post("/me/uploads", json=body).status_code == 415
    assert client.post("/me/uploads", json=body).status_code == 429
