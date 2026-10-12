import pytest
from fastapi.testclient import TestClient

from clipfactory import credits
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Clip, Moment, Subscription, UsageCost, Video
from clipfactory.storage import source_key, upload_key, upload_meta_key
from tests.api.conftest import make_user
from tests.stripe_fakes import fake_stripe  # noqa: F401


@pytest.fixture
def client(sf, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


def test_admin_routes_need_the_token(sf, admin_token):
    make_user(sf, "a@ex.fr")
    anonymous = TestClient(app)
    for method, path in [("GET", "/admin/credits/a@ex.fr"), ("GET", "/admin/credits-check"),
                         ("GET", "/admin/usage?all=true"), ("GET", "/admin/margin"), ("DELETE", "/admin/videos/1"),
                         ("PUT", "/admin/users/a@ex.fr/unlimited")]:
        assert anonymous.request(method, path).status_code == 403


def test_adjust_and_check(client, sf):
    u = make_user(sf, "a@ex.fr")
    r = client.post("/admin/credits/a@ex.fr", json={"delta": 50, "pool": "pack", "note": "geste"})
    assert r.status_code == 200 and r.json()["balance"] == {"clips": {"monthly": 0, "pack": 50, "total": 50},
                                                            "minutes": {"monthly": 0, "pack": 0, "total": 0}}
    assert r.json()["entries"][0]["kind"] == "adjust" and r.json()["entries"][0]["note"] == "geste"
    assert r.json()["entries"][0]["unit"] == "clips"
    r = client.post("/admin/credits/a@ex.fr",
                    json={"delta": 120, "pool": "monthly", "unit": "minutes", "note": "geste"})
    assert r.json()["balance"]["minutes"] == {"monthly": 120, "pack": 0, "total": 120}
    assert r.json()["entries"][0]["unit"] == "minutes"
    r = client.post("/admin/credits/a@ex.fr", json={"delta": -60, "pool": "pack", "note": "trop"})
    assert r.status_code == 409
    assert client.post("/admin/credits/a@ex.fr", json={"delta": 0, "note": "rien"}).status_code == 422
    assert client.post("/admin/credits/a@ex.fr", json={"delta": 5, "note": ""}).status_code == 422
    assert client.post("/admin/credits/a@ex.fr", json={"delta": 5, "unit": "heures", "note": "x"}).status_code == 422
    assert client.get("/admin/credits/inconnu@ex.fr").status_code == 404
    assert client.get("/admin/credits-check").json() == {"ok": True, "mismatches": []}
    with sf() as s:
        credits.lock_balance(s, u.id).minutes_pack = 99
        s.commit()
    check = client.get("/admin/credits-check").json()
    assert check["ok"] is False and check["mismatches"] == [
        {"user_id": u.id, "email": "a@ex.fr", "stored": [0, 50, 120, 99], "ledger": [0, 50, 120, 0]}]


def test_margin_route(client, sf):
    r = client.get("/admin/margin?days=7")
    assert r.status_code == 200 and r.json()["days"] == 7
    assert [p["plan"] for p in r.json()["plans"]] == ["decouverte", "clippeur", "pro"]
    assert client.get("/admin/margin?days=0").status_code == 422


def test_unlimited_toggle(client, sf):
    u = make_user(sf, "a@ex.fr")
    assert client.put("/admin/users/a@ex.fr/unlimited", json={"unlimited": True}).json() == \
        {"email": "a@ex.fr", "unlimited": True}
    with sf() as s:
        assert s.get(AppUser, u.id).unlimited is True
    client.put("/admin/users/a@ex.fr/unlimited", json={"unlimited": False})
    with sf() as s:
        assert s.get(AppUser, u.id).unlimited is False


def test_usage_routes(client, sf, profile):
    u = make_user(sf, "a@ex.fr")
    with sf() as s:
        v = Video(profile_id=profile.id, owner_id=u.id, title="V", minutes_reserved=3)
        s.add(v)
        s.flush()
        s.add(UsageCost(video_id=v.id, user_id=u.id, kind="render", duration_ms=60_000, gpu_eur=0.01, brain_eur=0))
        s.commit()
    r = client.get("/admin/usage?email=a@ex.fr&since=2020-01-01").json()
    assert r["email"] == "a@ex.fr" and r["videos"][0]["title"] == "V" and r["totals"]["gpu_eur"] == 0.01
    assert client.get("/admin/usage?all=true").json()["accounts"][0]["videos"] == 1
    assert client.get("/admin/usage").status_code == 422
    assert client.get("/admin/usage?email=a@ex.fr&since=hier").status_code == 422


def test_delete_video_removes_files_and_upload(client, sf, profile, store):
    u = make_user(sf, "a@ex.fr")
    key = upload_key(u.id, "a" * 32 + ".mp4")
    with sf() as s:
        v = Video(profile_id=profile.id, owner_id=u.id, source_path=key)
        s.add(v)
        s.commit()
        vid = v.id
    for k in (source_key(vid), key, upload_meta_key(key)):
        store.put_bytes(k, b"x")
    assert client.delete(f"/admin/videos/{vid}").status_code == 204
    assert not any(store.exists(k) for k in (source_key(vid), key, upload_meta_key(key)))
    with sf() as s:
        assert s.get(Video, vid) is None
    assert client.delete(f"/admin/videos/{vid}").status_code == 404


def test_delete_video_with_clips_and_duplicates(client, sf, profile, store):
    u = make_user(sf, "a@ex.fr")
    with sf() as s:
        original = Video(profile_id=profile.id, owner_id=u.id)
        s.add(original)
        s.flush()
        m = Moment(video_id=original.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
                   selected=True, prompt_version="v")
        s.add(Clip(video_id=original.id, moment=m, start_s=0, end_s=30))
        dup = Video(profile_id=profile.id, owner_id=u.id, state="duplicate", duplicate_of=original.id)
        s.add(dup)
        s.commit()
        vid, dup_id = original.id, dup.id
    assert client.delete(f"/admin/videos/{vid}").status_code == 204
    with sf() as s:
        assert s.get(Video, vid) is None and s.query(Clip).count() == 0 and s.query(Moment).count() == 0
        assert s.get(Video, dup_id).duplicate_of is None                  # le doublon reste, sans original


def test_deleting_an_account_cancels_its_subscription(client, sf, fake_stripe):
    u = make_user(sf, "abonne@ex.fr")
    with sf() as s:
        s.add(Subscription(user_id=u.id, stripe_customer_id="cus_9", stripe_subscription_id="sub_9", plan="pro",
                           status="active"))
        s.commit()
    assert client.delete("/admin/users/abonne@ex.fr").status_code == 204
    assert ("cancel_subscription", "sub_9") in fake_stripe.calls
    with sf() as s:
        assert s.get(AppUser, u.id) is None


def test_account_with_subscription_is_kept_if_stripe_is_down(client, sf):
    u = make_user(sf, "abonne@ex.fr")
    with sf() as s:
        s.add(Subscription(user_id=u.id, stripe_customer_id="cus_9", stripe_subscription_id="sub_9", plan="pro",
                           status="active"))
        s.commit()
    assert client.delete("/admin/users/abonne@ex.fr").status_code == 503      # pas de clé Stripe en test
    with sf() as s:
        assert s.get(AppUser, u.id) is not None
