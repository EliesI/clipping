import json

import httpx
import pytest
from typer.testing import CliRunner

from clipfactory import cli

runner = CliRunner()


@pytest.fixture
def api(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, json.loads(request.content or b"null")))
        if request.url.path == "/videos" and request.method == "POST":
            return httpx.Response(201, json={"id": 7, "state": "queued", "url": None, "title": None, "existing": False})
        if request.url.path == "/videos/7":
            return httpx.Response(200, json={
                "id": 7, "state": "processing", "url": "u", "title": "Vegas", "existing": False, "language": "en",
                "duration_s": 1800, "error": None,
                "clips": [{"id": 3, "video_id": 7, "state": "to_review", "start_s": 1, "end_s": 40, "qa_score": 9,
                           "title_idea": "Pari"}],
                "tasks": [{"id": 1, "kind": "transcribe", "state": "done", "video_id": 7, "clip_id": None,
                           "attempts": 1, "duration_ms": 253000, "error": None, "payload": {}}]})
        if request.url.path == "/admin/assign-owner":
            return httpx.Response(200, json={"video_ids": [1, 2]})
        if request.url.path == "/admin/videos/4/cam":
            box = json.loads(request.content)["box"]
            return httpx.Response(200, json={"video_id": 4, "cam_box": box})
        if request.url.path == "/admin/feedback":
            return httpx.Response(200, json=[{"id": 1, "email": "a@b.fr", "kind": "idea", "message": "Super\x1b[2J",
                                              "page": "/fr/app", "created_at": "2026-10-03T10:00:00+00:00"}])
        return httpx.Response(202, json={"id": 9, "kind": "render", "state": "pending", "video_id": None,
                                         "clip_id": 3, "attempts": 0, "duration_ms": None, "error": None,
                                         "payload": {}})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    return calls


def test_add_url(api):
    result = runner.invoke(cli.app, ["add", "https://youtu.be/abc", "--profile", "default"])
    assert result.exit_code == 0 and "vidéo 7" in result.output
    assert api == [("POST", "/videos", {"url": "https://youtu.be/abc", "profile": "default"})]


def test_add_local_file_copies_into_inbox(api, data_dir, tmp_path):
    src = tmp_path / "talk.mp4"
    src.write_bytes(b"x")
    result = runner.invoke(cli.app, ["add", str(src)])
    assert result.exit_code == 0
    assert (data_dir / "inbox" / "talk.mp4").read_bytes() == b"x"
    assert api[0][2] == {"path": "talk.mp4", "profile": "default"}


def test_add_missing_file(api):
    result = runner.invoke(cli.app, ["add", "/nulle/part.mp4"])
    assert result.exit_code == 1 and api == []


def test_status_shows_clips_and_stage_durations(api):
    result = runner.invoke(cli.app, ["status", "7"])
    assert result.exit_code == 0
    assert "processing" in result.output and "transcribe" in result.output and "253" in result.output
    assert "#3" in result.output and "Pari" in result.output


def test_rerender(api):
    result = runner.invoke(cli.app, ["rerender", "3", "--template", "bold"])
    assert result.exit_code == 0 and api[0] == ("POST", "/clips/3/rerender", {"template": "bold"})


def _mock(monkeypatch, handler):
    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))


