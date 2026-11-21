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


@pytest.fixture
def admin_api(monkeypatch):
    calls = []
    row = {"video_id": 4, "title": "Vegas", "created_at": "2026-10-03T10:00:00+00:00", "state": "done", "minutes": 12,
           "reserved": 12, "refunded": 0, "unlimited_minutes": 7, "clips": 5, "gpu_s": 750.0, "gpu_eur": 0.13,
           "brain_eur": 0.21, "total_eur": 0.34}
    totals = {k: row[k] for k in ("minutes", "reserved", "refunded", "unlimited_minutes", "clips", "gpu_s", "gpu_eur",
                                  "brain_eur", "total_eur")}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params),
                      json.loads(request.content or b"null")))
        path = request.url.path
        if path == "/admin/usage" and request.url.params.get("all") == "true":
            return httpx.Response(200, json={"accounts": [{"email": "a@b.fr", "videos": 1,
                                                           **totals, "is_unlimited": True}]})
        if path == "/admin/usage":
            return httpx.Response(200, json={"email": "a@b.fr", "videos": [row], "totals": totals})
        if path.endswith("/unlimited"):
            return httpx.Response(200, json={"email": "a@b.fr", "unlimited": json.loads(request.content)["unlimited"]})
        if path == "/admin/credits-check":
            return httpx.Response(200, json={"ok": False, "mismatches": [
                {"user_id": 3, "email": "a@b.fr", "stored": [0, 50, 0, 99], "ledger": [0, 50, 0, 40]}]})
        if path.startswith("/admin/credits/"):
            return httpx.Response(200, json={"email": "a@b.fr", "unlimited": False,
                                             "balance": {"clips": {"monthly": 120, "pack": 50, "total": 170},
                                                         "minutes": {"monthly": 600, "pack": 300, "total": 900}},
                                             "entries": [{"id": 1, "delta": 50, "unit": "clips", "pool": "pack",
                                                          "kind": "adjust", "video_id": None, "note": "geste",
                                                          "created_at": "2026-10-03T10:00:00+00:00"}]})
        if path == "/admin/margin":
            return httpx.Response(200, json={"days": int(request.url.params["days"]), "plans": [
                {"plan": "clippeur", "subscribers": 2, "revenue_eur": 58.0, "cost_eur": 2.9, "margin": 0.95,
                 "worst_user_margin": 0.9},
                {"plan": "pro", "subscribers": 0, "revenue_eur": 0, "cost_eur": 0, "margin": None,
                 "worst_user_margin": None}]})
        return httpx.Response(404, json={"detail": "?"})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    return calls


def test_usage_per_video(admin_api):
    r = runner.invoke(cli.app, ["usage", "a@b.fr", "--depuis", "2026-10-01"])
    assert r.exit_code == 0 and "Vegas" in r.output and "0.34" in r.output and "total" in r.output
    assert admin_api[0][2] == {"email": "a@b.fr", "since": "2026-10-01"}


def test_usage_all_accounts(admin_api):
    r = runner.invoke(cli.app, ["usage", "--tous"])
    assert r.exit_code == 0 and "a@b.fr" in r.output and "illimité" in r.output
    assert r.output.splitlines()[1].split()[6] == "7"       # minutes sans débit
    assert admin_api[0][2] == {"all": "true"}


def test_usage_needs_email_or_all_and_a_valid_date(admin_api):
    assert runner.invoke(cli.app, ["usage"]).exit_code == 2
    assert runner.invoke(cli.app, ["usage", "a@b.fr", "--depuis", "hier"]).exit_code == 2
    assert admin_api == []


def test_unlimited_on_and_off(admin_api):
    assert "sans limite" in runner.invoke(cli.app, ["unlimited", "a@b.fr"]).output
    runner.invoke(cli.app, ["unlimited", "a@b.fr", "--off"])
    assert [c[3] for c in admin_api] == [{"unlimited": True}, {"unlimited": False}]


def test_credits_show_and_adjust(admin_api):
    r = runner.invoke(cli.app, ["credits", "a@b.fr"])
    assert r.exit_code == 0 and "geste" in r.output
    assert "170 clips (mois 120, packs 50)" in r.output and "900 min d'analyse (mois 600, packs 300)" in r.output
    assert runner.invoke(cli.app, ["credits", "a@b.fr", "--ajuster", "50"]).exit_code == 2     # --note obligatoire
    assert runner.invoke(cli.app, ["credits", "a@b.fr", "--ajuster", "5", "--note", "x",
                                   "--unite", "heures"]).exit_code == 2
    r = runner.invoke(cli.app, ["credits", "a@b.fr", "--ajuster", "-20", "--note", "correction"])
    assert r.exit_code == 0
    assert admin_api[-2][:2] == ("POST", "/admin/credits/a@b.fr")
    assert admin_api[-2][3] == {"delta": -20, "pool": "pack", "unit": "clips", "note": "correction"}
    runner.invoke(cli.app, ["credits", "a@b.fr", "--ajuster", "60", "--unite", "minutes", "--note", "geste"])
    assert admin_api[-2][3] == {"delta": 60, "pool": "pack", "unit": "minutes", "note": "geste"}


