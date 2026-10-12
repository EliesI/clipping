"""Ajout de vidéo depuis le site : fichier envoyé en parties, plage, coût, solde après, débit visible dans la barre
latérale et l'historique ; solde insuffisant : ajout impossible, liens vers l'abonnement. La vidéo créée est
supprimée aussitôt (le pipeline ne la traite pas jusqu'au bout)."""
import re
import urllib.parse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from helpers import api, delete_video, disposable_account, give_credits, log_in, wait_hydrated

FIXTURE = str(Path(__file__).parent / "fixtures" / "court.mp4")


def _send_file(page):
    page.get_by_role("button", name="Ajouter une vidéo").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("tab", name="Fichier").click()
    dialog.get_by_label("Fichier vidéo").set_input_files(FIXTURE)
    expect(dialog.get_by_label("Fin")).to_have_value("00:00:12", timeout=60000)
    return dialog


def test_add_video_by_file_with_range():
    with disposable_account() as (email, _), sync_playwright() as p:
        give_credits(email, 5)
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        log_in(page, email)
        wait_hydrated(page)
        video_id = None
        try:
            dialog = _send_file(page)
            dialog.get_by_label("Début").fill("00:00:01")
            dialog.get_by_role("button", name="Continuer").click()
            expect(dialog.get_by_test_id("cost")).to_have_text("1 clip")
            expect(dialog.get_by_test_id("balance-after")).to_have_text("4 clips")
            dialog.get_by_role("button", name="Ajouter la vidéo").click()
            expect(page.get_by_text(re.compile("Vidéo ajoutée"))).to_be_visible()
            expect(page.get_by_role("link", name="Solde 4 h de rediff · 4 clips")).to_be_visible()
            entries = api("GET", f"/admin/credits/{urllib.parse.quote(email)}")["entries"]
            assert (entries[0]["kind"], entries[0]["delta"], entries[0]["unit"]) == ("reserve", -1, "clips")
            video_id = entries[0]["video_id"]
        finally:
            if video_id:
                delete_video(video_id)


def test_not_enough_credits_blocks_and_links_to_billing():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 390, "height": 844})
        log_in(page, email, suite="/fr/app/clips?ajouter=1")
        wait_hydrated(page)
        dialog = page.get_by_role("dialog")                   # ouverte d'emblée par ?ajouter=1
        dialog.get_by_role("tab", name="Fichier").click()
        dialog.get_by_label("Fichier vidéo").set_input_files(FIXTURE)
        expect(dialog.get_by_label("Fin")).to_have_value("00:00:12", timeout=60000)
        dialog.get_by_role("button", name="Continuer").click()
        expect(dialog.get_by_text("Solde insuffisant : il te manque 1 clip.")).to_be_visible()
        expect(dialog.get_by_role("button", name="Ajouter la vidéo")).to_be_disabled()
        dialog.get_by_role("link", name="Voir les formules").click()
        page.wait_for_url(re.compile(r"/fr/app/abonnement"))
