"""Langues, thème et paramètres : détection de la langue, anciennes adresses, changement de langue depuis
Paramètres > Profil (thème conservé), thème sombre gardé, pseudo et nom affiché, mot de passe, retour depuis Aide.
Comptes jetables supprimés en fin de test."""
import re
import uuid

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, PASSWORD, api, disposable_account, log_in, session_cookie, wait_hydrated


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _logged_page(browser, email: str, theme: str = "light", width: int = 1440):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=theme)
    ctx.add_cookies([session_cookie(email), {"name": "theme", "value": theme, "url": BASE}])
    return ctx.new_page()


def _location(accept_language: str, path: str) -> str:
    with sync_playwright() as p:
        req = p.request.new_context(base_url=BASE, extra_http_headers={"Accept-Language": accept_language})
        r = req.get(path, max_redirects=0)
        assert r.status in (307, 308), f"{path} ({accept_language}) : {r.status}"
        loc = r.headers["location"]
        req.dispose()
        return loc.removeprefix(BASE)


@pytest.mark.parametrize("accept, expected", [("en-US,en;q=0.9", "/en"), ("fr-FR,fr;q=0.9", "/fr"),
                                              ("de,en;q=0.9", "/en"), ("de", "/fr")])
def test_root_follows_accept_language(accept, expected):
    assert _location(accept, "/") == expected


@pytest.mark.parametrize("accept, path, expected", [
    ("fr-FR", "/connexion", "/fr/connexion"),
    ("en-US", "/connexion", "/en/login"),
    ("fr-FR", f"/clips/{CLIP}/edit", f"/fr/app/clips/{CLIP}/edit"),
    ("en-US", f"/clips/{CLIP}/edit", f"/en/app/clips/{CLIP}/edit"),
    ("fr-FR", "/connexion?suite=%2Ffr%2Fapp", "/fr/connexion?suite=%2Ffr%2Fapp"),
])
def test_legacy_addresses_redirect(accept, path, expected):
    assert _location(accept, path) == expected


def test_language_change_from_settings_keeps_theme(browser):
    with disposable_account() as (email, _):
        page = _logged_page(browser, email, theme="dark")
        page.goto(f"{BASE}/fr/app/settings?onglet=profile", wait_until="load")
        wait_hydrated(page, "[role=tabpanel] form, [role=tabpanel] [role=radiogroup], main form")
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))
        page.get_by_role("combobox", name="Langue préférée").click()
        page.get_by_role("option", name="English").click()
        page.wait_for_url(f"{BASE}/en/app/settings?onglet=profile", timeout=20000)
        expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))     # le thème ne repasse pas en clair
        expect(page.locator("html")).to_have_attribute("lang", "en")
        page.reload(wait_until="load")
        expect(page).to_have_url(f"{BASE}/en/app/settings?onglet=profile")
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))
        cookies = {c["name"]: c["value"] for c in page.context.cookies()}
        assert cookies.get("NEXT_LOCALE") == "en" and cookies.get("theme") == "dark"
        page.goto(f"{BASE}/", wait_until="load")                                # la langue choisie s'applique
        expect(page).to_have_url(f"{BASE}/en")


def test_dark_theme_from_settings_persists(browser):
    with disposable_account() as (email, _):
        page = _logged_page(browser, email, theme="light")
        page.goto(f"{BASE}/fr/app/settings?onglet=appearance", wait_until="load")
        wait_hydrated(page, "[role=tabpanel] form, [role=tabpanel] [role=radiogroup], main form")
        expect(page.locator("html")).not_to_have_class(re.compile(r"\bdark\b"))
        page.get_by_role("radio", name="Sombre").click()
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))
        page.reload(wait_until="load")
        expect(page.locator("html")).to_have_class(re.compile(r"\bdark\b"))
        expect(page.get_by_role("radio", name="Sombre")).to_be_checked()


def test_profile_username_and_display_name(browser):
    with disposable_account() as (email, username):
        page = _logged_page(browser, email)
        page.goto(f"{BASE}/fr/app/settings?onglet=profile", wait_until="load")
        wait_hydrated(page, "[role=tabpanel] form, [role=tabpanel] [role=radiogroup], main form")
        renamed = f"{username}x"
        page.get_by_label("Pseudo").fill(renamed)
        expect(page.get_by_text(f"@{renamed} est disponible")).to_be_visible(timeout=10000)
        page.get_by_label("Nom affiché").fill("Testeur Bout")
        page.get_by_role("button", name="Enregistrer").click()
        expect(page.get_by_text("Profil enregistré")).to_be_visible(timeout=10000)
        footer = page.locator("[data-sidebar=footer]")
        expect(footer.get_by_text("Testeur Bout")).to_be_visible()
        expect(footer.get_by_text(f"@{renamed}")).to_be_visible()
        page.goto(f"{BASE}/fr/app", wait_until="load")
        expect(page.get_by_role("heading", name="Bonjour Testeur Bout")).to_be_visible()


def test_password_change_then_login_with_new_one(browser):
    new_password = "nouveau-mdp-e2e"
    with disposable_account() as (email, _):
        page = _logged_page(browser, email)
        page.goto(f"{BASE}/fr/app/settings?onglet=security", wait_until="load")
        wait_hydrated(page, "[role=tabpanel] form, [role=tabpanel] [role=radiogroup], main form")
        page.get_by_label("Mot de passe actuel", exact=True).fill(PASSWORD)
        page.get_by_label("Nouveau mot de passe", exact=True).fill(new_password)
        page.get_by_label("Confirmer le nouveau mot de passe", exact=True).fill(new_password)
        page.get_by_role("button", name="Changer le mot de passe").click()
        expect(page.get_by_text("Mot de passe modifié. Tes autres sessions ont été fermées.")).to_be_visible(
            timeout=10000)
        fresh = browser.new_context().new_page()
        log_in(fresh, email, "/fr/app", password=new_password)
        expect(fresh.locator("[data-sidebar=footer]")).to_be_visible()


def test_feedback_from_help_reaches_admin(browser):
    message = f"Retour de bout en bout {uuid.uuid4().hex[:8]} : tout fonctionne."
    with disposable_account() as (email, _):
        page = _logged_page(browser, email)
        page.goto(f"{BASE}/fr/app/help", wait_until="load")
        wait_hydrated(page, "[role=tabpanel] form, [role=tabpanel] [role=radiogroup], main form")
        page.get_by_role("radio", name="Suggérer une idée").click()
        page.get_by_label("Ton message").fill(message)
        page.get_by_role("button", name="Envoyer").click()
        expect(page.get_by_text("Merci, ton retour a bien été envoyé.")).to_be_visible(timeout=10000)
        found = [f for f in api("GET", "/admin/feedback?limit=50") if f["message"] == message]
        assert len(found) == 1 and found[0]["email"] == email and found[0]["kind"] == "idea"
