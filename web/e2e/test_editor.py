"""Test de bout en bout de l'éditeur, sur la pile de développement (clip réel déjà analysé).
Lancement : E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e
À la fin, même en cas d'échec, le montage du clip est effacé et son rendu automatique relancé (modèle du profil)."""
import re
import time

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, account_owning_clip, api, log_in


def _remettre_a_l_automatique() -> None:
    """Efface le montage du clip (PUT montage null avec la version courante), puis relance le rendu automatique
    avec le modèle du profil et attend qu'il soit terminé : le MP4 du clip redevient celui de l'automatique."""
    data = api("GET", f"/clips/{CLIP}/editor")
    api("PUT", f"/clips/{CLIP}/montage", {"montage": None, "version": data["version"]})
    task = api("POST", f"/clips/{CLIP}/rerender", {"template": data["clip"]["template"]})["id"]
    deadline = time.time() + 600
    while any(t["id"] == task for state in ("pending", "running")
              for t in api("GET", f"/tasks?state={state}&limit=500")):
        assert time.time() < deadline, "rendu automatique du nettoyage toujours en cours après 10 min"
        time.sleep(2)
    assert not any(t["id"] == task for t in api("GET", "/tasks?state=failed&limit=500")), \
        "rendu automatique du nettoyage en échec"


@pytest.mark.video
def test_edit_save_reload_render():
    try:
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            log_in(page, email, f"/fr/app/clips/{CLIP}/edit")
            expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)
            # clic dans la timeline : la flèche droite avance d'une image (tête de lecture), sans défilement
            zoom = page.locator(".tl-toolbar input[type=range]")
            zoom.fill("400")
            region = page.locator(".tl-scroll")
            assert region.evaluate("el => el.scrollWidth > el.clientWidth")
            page.locator(".ruler").click(position={"x": 200, "y": 5})
            head = "() => parseFloat(document.querySelector('.playhead').style.left)"
            expect(region).to_be_focused()
            page.wait_for_timeout(300)
            scroll, x0 = region.evaluate("el => el.scrollLeft"), page.evaluate(head)
            page.keyboard.press("ArrowRight")
            page.wait_for_function(f"x => ({head})() > x", arg=x0, timeout=5000)
            assert region.evaluate("el => el.scrollLeft") == scroll
            # même zone atteinte au clavier (Tab depuis le zoom) : la flèche droite la fait défiler
            zoom.focus()
            page.keyboard.press("Tab")
            expect(region).to_be_focused()
            before = region.evaluate("el => el.scrollLeft")
            page.keyboard.press("ArrowRight")
            page.wait_for_function("b => document.querySelector('.tl-scroll').scrollLeft > b", arg=before, timeout=5000)
            # corriger le premier mot visible du clip
            page.locator("[data-track=words] .item:not(.hidden)").first.click()
            page.get_by_label("Texte", exact=True).fill("Bonjour")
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
