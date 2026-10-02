"""Parcours des comptes : inscription → backoffice vide ; lien profond → connexion → éditeur → grille → détail →
éditeur ; déconnexion."""
import urllib.error
import uuid

from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, PASSWORD, account_owning_clip, api, fill_login


def test_signup_gives_empty_backoffice():
    email = f"e2e-{uuid.uuid4().hex[:8]}@exemple.test"
    try:
        with sync_playwright() as p:
            page = p.chromium.launch().new_page()
            page.goto(f"{BASE}/", wait_until="load")
            page.get_by_role("link", name="Créer un compte").first.click()
            page.get_by_label("E-mail").fill(email)
            page.get_by_label("Mot de passe").fill(PASSWORD)
            page.get_by_role("button", name="Créer mon compte").click()
            page.wait_for_url(f"{BASE}/app", timeout=20000)    # cookie posé à travers le relais /backend
            expect(page.get_by_text("Aucun clip pour l'instant")).to_be_visible()
            expect(page.get_by_text(email)).to_be_visible()
    finally:
        try:
            api("DELETE", f"/admin/users/{email}")
        except urllib.error.HTTPError as e:
            if e.code != 404:    # compte jamais créé : on ne masque pas l'erreur d'origine
                raise


def test_owner_flow_and_logout():
    with account_owning_clip() as email, sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{BASE}/clips/{CLIP}/edit", wait_until="load")
        page.wait_for_url(f"{BASE}/connexion?suite=%2Fclips%2F{CLIP}%2Fedit")
        fill_login(page, email)                                  # formulaire de la page : retour à l'éditeur
        page.wait_for_url(f"{BASE}/clips/{CLIP}/edit", timeout=20000)
        expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)
        page.goto(f"{BASE}/app", wait_until="load")
        page.locator(f"a[href='/app/clips/{CLIP}']").click()
        expect(page.get_by_role("link", name="Modifier dans l'éditeur")).to_be_visible(timeout=20000)
        page.get_by_role("link", name="Modifier dans l'éditeur").click()
        expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)
        page.goto(f"{BASE}/app", wait_until="load")
        page.get_by_role("button", name="Se déconnecter").click()
        page.wait_for_url(f"{BASE}/", timeout=20000)
        page.goto(f"{BASE}/clips/{CLIP}/edit", wait_until="load")
        expect(page).to_have_url(f"{BASE}/connexion?suite=%2Fclips%2F{CLIP}%2Fedit")
        page.goto(f"{BASE}/app/clips/{CLIP}", wait_until="load")   # lien profond du backoffice conservé
        expect(page).to_have_url(f"{BASE}/connexion?suite=%2Fapp%2Fclips%2F{CLIP}")
