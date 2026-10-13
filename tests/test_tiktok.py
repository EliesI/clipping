"""Client TikTok : découpage en morceaux, lecture des erreurs, envoi du fichier (réponses simulées, aucun appel réel)."""
import httpx
import pytest

from clipfactory import secretbox, tiktok

MB = 1024 * 1024


def test_small_and_medium_files_go_in_one_chunk():
    assert tiktok.chunks(3 * MB) == (3 * MB, 1)
    assert tiktok.chunks(64 * MB) == (64 * MB, 1)
    assert tiktok.ranges(1000) == [(0, 999)]


def test_large_files_last_chunk_absorbs_the_rest():
    size = 64 * MB + 7 * MB + 123
    chunk, count = tiktok.chunks(size)
    assert (chunk, count) == (10 * MB, size // (10 * MB))
    r = tiktok.ranges(size)
    assert len(r) == count and r[0] == (0, 10 * MB - 1) and r[-1][1] == size - 1
    assert all(b[0] == a[1] + 1 for a, b in zip(r, r[1:]))
    assert r[-1][1] - r[-1][0] + 1 < 128 * MB


def test_empty_file_refused():
    with pytest.raises(ValueError):
        tiktok.chunks(0)


def _respond(monkeypatch, status, body):
    def fake(method, url, **kw):
        return httpx.Response(status, json=body, request=httpx.Request(method, url))
    monkeypatch.setattr(tiktok.httpx, "request", fake)


def test_api_error_envelope_and_flat_token_errors(monkeypatch):
    _respond(monkeypatch, 401, {"error": {"code": "access_token_invalid", "message": "x"}})
    with pytest.raises(tiktok.TikTokError) as e:
        tiktok.creator_info("jeton")
    assert e.value.auth and not e.value.retry and e.value.code == "access_token_invalid"
    assert "jeton" not in str(e.value)
    _respond(monkeypatch, 400, {"error": "invalid_grant", "error_description": "expired"})
    with pytest.raises(tiktok.TikTokError) as e:
        tiktok.refresh("r", "k", "s")
    assert e.value.auth
    _respond(monkeypatch, 503, {})
    with pytest.raises(tiktok.TikTokError) as e:
        tiktok.status("jeton", "p1")
    assert e.value.retry


def test_creator_info_keeps_known_privacy_options(monkeypatch):
    _respond(monkeypatch, 200, {"data": {"creator_nickname": "Sly", "creator_username": "sly",
                                         "privacy_level_options": ["SELF_ONLY", "AUTRE"], "duet_disabled": True,
                                         "max_video_post_duration_sec": 600}, "error": {"code": "ok"}})
    c = tiktok.creator_info("jeton")
    assert c.privacy_options == ["SELF_ONLY"] and c.duet_disabled and c.max_duration_s == 600


def test_creator_info_private_only_before_audit(monkeypatch):
    _respond(monkeypatch, 200, {"data": {"privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]},
                                "error": {"code": "ok"}})
    assert tiktok.creator_info("jeton", private_only=True).privacy_options == ["SELF_ONLY"]
    assert tiktok.creator_info("jeton").privacy_options == ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]
    _respond(monkeypatch, 403, {"error": {"code": "unaudited_client_can_only_post_to_private_accounts"}})
    with pytest.raises(tiktok.TikTokError) as e:
        tiktok.creator_info("jeton")
    assert e.value.code == "unaudited_client_can_only_post_to_private_accounts"


def test_init_direct_and_draft(monkeypatch):
    calls = []

    def fake(method, url, **kw):
        calls.append((url, kw["json"]))
        return httpx.Response(200, json={"data": {"publish_id": "p1", "upload_url": "https://up"},
                                         "error": {"code": "ok"}}, request=httpx.Request(method, url))
    monkeypatch.setattr(tiktok.httpx, "request", fake)
    assert tiktok.init_upload("t", 5000, post_info={"title": "x", "privacy_level": "SELF_ONLY"}) == ("p1", "https://up")
    assert tiktok.init_upload("t", 5000, post_info=None) == ("p1", "https://up")
    assert calls[0][0].endswith("/v2/post/publish/video/init/") and calls[0][1]["post_info"]["title"] == "x"
    assert calls[1][0].endswith("/inbox/video/init/") and "post_info" not in calls[1][1]
    assert calls[0][1]["source_info"] == {"source": "FILE_UPLOAD", "video_size": 5000, "chunk_size": 5000,
                                          "total_chunk_count": 1}


def test_upload_sends_ranges_in_order(monkeypatch, tmp_path):
    path = tmp_path / "v.mp4"
    path.write_bytes(b"x" * 1234)
    sent = []

    def fake(url, content, headers, timeout):
        sent.append((headers["Content-Range"], len(content)))
        return httpx.Response(201, request=httpx.Request("PUT", url))
    monkeypatch.setattr(tiktok.httpx, "put", fake)
    tiktok.upload("https://up", path)
    assert sent == [("bytes 0-1233/1234", 1234)]


def test_upload_expired_url_is_retried(monkeypatch, tmp_path):
    path = tmp_path / "v.mp4"
    path.write_bytes(b"x" * 10)
    monkeypatch.setattr(tiktok.httpx, "put", lambda url, **kw: httpx.Response(403, request=httpx.Request("PUT", url)))
    with pytest.raises(tiktok.TikTokError) as e:
        tiktok.upload("https://up", path)
    assert e.value.retry


def test_secretbox_round_trip_and_wrong_key():
    key, other = secretbox.new_key(), secretbox.new_key()
    sealed = secretbox.seal("jeton-secret", key)
    assert "jeton-secret" not in sealed and secretbox.open_(sealed, key) == "jeton-secret"
    with pytest.raises(secretbox.SecretError):
        secretbox.open_(sealed, other)
    with pytest.raises(secretbox.SecretError):
        secretbox.seal("x", "")