def test_network_error_is_readable(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refusé")

    _mock(monkeypatch, handler)
    result = runner.invoke(cli.app, ["status", "7"])
    assert result.exit_code == 1
    assert "API injoignable" in result.output and "Traceback" not in result.output


def test_add_identical_inbox_file_is_reused(api, data_dir, tmp_path):
    (data_dir / "inbox").mkdir(parents=True)
    (data_dir / "inbox" / "talk.mp4").write_bytes(b"x")
    src = tmp_path / "talk.mp4"
    src.write_bytes(b"x")
    result = runner.invoke(cli.app, ["add", str(src)])
    assert result.exit_code == 0
    assert api[0][2] == {"path": "talk.mp4", "profile": "default"}


def test_add_different_inbox_file_is_refused(api, data_dir, tmp_path):
    (data_dir / "inbox").mkdir(parents=True)
    (data_dir / "inbox" / "talk.mp4").write_bytes(b"ancien")
    src = tmp_path / "talk.mp4"
    src.write_bytes(b"nouveau")
    result = runner.invoke(cli.app, ["add", str(src)])
    assert result.exit_code == 1 and api == []
    assert (data_dir / "inbox" / "talk.mp4").read_bytes() == b"ancien"
    assert "renomm" in result.output


@pytest.mark.parametrize("code", [404, 409])
def test_http_errors_exit_1_with_status(monkeypatch, code):
    _mock(monkeypatch, lambda request: httpx.Response(code, json={"detail": "non"}))
    result = runner.invoke(cli.app, ["retry", "5"])
    assert result.exit_code == 1 and str(code) in result.output


def test_admin_token_error_gives_hint(monkeypatch):
    _mock(monkeypatch, lambda request: httpx.Response(403, json={"detail": "jeton d'administration requis"}))
    result = runner.invoke(cli.app, ["list"])
    assert result.exit_code == 1 and "403" in result.output
    assert "CF_ADMIN_TOKEN" in result.output and "docker compose up -d api" in result.output


def test_list_regen_retry_and_status_without_id(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path == "/clips":
            return httpx.Response(200, json=[{"id": 3, "video_id": 7, "qa_score": None, "title_idea": "Pari"}])
        if request.url.path == "/videos":
            return httpx.Response(200, json=[{"id": 7, "state": "done", "title": "Vegas", "url": None}])
        return httpx.Response(202, json={"id": 9, "state": "pending"})

    _mock(monkeypatch, handler)
    r = runner.invoke(cli.app, ["list", "--state", "approved"])
    assert r.exit_code == 0 and "#3" in r.output and "Pari" in r.output and "-" in r.output
    assert seen[-1] == ("GET", "/clips", {"state": "approved"})
    r = runner.invoke(cli.app, ["regen-meta", "3"])
    assert r.exit_code == 0 and "tâche 9" in r.output and seen[-1][1] == "/clips/3/regen-meta"
    r = runner.invoke(cli.app, ["retry", "5"])
    assert r.exit_code == 0 and "pending" in r.output and seen[-1][1] == "/tasks/5/retry"
    r = runner.invoke(cli.app, ["status"])
    assert r.exit_code == 0 and "Vegas" in r.output and seen[-1][1] == "/videos"


def test_assign_owner(api):
    result = runner.invoke(cli.app, ["assign-owner", "moi@ex.fr"])
    assert result.exit_code == 0 and "2 vidéo(s) rattachée(s) à moi@ex.fr" in result.output
    assert api[-1] == ("POST", "/admin/assign-owner", {"email": "moi@ex.fr", "video_ids": None})


def test_client_sends_admin_token(monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_ADMIN_TOKEN", "secret")
    get_settings.cache_clear()
    try:
        assert cli.client().headers["X-Admin-Token"] == "secret"
    finally:
        get_settings.cache_clear()


def test_feedback(api):
    result = runner.invoke(cli.app, ["feedback"])
    assert result.exit_code == 0 and "a@b.fr" in result.output and "Super" in result.output
    assert "\x1b" not in result.output


def test_cam_sets_and_clears_the_webcam_box(api):
    result = runner.invoke(cli.app, ["cam", "4", "16", "266", "304", "168"])
    assert result.exit_code == 0 and "16, 266, 304, 168" in result.output
    assert api[-1] == ("PUT", "/admin/videos/4/cam", {"box": [16, 266, 304, 168]})
    result = runner.invoke(cli.app, ["cam", "4", "--clear"])
    assert result.exit_code == 0 and api[-1] == ("PUT", "/admin/videos/4/cam", {"box": None})
    assert "à détecter" in result.output
    result = runner.invoke(cli.app, ["cam", "4", "--none"])
    assert result.exit_code == 0 and api[-1] == ("PUT", "/admin/videos/4/cam", {"box": []})
    assert "aucune" in result.output


def test_cam_needs_four_values_or_clear(api):
    assert runner.invoke(cli.app, ["cam", "4", "16", "266"]).exit_code != 0
    assert runner.invoke(cli.app, ["cam", "4"]).exit_code != 0
    assert runner.invoke(cli.app, ["cam", "4", "1", "2", "3", "4", "--clear"]).exit_code != 0
    assert runner.invoke(cli.app, ["cam", "4", "--none", "--clear"]).exit_code != 0
    assert api == []


def test_storage_cors_prints_rules_when_not_allowed(monkeypatch):
    from botocore.exceptions import ClientError

    from clipfactory import blobstore

    def denied():
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "PutBucketCors")

    monkeypatch.setattr(blobstore, "set_cors", denied)
    result = runner.invoke(cli.app, ["storage", "cors"])
    assert result.exit_code == 0
    assert "Cloudflare" in result.output
    assert json.loads(result.output.split(":\n", 1)[1]) == blobstore.CORS_RULES["CORSRules"]


def test_storage_init_survives_cors_denied(monkeypatch):
    from botocore.exceptions import ClientError

    from clipfactory import blobstore

    def denied():
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "no"}}, "PutBucketCors")

    monkeypatch.setattr(blobstore, "ensure_bucket", lambda: None)
    monkeypatch.setattr(blobstore, "set_cors", denied)
    result = runner.invoke(cli.app, ["storage", "init"])
    assert result.exit_code == 0
    assert "clip storage cors" in result.output
