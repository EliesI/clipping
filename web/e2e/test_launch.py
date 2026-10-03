"""Parcours de la mise en ligne : inscription avec CGU → bandeau → lien de confirmation → bandeau disparu ; mot de
passe oublié (EN) → nouveau mot de passe → ancienne session fermée ; pages légales et liens de pied de page (FR/EN) ;
suppression du compte depuis les paramètres ; noindex hors prod."""
import re
import urllib.error
import urllib.request

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import (BASE, PASSWORD, create_account, delete_account, disposable_account, fill_login, link_from_mail,
                     log_in, new_identity, session_cookie)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def test_signup_confirm_email_removes_banner(browser):
    email, username = new_identity()
    try:
        page = browser.new_page()
        page.goto(f"{BASE}/fr/inscription", wait_until="load")
        expect(page.get_by_role("button", name="Créer mon compte")).to_be_enabled()
        page.get_by_label("E-mail").fill(email)
        page.get_by_label("Pseudo").fill(username)
        page.get_by_label("Mot de passe", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Créer mon compte").click()
        expect(page.get_by_text("Accepte les CGU/CGV pour créer ton compte").first).to_be_visible()
        page.get_by_role("checkbox").check()
        page.get_by_role("button", name="Créer mon compte").click()
        page.wait_for_url(f"{BASE}/fr/app", timeout=20000)
        banner = page.get_by_text("Confirme ton adresse e-mail pour payer")
        expect(banner).to_be_visible()
        page.goto(f"{BASE}{link_from_mail(email, 'verify_email')}", wait_until="load")
        expect(page.locator("[data-state='done']")).to_be_visible(timeout=10000)
        page.get_by_role("link", name="Aller au tableau de bord").click()
        page.wait_for_url(f"{BASE}/fr/app")
        expect(banner).to_have_count(0)
        page.close()
    finally:
        delete_account(email)


def test_forgot_password_then_new_password_closes_sessions(browser):
    with disposable_account(locale="en") as (email, _):
        old = browser.new_context()
        old.add_cookies([session_cookie(email)])
        page = browser.new_page()
        page.goto(f"{BASE}/en/login", wait_until="load")
        page.get_by_role("link", name="Forgot your password?").click()
        page.wait_for_url(re.compile(r"/en/forgot-password"))
        expect(page.get_by_role("button", name="Send the link")).to_be_enabled()
        page.get_by_label("Email").fill(email)
        page.get_by_role("button", name="Send the link").click()
        expect(page.get_by_role("status")).to_contain_text("If an account exists")
        page.goto(f"{BASE}{link_from_mail(email, 'reset_password')}", wait_until="load")
        expect(page.get_by_role("button", name="Save the password")).to_be_enabled()
        page.get_by_label("New password").fill("nouveau-mdp-e2e")
        page.get_by_label("Confirm the password").fill("nouveau-mdp-e2e")
        page.get_by_role("button", name="Save the password").click()
        expect(page.get_by_role("status")).to_contain_text("Password changed")
        stale = old.new_page()
        stale.goto(f"{BASE}/en/app", wait_until="load")
        expect(stale).to_have_url(re.compile(r"/en/login"))          # ancienne session fermée
        page.get_by_role("link", name="Sign in").click()
        page.wait_for_url(re.compile(r"/en/login"))
        fill_login(page, email, "en", password="nouveau-mdp-e2e")
        page.wait_for_url(re.compile(r"/en/app"), timeout=20000)
        old.close()
        page.close()


@pytest.mark.parametrize("locale, paths, names, marker", [
    ("fr", ["/fr/mentions-legales", "/fr/cgv", "/fr/confidentialite"], ["Mentions légales", "CGU / CGV", "Confidentialité"],
     "Droit de rétractation"),
    ("en", ["/en/legal-notice", "/en/terms", "/en/privacy"], ["Legal notice", "Terms", "Privacy"],
     "Right of withdrawal"),
])
def test_legal_pages_and_footer_links(browser, locale, paths, names, marker):
    page = browser.new_page()
    for start in (f"/{locale}", f"/{locale}/{'connexion' if locale == 'fr' else 'login'}"):
        page.goto(f"{BASE}{start}", wait_until="load")
        footer_links = page.get_by_role("navigation", name=re.compile("Informations légales|Legal information"))
        for name, path in zip(names, paths):
            expect(footer_links.get_by_role("link", name=name, exact=True)).to_have_attribute("href", path)
    page.goto(f"{BASE}{paths[0]}", wait_until="load")
    expect(page.get_by_text("102 574 902").first).to_be_visible()
    page.goto(f"{BASE}{paths[1]}", wait_until="load")
    expect(page.get_by_role("heading", name=marker)).to_be_visible()
    page.goto(f"{BASE}{paths[2]}", wait_until="load")
    expect(page.get_by_text("cf_session").first).to_be_visible()
    with disposable_account() as (email, _):
        ctx = browser.new_context()
        ctx.add_cookies([session_cookie(email)])
        app = ctx.new_page()
        app.goto(f"{BASE}/{locale}/app", wait_until="load")
        expect(app.get_by_role("navigation", name=re.compile("Informations légales|Legal information"))
               .get_by_role("link", name=names[1], exact=True)).to_be_visible()
        ctx.close()
    page.close()


def test_delete_account_from_settings(browser):
    email, _ = create_account()
    try:
        ctx = browser.new_context()
        ctx.add_cookies([session_cookie(email)])
        page = ctx.new_page()
        page.goto(f"{BASE}/fr/app/settings?onglet=account", wait_until="load")
        page.get_by_label("Mot de passe", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Supprimer définitivement mon compte").click()
        page.wait_for_url(f"{BASE}/fr", timeout=20000)
        ctx.close()
        with pytest.raises(urllib.error.HTTPError) as e:
            session_cookie(email)                                     # connexion impossible : compte supprimé
        assert e.value.code == 401
    finally:
        delete_account(email)


def test_noindex_outside_prod(browser):
    page = browser.new_page()
    page.goto(f"{BASE}/fr", wait_until="load")
    expect(page.locator('meta[name="robots"]')).to_have_attribute("content", re.compile("noindex"))
    with urllib.request.urlopen(f"{BASE}/robots.txt") as r:
        assert "Disallow: /" in r.read().decode()
    page.close()
