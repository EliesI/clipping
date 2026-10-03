import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(sf):
    return TestClient(app)


def test_csp_report_legacy_format_is_logged(client, caplog):
    body = {"csp-report": {"effective-directive": "img-src", "blocked-uri": "https://evil.example/x.png",
                           "document-uri": "http://localhost:3010/fr\nfaux"}}
    with caplog.at_level(logging.WARNING, logger="clipfactory.csp"):
        r = client.post("/csp-report", json=body, headers={"content-type": "application/csp-report"})
    assert r.status_code == 204
    msg = caplog.records[-1].getMessage()
    assert caplog.records[-1].levelno == logging.WARNING
    assert "img-src" in msg and "https://evil.example/x.png" in msg and "\n" not in msg


def test_csp_report_reporting_api_format(client, caplog):
    body = [{"type": "csp-violation", "body": {"effectiveDirective": "script-src", "blockedURL": "inline",
                                              "documentURL": "http://localhost:3010/fr"}}]
    with caplog.at_level(logging.WARNING, logger="clipfactory.csp"):
        r = client.post("/csp-report", content=__import__("json").dumps(body),
                        headers={"content-type": "application/reports+json"})
    assert r.status_code == 204 and "script-src" in caplog.records[-1].getMessage()


def test_csp_report_never_errors(client, caplog):
    with caplog.at_level(logging.WARNING, logger="clipfactory.csp"):
        assert client.post("/csp-report", content=b"pas du json").status_code == 204
        assert client.post("/csp-report", content=b"[1, null, {}]").status_code == 204
        assert client.post("/csp-report", content=b"x" * 20_000).status_code == 204     # au-delà de 16 Ko : ignoré
    assert not caplog.records


def test_csp_report_rate_limited_silently(client, caplog):
    body = {"csp-report": {"effective-directive": "img-src", "blocked-uri": "a", "document-uri": "b"}}
    with caplog.at_level(logging.WARNING, logger="clipfactory.csp"):
        codes = {client.post("/csp-report", json=body, headers={"x-forwarded-for": "203.0.113.9"}).status_code
                 for _ in range(3)}
    assert codes == {204}


def _directives(policy: str) -> dict[str, str]:
    return {d.split()[0]: " ".join(d.split()[1:]) for d in (x.strip() for x in policy.split(";")) if d}


def test_caddy_and_next_declare_the_same_policy():
    caddy = re.search(r'Content-Security-Policy-Report-Only\s+"([^"]+)"', (ROOT / "deploy/Caddyfile").read_text()).group(1)
    nxt = (ROOT / "web/next.config.ts").read_text()
    assert "Content-Security-Policy-Report-Only" in nxt
    a = _directives(caddy.replace("{$CSP_STORAGE}", "STORAGE"))
    # le dev (next.config.ts) remplace le stockage par l'adresse locale : on compare le reste, directive par directive
    for name, value in a.items():
        assert f'"{name}' in nxt or f"{name} " in nxt, name
        for token in value.split():
            if token != "STORAGE":
                assert token in nxt, f"{name} {token}"
    assert a["report-uri"] == "/backend/csp-report" and a["frame-ancestors"] == "'none'"
