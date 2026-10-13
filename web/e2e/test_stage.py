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
            # bande floue retirée par la barre contextuelle : le titre reste, posé sur l'image
            if previews[-1]["band"]:
                page.get_by_role("button", name="Retirer la bande floue (titre posé sur l'image)").click()
                page.wait_for_timeout(1500)
                assert previews[-1]["band"] == 0 and "title" in previews[-1]["boxes"]
                stage.shot("03b-sans-bande-floue")
                page.get_by_role("button", name="Remettre la bande floue").click()
                page.wait_for_timeout(1500)
                assert previews[-1]["band"] > 0

            # texte ajouté à la tête de lecture, modifié sur place, déplacé
            page.get_by_role("button", name="Texte", exact=True).click()
            page.wait_for_timeout(1500)
            band = previews[-1]["boxes"]["bands"][0]["box"]
            bx, by = _center(band)
            stage.dblclick(bx, by)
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
            page.wait_for_timeout(2500)   # dernier enregistrement automatique avant de fermer

            assert not errors, errors
            browser.close()
    finally:
        _clear_montage()


@pytest.mark.video
def test_stage_camsplit():
    """Webcam en haut, jeu en bas : la limite glissée agrandit la webcam, l'image du jeu se décale, le titre glissé
    garde la hauteur choisie (sinon il est posé en haut de la zone jeu)."""
    _clear_montage()
    data = api("GET", f"/clips/{CLIP}/editor")
    c = data["clip"]
    montage = {"trim": {"start": c["start"], "end": c["end"]}, "style": {"template": "gaming", "overrides": {"layout": "camsplit"}},
               "cam_box": [40, 40, 480, 270]}
    api("PUT", f"/clips/{CLIP}/montage", {"montage": montage, "version": data["version"]})
    try:
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            previews = []
            page.on("response", lambda r: previews.append(json.loads(r.text()))
                    if r.url.endswith("/montage/preview") and r.status == 200 else None)
            log_in(page, email, f"/fr/app/clips/{CLIP}/edit")
            expect(page.locator(".stage")).to_be_visible(timeout=20000)
            page.wait_for_timeout(2500)
            stage = Stage(page)
            stage.shot("10-webcam-jeu")
            title = previews[-1]["boxes"]["title"]["box"]
            assert title[1] == 608 + 52 - 16, title          # en haut de la zone jeu
            # limite webcam / jeu : 608 → 758
            stage.drag(900, 608, 900, 758)
            page.wait_for_timeout(3000)   # enregistrement automatique : 2 s après la dernière retouche
            saved = api("GET", f"/clips/{CLIP}/editor")["montage"]
            assert saved["style"]["overrides"]["camsplit"]["cam_h"] == 758, saved["style"]
            assert previews[-1]["boxes"]["title"]["box"][1] == 758 + 52 - 16   # le titre suit la zone jeu
            stage.shot("11-webcam-agrandie")
            # image du jeu : glissée vers la gauche
            stage.drag(540, 1500, 340, 1500)
            page.wait_for_timeout(3000)
            saved = api("GET", f"/clips/{CLIP}/editor")["montage"]
            assert saved["framing"] and saved["framing"][0]["x"] > 0.5, saved["framing"]
            stage.shot("12-jeu-decale")
            # titre glissé plus bas : sa hauteur est gardée
            tb = previews[-1]["boxes"]["title"]["box"]
            stage.drag((tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2, (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2 + 300)
            page.wait_for_timeout(1500)
            assert abs(previews[-1]["boxes"]["title"]["box"][1] - (tb[1] + 300)) <= 3
            stage.shot("13-titre-place")
            assert not errors, errors
            browser.close()
    finally:
        _clear_montage()


@pytest.mark.video
def test_stage_zones_and_overlay():
    """Zones (spec 2026-10-12) : la zone plein cadre réduite par son coin fige la mise en page (fond flou visible) ;
    « + Zone » incruste une partie de la source pour 10 s, avec son bloc dans la piste Incrustations."""
    _clear_montage()
    try:
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            log_in(page, email, f"/fr/app/clips/{CLIP}/edit")
            expect(page.locator(".stage")).to_be_visible(timeout=20000)
            page.wait_for_function("() => document.querySelector('canvas.preview-frame')", timeout=20000)
            page.wait_for_timeout(2500)
            stage = Stage(page)
            stage.shot("20-zones-initial")
            # zone plein cadre : sélection puis coin bas-droit tiré vers le centre
            stage.click(540, 600)                             # au-dessus des sous-titres
            expect(page.get_by_role("toolbar", name="Outils de la zone")).to_be_visible()
            stage.drag(1068, 1906, 760, 1500)                 # poignée du coin bas-droit
            page.wait_for_timeout(3000)                       # enregistrement automatique
            saved = api("GET", f"/clips/{CLIP}/editor")["montage"]
            zones = [s["zones"] for s in saved["framing"] if s.get("zones")]
            assert zones and zones[0][0]["dst"][2] < 1080, saved["framing"]
            stage.shot("21-zone-reduite")
            # fond noir puis mise en page d'origine
            page.get_by_role("button", name="Fond noir").click()
            page.wait_for_timeout(500)
            stage.shot("22-fond-noir")
            # nouvelle incrustation : rectangle libre dans la source
            page.get_by_role("button", name="Zone", exact=True).click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible()
            # sans barre de défilement : à 100 % l'image tient entière ; zoomée, on la glisse
            view = dialog.locator(".ed-cam-viewport")
            fits = "e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight"
            page.wait_for_function(f"() => ({fits})(document.querySelector('.ed-cam-viewport'))", timeout=5000)
            assert view.evaluate("e => getComputedStyle(e).scrollbarWidth") == "none"
            dialog.get_by_role("button", name="Zoomer", exact=True).click()
            page.wait_for_timeout(300)
            before = view.evaluate("e => e.scrollLeft")
            box = view.bounding_box()
            page.mouse.move(box["x"] + 8, box["y"] + 8)
            page.mouse.down()
            page.mouse.move(box["x"] + 108, box["y"] + 8, steps=5)
            page.mouse.up()
            assert view.evaluate("e => e.scrollLeft") != before, before
            dialog.get_by_role("button", name="Valider").click()
            page.wait_for_timeout(3000)
            saved = api("GET", f"/clips/{CLIP}/editor")["montage"]
            assert len(saved["overlays"]) == 1, saved
            ov = saved["overlays"][0]
            assert 9.5 <= ov["end"] - ov["start"] <= 10.5 and ov["dst"][2] == 540
            expect(page.get_by_role("toolbar", name="Outils de l'incrustation")).to_be_visible()
            stage.shot("23-incrustation")
            assert not errors, errors
            browser.close()
    finally:
        _clear_montage()


@pytest.mark.video
def test_stage_logo_with_fade(tmp_path):
    """« + Logo » : un PNG transparent importé est posé en haut à droite sur tout le clip ; « Fondu » règle 0,5 s."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + (b"\x00\xff\x00\xff" * 32 + b"\x00\x00\x00\x00" * 32) for _ in range(64))
    png = tmp_path / "logo.png"     # 64×64 px, moitié gauche verte opaque, moitié droite transparente
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    _clear_montage()
    try:
        with account_owning_clip() as email, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            log_in(page, email, f"/fr/app/clips/{CLIP}/edit")
            page.wait_for_function("() => document.querySelector('canvas.preview-frame')", timeout=20000)
            page.wait_for_timeout(2500)
            page.get_by_role("button", name="Logo", exact=True).click()
            page.get_by_label("Importer une image…").set_input_files(str(png))
            expect(page.get_by_role("toolbar", name="Outils de l'incrustation")).to_be_visible(timeout=20000)
            page.get_by_role("button", name="Fondu d'entrée et de sortie (0,5 s)").click()
            page.wait_for_timeout(3000)
            saved = api("GET", f"/clips/{CLIP}/editor")["montage"]
            [ov] = saved["overlays"]
            assert ov["asset"] and ov["asset"].endswith(".png") and ov["fade"] == 0.5, ov
            assert ov["dst"][0] + ov["dst"][2] == 1040 and ov["dst"][1] == 40 and ov["dst"][2] == 240, ov
            assert ov["start"] <= saved["trim"]["start"] + 0.01 and ov["end"] >= saved["trim"]["end"] - 0.01
            Stage(page).shot("30-logo")
            assert not errors, errors
            browser.close()
    finally:
        _clear_montage()
