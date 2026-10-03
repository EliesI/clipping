"""Facturation : soldes et historique après un ajustement de l'administration, solde dans la barre latérale,
formules (ou paiement indisponible), achat de crédits réservé aux abonnés ; version anglaise."""
import re

from playwright.sync_api import expect, sync_playwright

from helpers import disposable_account, give_credits, log_in, wait_hydrated


def test_billing_tab_shows_balances_history_and_sidebar():
    with disposable_account() as (email, _), sync_playwright() as p:
        give_credits(email, 50)
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        log_in(page, email, suite="/fr/app/settings?onglet=billing")
        wait_hydrated(page, "[role=tabpanel]")
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_role("heading", name="Facturation")).to_be_visible()
        expect(panel.get_by_test_id("balance-pack")).to_have_text("50")
        expect(panel.get_by_test_id("balance-total")).to_have_text("50")
        expect(panel.get_by_role("cell", name=re.compile("Ajustement"))).to_be_visible()
        expect(page.get_by_role("link", name="Solde : 50 crédits, voir la facturation")).to_be_visible()
        expect(panel.get_by_role("button", name="Acheter des crédits")).to_have_count(0)   # pas abonné
        panel.get_by_role("button", name="Choisir une formule").click()
        expect(panel.get_by_text(re.compile("Clippeur|Le paiement est indisponible"))).to_be_visible()


def test_billing_in_english_on_mobile():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 360, "height": 800})
        log_in(page, email, suite="/en/app/settings?onglet=billing", locale="en")
        wait_hydrated(page, "[role=tabpanel]")
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_text("Monthly credits")).to_be_visible()
        expect(panel.get_by_text("No activity yet.")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
