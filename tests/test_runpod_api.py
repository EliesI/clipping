"""Client RunPod : requêtes envoyées et erreurs typées, avec un transport simulé (aucun réseau)."""
import json
from datetime import datetime, timezone

import httpx
import pytest

from clipfactory.runpod_api import RunPodClient, RunPodNotFound, RunPodUnavailable, from_settings
from clipfactory.settings import get_settings


def client_with(handler):
    return RunPodClient("rpa_KEY", "ep123", transport=httpx.MockTransport(handler))


def test_run_sends_the_job_with_its_policy():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content))
        return httpx.Response(200, json={"id": "job-1", "status": "IN_QUEUE"})

    assert client_with(handler).run({"task_id": 4}, 1800) == "job-1"
    assert seen["url"] == "https://api.runpod.ai/v2/ep123/run" and seen["auth"] == "Bearer rpa_KEY"
    assert seen["body"] == {"input": {"task_id": 4}, "policy": {"executionTimeout": 1_800_000, "ttl": 5_400_000}}


def test_status_cancel_health_and_runsync_paths():
    paths = []

    def handler(request):
        paths.append((request.method, request.url.path, request.url.query.decode()))
        return httpx.Response(200, json={"status": "COMPLETED", "executionTime": 12})

    c = client_with(handler)
    assert c.status("job-1")["executionTime"] == 12
    c.cancel("job-1")
    c.health()
    c.runsync({"kind": "ping"}, wait_s=90)
    assert paths == [("GET", "/v2/ep123/status/job-1", ""), ("POST", "/v2/ep123/cancel/job-1", ""),
                     ("GET", "/v2/ep123/health", ""), ("POST", "/v2/ep123/runsync", "wait=90000")]


@pytest.mark.parametrize("response, error", [
    (httpx.Response(404, json={"error": "not found"}), RunPodNotFound),
    (httpx.Response(500, text="boom"), RunPodUnavailable),
    (httpx.Response(429, text="slow down"), RunPodUnavailable),
    (httpx.Response(401, text="bad key"), RunPodUnavailable),
])
def test_errors_are_typed(response, error):
    with pytest.raises(error):
        client_with(lambda request: response).status("job-1")


def test_network_error_is_unavailable():
    def handler(request):
        raise httpx.ConnectError("pas de réseau")

    with pytest.raises(RunPodUnavailable, match="injoignable"):
        client_with(handler).run({}, 60)


def test_billing_asks_for_daily_buckets_of_the_endpoint():
    seen = {}

    def handler(request):
        seen["url"] = request.url
        return httpx.Response(200, json=[{"amount": 1.5, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 9000}])

    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    end = datetime(2026, 10, 3, 12, tzinfo=timezone.utc)
    assert client_with(handler).billing(start, end)[0]["amount"] == 1.5
    url = seen["url"]
    assert url.host == "rest.runpod.io" and url.path == "/v1/billing/endpoints"
    assert dict(url.params) == {"bucketSize": "day", "endpointId": "ep123", "grouping": "endpointId",
                                "startTime": "2026-10-01T00:00:00Z", "endTime": "2026-10-03T12:00:00Z"}


def test_from_settings_needs_key_and_endpoint(monkeypatch):
    monkeypatch.delenv("CF_RUNPOD_API_KEY", raising=False)
    get_settings.cache_clear()
    assert from_settings() is None
    monkeypatch.setenv("CF_RUNPOD_API_KEY", "rpa_x")
    monkeypatch.setenv("CF_RUNPOD_ENDPOINT_ID", "ep9")
    get_settings.cache_clear()
    c = from_settings()
    assert c is not None and c.endpoint_id == "ep9"
    get_settings.cache_clear()


def test_release_moves_the_endpoint_template_to_the_new_image_only_once():
    template = {"id": "tpl1", "imageName": "ghcr.io/x/clipy-gpu:old", "env": {"A": "1"}}
    patches = []

    def handler(request):
        if request.method == "PATCH":
            patches.append((request.url.path, json.loads(request.content)))
            template.update(json.loads(request.content))
            return httpx.Response(200, json=template)
        if request.url.path == "/v1/endpoints/ep123":
            return httpx.Response(200, json={"id": "ep123", "templateId": "tpl1"})
        return httpx.Response(200, json=[{"id": "autre"}, template])

    c = client_with(handler)
    assert c.release("ghcr.io/x/clipy-gpu:new")["imageName"] == "ghcr.io/x/clipy-gpu:new"
    assert patches == [("/v1/templates/tpl1", {"imageName": "ghcr.io/x/clipy-gpu:new"})]   # variables intactes
    c.release("ghcr.io/x/clipy-gpu:new")
    assert len(patches) == 1                                     # déjà sur cette image : rien à faire