def test_marge_prints_each_plan(admin_api):
    r = runner.invoke(cli.app, ["marge", "--jours", "7"])
    assert r.exit_code == 0 and "sur 7 jours" in r.output
    assert admin_api[0][:3] == ("GET", "/admin/margin", {"days": "7"})
    clippeur, pro = r.output.splitlines()[2:4]
    assert clippeur.split() == ["clippeur", "2", "58.00", "2.90", "95", "%", "90", "%"]
    assert pro.split()[-2:] == ["-", "-"]


def test_credits_check_reports_mismatch(admin_api):
    r = runner.invoke(cli.app, ["credits", "check"])
    assert r.exit_code == 1 and "a@b.fr" in r.output
    assert "[0, 50, 0, 99]" in r.output and "minutes packs" in r.output


def test_billing_portal_setup(monkeypatch):
    from clipfactory import billing
    monkeypatch.setattr(billing, "setup_portal", lambda: "bpc_1")
    r = runner.invoke(cli.app, ["billing", "portal-setup"])
    assert r.exit_code == 0 and "bpc_1" in r.output

    def unavailable():
        raise billing.BillingUnavailable("CF_STRIPE_SECRET_KEY absent de .env")
    monkeypatch.setattr(billing, "setup_portal", unavailable)
    r = runner.invoke(cli.app, ["billing", "portal-setup"])
    assert r.exit_code == 1 and "CF_STRIPE_SECRET_KEY" in r.output


@pytest.fixture
def gpu_api(monkeypatch):
    calls = []
    state = {"mode": "runpod", "initial_mode": "runpod", "ready": 2, "ready_pc_only": 3, "running_local": 1, "local_alive": True,
             "agent_alive": False,
             "runpod_configured": True, "max_inflight": 3,
             "workers": [{"name": "pc-elies", "kind": "local", "seen_s": 4}],
             "inflight": [{"task_id": 12, "kind": "render", "runpod_id": "rp-abc", "since_s": 35}]}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"null")
        calls.append((request.method, request.url.path, body))
        if request.url.path == "/admin/gpu/mode":
            return httpx.Response(200, json={**state, "mode": body["mode"]})
        if request.url.path == "/admin/gpu":
            return httpx.Response(200, json=state)
        if request.url.path == "/admin/runpod-billing":
            day = {"day": "2026-10-02", "billed_eur": 1.72, "billed_s": 40000, "tasks_eur": 1.2, "tasks_s": 7000,
                   "gap_eur": 0.52, "gap_pct": 30.2}
            return httpx.Response(200, json={"since": "2026-10-01", "days": [day],
                                             "total": {"billed_eur": 1.72, "tasks_eur": 1.2, "gap_eur": 0.52,
                                                       "gap_pct": 30.2}})
        return httpx.Response(404, json={"detail": "inconnu"})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    return calls


def test_gpu_mode_shows_and_sets(gpu_api):
    assert "mode GPU : runpod" in runner.invoke(cli.app, ["gpu", "mode"]).output
    out = runner.invoke(cli.app, ["gpu", "mode", "hybride"])
    assert out.exit_code == 0 and "mode GPU : hybride" in out.output
    assert gpu_api[-1] == ("PUT", "/admin/gpu/mode", {"mode": "hybride"})
    assert runner.invoke(cli.app, ["gpu", "mode", "turbo"]).exit_code == 2


def test_gpu_status(gpu_api):
    out = runner.invoke(cli.app, ["gpu", "status"]).output
    assert "mode GPU : runpod" in out and "prêtes : 2" in out and "réservées au PC : 3" in out
    assert "pc-elies" in out and "vu il y a 4 s" in out
    assert "tâche 12" in out and "rp-abc" in out and "35 s" in out


