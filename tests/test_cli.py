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
