"""Les liens des e-mails (clipfactory/site_links.py) suivent les adresses localisées du site (routing.ts)."""
import re
from pathlib import Path

import pytest

from clipfactory.site_links import PATHS

ROUTING = Path(__file__).resolve().parents[1] / "web" / "src" / "i18n" / "routing.ts"
pytestmark = pytest.mark.skipif(not ROUTING.exists(), reason="web/ absent de l'image")


def test_paths_match_web_routing():
    text = ROUTING.read_text(encoding="utf-8")
    routes = {m[0]: {"fr": m[1], "en": m[2]}
              for m in re.findall(r'"(/[^"]+)":\s*\{\s*fr:\s*"([^"]+)",\s*en:\s*"([^"]+)"\s*\}', text)}
    assert len(routes) >= 8                       # la regex lit bien routing.ts (sinon le test n'affirmerait rien)
    for kind in ("verify", "reset", "terms", "privacy"):
        assert PATHS[kind] in routes.values(), kind