def test_gpu_status_pc_line(gpu_api, monkeypatch):
    out = runner.invoke(cli.app, ["gpu", "status"]).output
    assert "\nPC : actif\n" in out and "\nPC agent : inactif\n" in out
    orig = cli.client

    def inactive():
        c = orig()
        real = c.request
        c.request = lambda *a, **k: _Inactive(real(*a, **k))
        return c

    class _Inactive:
        def __init__(self, r): self._r = r
        def raise_for_status(self): return self._r.raise_for_status()
        def json(self): return {**self._r.json(), "local_alive": False, "agent_alive": True}
        def __getattr__(self, n): return getattr(self._r, n)
    monkeypatch.setattr(cli, "client", inactive)
    out = runner.invoke(cli.app, ["gpu", "status"]).output
    assert "\nPC : inactif\n" in out and "\nPC agent : actif\n" in out


def test_usage_runpod_shows_the_gap(gpu_api):
    out = runner.invoke(cli.app, ["usage", "--runpod", "--depuis", "2026-10-01"])
    assert out.exit_code == 0
    assert "2026-10-02" in out.output and "1.72" in out.output and "+0.52" in out.output and "30.2 %" in out.output
    assert gpu_api[-1][1] == "/admin/runpod-billing"


def test_runpod_check(monkeypatch):
    from clipfactory import runpod_api
    from tests.gpu_fakes import FakeRunPod
    rp = FakeRunPod()
    monkeypatch.setattr(runpod_api, "from_settings", lambda: rp)
    out = runner.invoke(cli.app, ["runpod", "check"])
    assert out.exit_code == 0 and "joignable" in out.output and "prêtes 1" in out.output
    out = runner.invoke(cli.app, ["runpod", "check", "--ping"])
    assert out.exit_code == 0 and "NVIDIA L4" in out.output and "stockage : ok" in out.output
    rp.ping_result = {**rp.ping_result, "cuda": False}
    assert runner.invoke(cli.app, ["runpod", "check", "--ping"]).exit_code == 1
    rp.down = True
    assert runner.invoke(cli.app, ["runpod", "check"]).exit_code == 1
    monkeypatch.setattr(runpod_api, "from_settings", lambda: None)
    out = runner.invoke(cli.app, ["runpod", "check"])
    assert out.exit_code == 1 and "CF_RUNPOD_API_KEY" in out.output


def _bench_report(state: str, finished: bool) -> dict:
    return {"video_id": 5, "state": state, "error": None, "mode": "choose", "finished": finished,
            "source_min": 60.0, "credits": 42, "passages": 7, "passages_failed": 1, "clips": 6, "wall_s": 1500,
            "preanalysis_wall_s": 360, "gpu_eur": 0.2, "brain_eur": 0.3, "total_eur": 0.5, "preanalysis_eur": 0.2,
            "preanalysis_eur_per_h": 0.2, "clips_eur": 0.3, "billed": 7, "eur_per_passage_billed": 0.0429,
            "eur_per_clip": 0.05,
            "stages": [{"kind": "preanalyze", "tasks": 1, "seconds": 300.0, "billed_s": 290.0, "gpu_eur": 0.05,
                        "brain_eur": 0.15, "workers": ["runpod"]}],
            "offers": [{"offer": "Pro 59 € (20 h, 145 clips)", "hours": 20, "clips": 145, "analysis_eur": 4.0,
                        "clips_eur": 6.22, "plan_margin": 0.83}]}


def test_bench_sends_the_file_chooses_waits_and_restores_the_mode(monkeypatch, tmp_path):
    from clipfactory import blobstore
    calls, sent = [], []
    polls = iter([_bench_report("preanalyzing", False), _bench_report("choosing", False),
                  _bench_report("done", False), _bench_report("done", True)])

    def handler(request):
        body = json.loads(request.content or b"null")
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/admin/bench":
            return httpx.Response(200, json={"user_id": 3, "upload_key": "uploads/3/" + "a" * 32 + ".mp4"})
        if path == "/admin/gpu":
            return httpx.Response(200, json={"mode": "local"})
        if path == "/admin/gpu/mode":
            return httpx.Response(200, json={"mode": body["mode"]})
        if path == "/admin/bench/start":
            return httpx.Response(201, json={"video_id": 5, "state": "preanalyzing", "credits": 0})
        if path == "/admin/bench/5/choose":
            return httpx.Response(201, json={"created": 7})
        if path == "/admin/bench/5":
            return httpx.Response(200, json=next(polls))
        return httpx.Response(404, json={"detail": path})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    monkeypatch.setattr(cli, "_probe_duration", lambda path: 3600.0)
    monkeypatch.setattr(blobstore, "put_file", lambda key, path, content_type=None: sent.append((key, path.name)))
    src = tmp_path / "reference.mp4"
    src.write_bytes(b"x")
    out = runner.invoke(cli.app, ["bench", str(src), "--mode", "runpod", "--intervalle", "0"])
    assert out.exit_code == 0, out.output
    assert sent == [("uploads/3/" + "a" * 32 + ".mp4", "reference.mp4")]
    assert [c[1] for c in calls].count("/admin/bench/5/choose") == 1               # choix fait une seule fois
    modes = [c[2]["mode"] for c in calls if c[1] == "/admin/gpu/mode"]
    assert modes == ["runpod", "local"]                                         # mode rétabli
    assert "0.2000 €/h de source" in out.output and "0.0429 € par passage facturé" in out.output
    assert "0.0500 €/clip" in out.output
    assert "Pro 59 € (20 h, 145 clips)" in out.output and "7 passages en file" in out.output
    assert "marge 83 % (analyse 4.00 € ; clips 6.22 €)" in out.output
    assert "preanalyze" in out.output and "runpod" in out.output


