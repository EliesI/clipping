"""Édition directe sur l'aperçu, dans un vrai navigateur (clip réel déjà analysé) : sélection, barre flottante,
glisser du titre et des sous-titres, texte ajouté et modifié sur place, limite webcam / jeu. Captures dans
artifacts/stage-*.png. À la fin, le montage du clip est effacé (aucun rendu relancé).
Lancement : E2E_CLIP_ID=54 E2E_PYTEST_ARGS='test_stage.py' docker compose --profile tools run --rm e2e"""
import json

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import CLIP, account_owning_clip, api, log_in

SHOTS = "artifacts"


def _clear_montage() -> None:
    data = api("GET", f"/clips/{CLIP}/editor")
    if data["montage"] is not None:
        api("PUT", f"/clips/{CLIP}/montage", {"montage": None, "version": data["version"]})


class Stage:
    """Le calque de l'aperçu : clics et glissers en pixels de sortie (1080 × 1920)."""

    def __init__(self, page):
        self.page, self.el = page, page.locator(".stage")

    def at(self, x, y):
        b = self.el.bounding_box()
        return b["x"] + x * b["width"] / 1080, b["y"] + y * b["height"] / 1920

    def click(self, x, y):
        self.page.mouse.click(*self.at(x, y))

    def dblclick(self, x, y):
        self.page.mouse.dblclick(*self.at(x, y))

    def drag(self, x0, y0, x1, y1, steps=12):
        m = self.page.mouse
        m.move(*self.at(x0, y0))
        m.down()
        for i in range(1, steps + 1):
            m.move(*self.at(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps))
        m.up()

    def shot(self, name):
        self.page.locator(".ed-stage").screenshot(path=f"{SHOTS}/stage-{name}.png")


def _center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


@pytest.mark.video
def test_stage_editing():
    _clear_montage()
    try:
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            previews = []

            def on_response(r):
                if r.url.endswith("/montage/preview") and r.status == 200:
                    previews.append(json.loads(r.text()))
            page.on("response", on_response)
            log_in(page, email, f"/fr/app/clips/{CLIP}/edit")
            expect(page.locator(".stage")).to_be_visible(timeout=20000)
            page.wait_for_function("() => document.querySelector('canvas.preview-frame')", timeout=20000)
            page.wait_for_timeout(2500)
            assert previews, "aperçu ASS jamais reçu"
            stage = Stage(page)
            stage.shot("01-initial")
            if "title" not in previews[-1]["boxes"]:   # modèle sans titre : la puce le remet
                page.get_by_role("button", name="Titre", exact=True).click()
                page.wait_for_timeout(1500)
                stage.shot("01b-titre-remis")
            boxes = previews[-1]["boxes"]
            assert "title" in boxes, boxes

            # titre : sélection, barre flottante, glisser à droite et plus bas
            title = boxes["title"]["box"]
            tx, ty = _center(title)
            stage.click(tx, ty)
            expect(page.locator(".stage-toolbar")).to_be_visible()
            expect(page.get_by_role("button", name="Masquer le titre")).to_be_visible()
            stage.shot("02-titre-selectionne")
            n = len(previews)
            stage.drag(tx, ty, tx + 150, ty + 120)
            page.wait_for_timeout(1500)
            assert len(previews) > n, "le serveur n'a pas recalculé l'ASS après le glisser"
            moved = previews[-1]["boxes"]["title"]["box"]
            want_x = min(tx + 150, 1080 - (title[2] - title[0]) / 2)   # gardé dans l'image
            assert abs(_center(moved)[0] - want_x) <= 3 and abs(moved[1] - (title[1] + 120)) <= 3, (title, moved)
            assert previews[-1]["band"] == 0   # glissé verticalement : le titre quitte la bande floue
            stage.shot("03-titre-deplace")

            # annuler : le titre revient
            page.get_by_role("button", name="Annuler", exact=True).click()
            page.wait_for_timeout(1500)
            assert previews[-1]["boxes"]["title"]["box"] == title
            stage.click(tx, ty)

            # texte ajouté à la tête de lecture, modifié sur place, déplacé
            page.get_by_role("button", name="Texte", exact=True).click()
            page.wait_for_timeout(1500)
            band = previews[-1]["boxes"]["bands"][0]["box"]
            bx, by = _center(band)
            stage.shot("04a-texte-avant-edition")
            print("bande", previews[-1]["boxes"].get("bands"), "titre", previews[-1]["boxes"].get("title"))
            stage.dblclick(bx, by)
            page.wait_for_timeout(300)
            stage.shot("04b-apres-double-clic")
            print("textareas", page.locator("textarea").count(), page.evaluate("() => document.activeElement && document.activeElement.className"))
            box = page.get_by_role("textbox", name="Modifier le texte (double-clic)")
            expect(box).to_be_visible()
            box.fill("ÇA COMMENCE ICI")
            box.press("Enter")
            page.wait_for_timeout(1500)
            band = previews[-1]["boxes"]["bands"][0]["box"]
            bx, by = _center(band)
            stage.drag(bx, by, bx - 200, by - 300)
            page.wait_for_timeout(1500)
            nb = previews[-1]["boxes"]["bands"][0]["box"]
            want_x = max(bx - 200, (band[2] - band[0]) / 2)
            assert abs(_center(nb)[0] - want_x) <= 3 and abs(nb[1] - (band[1] - 300)) <= 3, (band, nb)
            stage.click(*_center(nb))
            stage.shot("04-texte-ajoute")

            # sous-titres : plus haut, aimantés au centre
            subs = previews[-1]["boxes"].get("subs") or []
            if subs:
                sy = subs[0]["y"]
                stage.drag(540, sy, 548, sy - 200)
                page.wait_for_timeout(1500)
                after = previews[-1]["boxes"]["subs"][0]
                assert after["y"] == sy - 200, (sy, after)
                stage.shot("05-sous-titres")

            # webcam + jeu : la limite glissée agrandit la webcam
            data = api("GET", f"/clips/{CLIP}/editor")
            if (data["templates"].get(data["clip"]["template"]) or {}).get("layout") == "camsplit":
                cam_h = 608
                stage.drag(540, cam_h, 540, cam_h + 150)
                page.wait_for_timeout(1500)
                stage.shot("06-webcam-agrandie")

            assert not errors, errors
            browser.close()
    finally:
        _clear_montage()
