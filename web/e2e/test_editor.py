"""Test de bout en bout de l'éditeur, sur la pile de développement (clip réel déjà analysé).
Lancement : E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e
Le clip est remis à l'automatique à la fin, même en cas d'échec."""
import json
import os
import re
import urllib.request

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("E2E_BASE_URL", "http://web:3000")
API = os.environ.get("E2E_API_URL", "http://api:8000")
CLIP = int(os.environ["E2E_CLIP_ID"])


def _remettre_a_l_automatique() -> None:
    """Efface le montage du clip (PUT montage null avec la version courante)."""
    with urllib.request.urlopen(f"{API}/clips/{CLIP}/editor") as r:
        version = json.load(r)["version"]
    req = urllib.request.Request(
        f"{API}/clips/{CLIP}/montage", method="PUT",
        data=json.dumps({"montage": None, "version": version}).encode(),
        headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req).close()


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
