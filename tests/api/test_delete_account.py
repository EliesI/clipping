import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Clip, Moment, Subscription, Task, UsageCost, UserSession, Video
from tests.api.conftest import ORIGIN, login, make_user
from tests.stripe_fakes import fake_stripe  # noqa: F401


@pytest.fixture
def client(sf, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def owned_video(sf, store, profile_id: int, email: str) -> int:
    with sf() as s:
        user = s.query(AppUser).filter_by(email=email).one()
        v = Video(profile_id=profile_id, owner_id=user.id, title="v")
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=5, score=8, hook="h", reason="r", title_idea="t", flags=[],
                   selected=True, prompt_version="v1")
        s.add(m)
        s.flush()
        s.add(Clip(video_id=v.id, moment_id=m.id, start_s=0, end_s=5, state="to_review"))
        s.add(UsageCost(user_id=user.id, video_id=v.id, kind="ingest", duration_ms=10, worker="local", gpu_eur=0,
                        brain_input_tokens=0, brain_output_tokens=0, brain_eur=0))
        s.commit()
        store.put_bytes(f"videos/{v.id}/source.mp4", b"x")
        store.put_bytes(f"videos/{v.id}/clips/1/renders/classic.mp4", b"x")
        return v.id


def test_delete_account_removes_only_own_data(client, sf, store, profile, fake_stripe):
    make_user(sf, "moi@ex.fr")
    make_user(sf, "autre@ex.fr")
    mine, theirs = owned_video(sf, store, profile.id, "moi@ex.fr"), owned_video(sf, store, profile.id, "autre@ex.fr")
    with sf() as s:
        me = s.query(AppUser).filter_by(email="moi@ex.fr").one()
        s.add(Subscription(user_id=me.id, stripe_customer_id="cus_moi", stripe_subscription_id="sub_moi",
                           plan="clippeur", status="active"))
        s.commit()
        my_id = me.id
    store.put_bytes(f"uploads/{my_id}/{'a' * 32}.mp4", b"x")
    login(client, "moi@ex.fr")
    r = client.request("DELETE", "/me", json={"password": "mauvais!!"})
    assert r.status_code == 400 and list(store.list_keys(f"videos/{mine}/"))
    r = client.request("DELETE", "/me", json={"password": "motdepasse"})
    assert r.status_code == 204 and "cf_session=" in r.headers["set-cookie"]
    assert ("cancel_subscription", "sub_moi") in fake_stripe.calls
    with sf() as s:
        assert [u.email for u in s.query(AppUser)] == ["autre@ex.fr"]
        assert [v.id for v in s.query(Video)] == [theirs]
        assert s.query(Subscription).count() == 0 and s.query(UserSession).count() == 0
        costs = {c.video_id: c.user_id for c in s.query(UsageCost)}
        assert costs[mine] is None and costs[theirs] is not None        # coûts gardés, anonymisés
    assert list(store.list_keys(f"videos/{mine}/")) == [] and list(store.list_keys(f"uploads/{my_id}/")) == []
    assert len(list(store.list_keys(f"videos/{theirs}/"))) == 2
    assert client.get("/me").status_code == 401


def test_delete_account_stripe_failure_keeps_everything(client, sf, store, profile, fake_stripe):
    make_user(sf, "moi@ex.fr")
    mine = owned_video(sf, store, profile.id, "moi@ex.fr")
    with sf() as s:
        me = s.query(AppUser).one()
        s.add(Subscription(user_id=me.id, stripe_customer_id="cus_moi", stripe_subscription_id="sub_moi",
                           plan="pro", status="active"))
        s.commit()
    fake_stripe.fail_cancel = True
    login(client, "moi@ex.fr")
    r = client.request("DELETE", "/me", json={"password": "motdepasse"})
    assert r.status_code == 503 and r.json()["detail"] == {"code": "billing_unavailable"}
    with sf() as s:
        assert s.query(AppUser).count() == 1 and s.query(Video).count() == 1
    assert len(list(store.list_keys(f"videos/{mine}/"))) == 2
    assert client.get("/me").status_code == 200


def test_delete_account_refused_while_a_video_is_processing(client, sf, store, profile, fake_stripe):
    make_user(sf, "moi@ex.fr")
    mine = owned_video(sf, store, profile.id, "moi@ex.fr")
    with sf() as s:
        clip_id = s.query(Clip).filter_by(video_id=mine).one().id
        s.add(Task(kind="render", clip_id=clip_id, payload={"chain": False}))      # rendu lancé depuis l'éditeur
        s.commit()
    login(client, "moi@ex.fr")
    r = client.request("DELETE", "/me", json={"password": "motdepasse"})
    assert r.status_code == 409 and r.json()["detail"] == {"code": "videos_processing"}
    with sf() as s:
        assert s.query(AppUser).count() == 1 and s.query(Video).count() == 1
    assert len(list(store.list_keys(f"videos/{mine}/"))) == 2 and fake_stripe.calls == []


def test_delete_account_without_subscription_and_limits(client, sf, store, fake_stripe):
    make_user(sf, "moi@ex.fr")
    login(client, "moi@ex.fr")
    assert TestClient(app).request("DELETE", "/me", json={"password": "motdepasse"}).status_code == 401
    for _ in range(5):
        assert client.request("DELETE", "/me", json={"password": "mauvais!!"}).status_code == 400
    assert client.request("DELETE", "/me", json={"password": "motdepasse"}).status_code == 429
    assert not [c for c in fake_stripe.calls if c[0] == "cancel_subscription"]
