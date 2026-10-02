"""Test de bout en bout de l'éditeur, sur la pile de développement (clip réel déjà analysé).
Lancement : E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e
À la fin, même en cas d'échec, le montage du clip est effacé et son rendu automatique relancé (modèle du profil)."""
import json
import os
import re
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("E2E_BASE_URL", "http://web:3000")
API = os.environ.get("E2E_API_URL", "http://api:8000")
CLIP = int(os.environ["E2E_CLIP_ID"])


def _api(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def _remettre_a_l_automatique() -> None:
    """Efface le montage du clip (PUT montage null avec la version courante), puis relance le rendu automatique
    avec le modèle du profil et attend qu'il soit terminé : le MP4 du clip redevient celui de l'automatique."""
    data = _api("GET", f"/clips/{CLIP}/editor")
    _api("PUT", f"/clips/{CLIP}/montage", {"montage": None, "version": data["version"]})
    task = _api("POST", f"/clips/{CLIP}/rerender", {"template": data["clip"]["template"]})["id"]
    deadline = time.time() + 600
    while any(t["id"] == task for state in ("pending", "running")
              for t in _api("GET", f"/tasks?state={state}&limit=500")):
        assert time.time() < deadline, "rendu automatique du nettoyage toujours en cours après 10 min"
        time.sleep(2)
    assert not any(t["id"] == task for t in _api("GET", "/tasks?state=failed&limit=500")), \
        "rendu automatique du nettoyage en échec"


def test_edit_save_reload_render():
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/clips/{CLIP}/edit", wait_until="load")
            expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)
            # corriger le premier mot visible du clip
            page.locator("[data-track=words] .item:not(.hidden)").first.click()
            page.get_by_label("Texte").fill("Bonjour")
            expect(page.get_by_text("Enregistré", exact=True)).to_be_visible(timeout=10000)
            page.reload(wait_until="load")
            expect(page.locator("[data-track=words] .item", has_text="Bonjour")).to_have_count(1, timeout=20000)
            # rendre et télécharger (Chromium de Playwright ne lit pas le H.264 : on ne vérifie que le lien)
            page.get_by_role("button", name="Rendre").click()
            expect(page.get_by_text("Terminé")).to_be_visible(timeout=600000)
            href = page.get_by_role("link", name="Télécharger").get_attribute("href")
            assert re.search(r"/clips/\d+/render", href)
            assert page.request.get(f"{BASE}{href}").status == 200
            assert errors == []
            browser.close()
    finally:
        _remettre_a_l_automatique()
