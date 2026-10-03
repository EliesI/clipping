import re
from pathlib import Path

import pytest

from clipfactory.legal import load_legal

CONFIG = Path(__file__).resolve().parents[1] / "config"


def test_shipped_legal_file_is_complete():
    info = load_legal(CONFIG)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", info.version)
    e = info.editeur
    siren = e.siren.replace(" ", "")
    assert re.fullmatch(r"\d{9}", siren) and e.siret.replace(" ", "").startswith(siren)
    assert len(e.siret.replace(" ", "")) == 14
    assert "@" in e.email_contact and e.adresse and e.directeur_publication and e.denomination
    assert e.email_contact == "elieshariate@outlook.fr" and e.telephone == "07 86 88 19 09"
    assert "293 B" in e.tva
    assert {h.id for h in info.hebergeurs} == {"hostinger", "cloudflare", "runpod"}


def test_invalid_or_missing_file_fails(tmp_path):
    with pytest.raises(ValueError):
        load_legal(tmp_path)
    (tmp_path / "legal.yaml").write_text("version: x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_legal(tmp_path)


def test_legal_route(sf, data_dir):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app
    body = TestClient(app).get("/legal").json()
    assert body["editeur"]["siren"] == load_legal(CONFIG).editeur.siren
    assert body["version"] and {h["id"] for h in body["hebergeurs"]} == {"hostinger", "cloudflare", "runpod"}
    assert body["editeur"]["telephone"] == "07 86 88 19 09"
