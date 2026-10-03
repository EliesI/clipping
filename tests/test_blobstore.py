import time

import httpx
import pytest

from clipfactory.settings import get_settings


def test_put_get_stat_delete(store, tmp_path):
    src = tmp_path / "a.mp4"
    src.write_bytes(b"0123456789")
    store.put_file("videos/1/source.mp4", src)
    store.put_bytes("videos/1/transcript.json", b'{"words": []}')
    assert store.exists("videos/1/source.mp4") and not store.exists("videos/1/autre.mp4")
    info = store.stat("videos/1/source.mp4")
    assert info.size == 10 and info.etag and info.last_modified is not None
    assert store.stat("absent") is None
    assert store.get_bytes("videos/1/transcript.json") == b'{"words": []}'
    dest = tmp_path / "sortie" / "b.mp4"
    store.get_file("videos/1/source.mp4", dest)
    assert dest.read_bytes() == b"0123456789"
    assert [p.name for p in dest.parent.iterdir()] == ["b.mp4"]          # aucun fichier partiel laissé
    store.delete("videos/1/source.mp4")
    store.delete("videos/1/source.mp4")                                  # supprimer un absent : sans erreur
    assert not store.exists("videos/1/source.mp4")


def test_missing_object_raises_not_found(store, tmp_path):
    with pytest.raises(store.StorageNotFound):
        store.get_bytes("videos/9/absent.json")
    with pytest.raises(store.StorageNotFound):
        store.get_file("videos/9/absent.mp4", tmp_path / "x.mp4")
    assert not (tmp_path / "x.mp4").exists()


def test_list_and_delete_prefix(store):
    for k in ("videos/1/clips/2/plan.json", "videos/1/clips/2/assets/a.png", "videos/1/clips/3/plan.json"):
        store.put_bytes(k, b"x")
    assert sorted(store.list_keys("videos/1/clips/2/")) == ["videos/1/clips/2/assets/a.png", "videos/1/clips/2/plan.json"]
    assert store.delete_prefix("videos/1/clips/2/") == 2
    assert list(store.list_keys("videos/1/")) == ["videos/1/clips/3/plan.json"]


def test_signed_url_downloads_with_name_and_type(store):
    store.put_bytes("videos/1/clips/2/renders/classic.mp4", b"mp4data", "video/mp4")
    url = store.signed_url("videos/1/clips/2/renders/classic.mp4", download_name="clipy-clip-2.mp4",
                           content_type="video/mp4")
    assert url.startswith(get_settings().s3_public_endpoint)
    r = httpx.get(url)
    assert r.status_code == 200 and r.content == b"mp4data"
    assert r.headers["content-disposition"] == 'attachment; filename="clipy-clip-2.mp4"'
    assert r.headers["content-type"] == "video/mp4"
    # lecture en ligne : pas de Content-Disposition imposé, lecture par morceaux (Range) acceptée
    r = httpx.get(store.signed_url("videos/1/clips/2/renders/classic.mp4"), headers={"Range": "bytes=0-2"})
    assert r.status_code == 206 and r.content == b"mp4" and "attachment" not in r.headers.get("content-disposition", "")


def test_signed_url_expires(store, monkeypatch):
    store.put_bytes("k.txt", b"x")
    monkeypatch.setenv("CF_SIGNED_URL_TTL_S", "1")
    get_settings.cache_clear()
    url = store.signed_url("k.txt")
    time.sleep(2.5)
    assert httpx.get(url).status_code == 403


def test_internal_url_uses_internal_endpoint(store):
    store.put_bytes("k.txt", b"x")
    assert store.signed_url("k.txt", internal=True).startswith(get_settings().s3_endpoint)


def test_unreachable_endpoint_raises_unavailable(store, monkeypatch):
    monkeypatch.setenv("CF_S3_ENDPOINT", "http://127.0.0.1:1")
    get_settings.cache_clear()
    with pytest.raises(store.StorageUnavailable):
        store.get_bytes("k.txt")
    with pytest.raises(store.StorageUnavailable):
        store.exists("k.txt")


def test_cors_rules_allow_any_origin_for_media():
    from clipfactory.blobstore import CORS_RULES
    rule = CORS_RULES["CORSRules"][0]
    assert rule["AllowedOrigins"] == ["*"] and set(rule["AllowedMethods"]) == {"GET", "HEAD"}
    assert {"Content-Range", "Accept-Ranges", "Content-Length"} <= set(rule["ExposeHeaders"])


class FakeS3:
    def __init__(self, errors):
        self.errors, self.rules = errors, None

    def delete_objects(self, **kw):
        return {"Errors": self.errors} if self.errors else {}

    def put_bucket_lifecycle_configuration(self, **kw):
        self.rules = kw["LifecycleConfiguration"]["Rules"]


def test_delete_prefix_fails_on_partial_error(store, monkeypatch):
    from clipfactory import blobstore
    monkeypatch.setattr(blobstore, "list_keys", lambda prefix: iter(["videos/9/a.txt"]))
    monkeypatch.setattr(blobstore, "_s3", lambda public=False: FakeS3([{"Key": "videos/9/a.txt", "Code": "InternalError"}]))
    with pytest.raises(blobstore.StorageUnavailable):
        blobstore.delete_prefix("videos/9/")


def test_expiration_rule_covers_uploads_only(monkeypatch):
    from clipfactory import blobstore
    fake = FakeS3([])
    monkeypatch.setattr(blobstore, "_s3", lambda public=False: fake)
    blobstore.set_expiration(120)
    assert [r["Filter"]["Prefix"] for r in fake.rules] == ["uploads/", "uploads/"]
    assert fake.rules[1]["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}


def test_multipart_upload_in_parts(store):
    key = "uploads/1/" + "e" * 32 + ".mp4"
    mp = store.multipart_start(key, "video/mp4")
    a, b = b"a" * (5 * 1024 * 1024), b"b" * 1000          # 5 Mio : taille minimale d'une partie non finale
    store.multipart_put(key, mp, 2, b)
    store.multipart_put(key, mp, 1, a)
    assert [p["PartNumber"] for p in store.multipart_parts(key, mp)] == [1, 2]
    assert not store.exists(key)                         # invisible avant la fin
    store.multipart_complete(key, mp)
    assert store.get_bytes(key) == a + b


def test_multipart_abort_and_list_objects(store):
    key = "uploads/1/" + "f" * 32 + ".mp4"
    mp = store.multipart_start(key)
    store.multipart_put(key, mp, 1, b"x")
    store.multipart_abort(key, mp)
    store.multipart_abort(key, mp)                       # déjà abandonné : sans erreur
    with pytest.raises(store.StorageNotFound):
        store.multipart_parts(key, mp)
    store.put_bytes("uploads/2/a.mp4", b"12345")
    store.put_bytes("uploads/2/a.mp4.json", b"{}")
    found = dict(store.list_objects("uploads/2/"))
    assert set(found) == {"uploads/2/a.mp4", "uploads/2/a.mp4.json"} and found["uploads/2/a.mp4"].size == 5