def test_bench_refuses_a_missing_file_or_a_real_account(tmp_path):
    assert runner.invoke(cli.app, ["bench", "/nulle/part.mp4"]).exit_code == 1
    src = tmp_path / "ref.mp4"
    src.write_bytes(b"x")
    assert runner.invoke(cli.app, ["bench", str(src), "--compte", "moi@clipy.fr"]).exit_code == 2


def test_bench_prints_the_report_when_the_choice_is_refused(monkeypatch, tmp_path):
    from clipfactory import blobstore

    def handler(request):
        path = request.url.path
        if path == "/admin/bench":
            return httpx.Response(200, json={"user_id": 3, "upload_key": "uploads/3/" + "a" * 32 + ".mp4"})
        if path == "/admin/bench/start":
            return httpx.Response(201, json={"video_id": 5, "state": "preanalyzing", "credits": 0})
        if path == "/admin/bench/5/choose":
            return httpx.Response(400, json={"detail": "aucun moment coché d'office : rien à traiter"})
        return httpx.Response(200, json=_bench_report("choosing", False))

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    monkeypatch.setattr(cli, "_probe_duration", lambda path: 3600.0)
    monkeypatch.setattr(blobstore, "put_file", lambda key, path, content_type=None: None)
    src = tmp_path / "reference.mp4"
    src.write_bytes(b"x")
    out = runner.invoke(cli.app, ["bench", str(src), "--intervalle", "0"])
    assert out.exit_code == 1 and "0.2000 €/h de source" in out.output


AFF = {"slug": "toto", "email": "toto@ex.fr", "code": "TOTO", "rate": 25, "months": 12, "discount_percent": 20,
       "discount_months": 1, "payout_mode": "auto", "status": "active", "stripe_account_id": None, "note": None,
       "clicks": 12, "clicks_30d": 12, "signups": 3, "paying": 1, "pending_cents": 725, "due_cents": 1450,
       "paid_cents": 0}


@pytest.fixture
def affilie_api(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, json.loads(request.content or b"null")))
        path = request.url.path
        if path == "/admin/affiliates" and request.method == "POST":
            return httpx.Response(201, json=AFF)
        if path == "/admin/affiliates":
            return httpx.Response(200, json=[AFF])
        if path == "/admin/affiliates/toto/pay":
            return httpx.Response(200, json={"payout": {"id": 1, "date": "2026-10-11T10:00:00+00:00",
                                                        "mode": "manual", "amount_cents": 1450, "reference": "VIR"},
                                             **AFF})
        if path == "/admin/affiliates/payouts/auto":
            return httpx.Response(200, json={"payouts": [], "errors": ["toto : solde insuffisant"]})
        return httpx.Response(404, json={"detail": "?"})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://api"))
    return calls


def test_affilie_create_list_and_pay(affilie_api):
    r = runner.invoke(cli.app, ["affilie", "creer", "toto@ex.fr", "toto", "--mois", "0", "--manuel"])
    assert r.exit_code == 0 and "TOTO" in r.output
    assert affilie_api[0][2] == {"email": "toto@ex.fr", "slug": "toto", "code": None, "rate": 25, "months": None,
                                      "discount_percent": 20, "discount_months": 1, "payout_mode": "manual",
                                      "note": None}
    assert "dû 14,50 €" in runner.invoke(cli.app, ["affilie", "liste"]).output
    r = runner.invoke(cli.app, ["affilie", "payer", "toto", "--reference", "VIR"])
    assert "14,50 € marqués versés" in r.output and affilie_api[-1][2] == {"reference": "VIR"}
    r = runner.invoke(cli.app, ["affilie", "payer", "--auto"])
    assert r.exit_code == 1 and "solde insuffisant" in r.output
