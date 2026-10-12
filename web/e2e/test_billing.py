"""Page Abonnement : soldes et historique après un ajustement de l'administration, solde dans la barre latérale,
formules et packs « le plus populaire » (ou paiement indisponible), packs réservés aux abonnés, ancienne adresse
redirigée ; version anglaise."""
import re

from playwright.sync_api import expect, sync_playwright

from helpers import disposable_account, give_credits, log_in, wait_hydrated


def test_subscription_page_shows_balances_history_packs_and_sidebar():
    with disposable_account() as (email, _), sync_playwright() as p:
        give_credits(email, 50)
        page = p.chromium.launch().new_page(viewport={"width": 1440, "height": 900})
        log_in(page, email, suite="/fr/app/abonnement")
        wait_hydrated(page, "#plans")
        main = page.get_by_role("main")
        expect(main.get_by_role("heading", name="Abonnement", exact=True)).to_be_visible()
        expect(main.get_by_test_id("balance-clips")).to_have_text("50")
        expect(main.get_by_test_id("balance-minutes")).to_have_text("4 h")
        expect(main.get_by_role("cell", name=re.compile("Ajustement"))).to_have_count(2)         # clips et minutes
        # sans abonnement : soldes disponibles (packs) et lien « Choisir une formule » vers la page
        expect(page.get_by_role("link", name="Solde 4 h de rediff · 50 clips")).to_be_visible()
        expect(main.get_by_role("button", name="Acheter", exact=True)).to_have_count(0)    # packs réservés aux abonnés
        expect(main.get_by_role("button", name="Réservé aux abonnés")).to_have_count(2)
        expect(main.get_by_text("Le plus populaire")).to_have_count(2)                     # Clippeur et pack de clips
        expect(main.get_by_text(re.compile(r"€ le clip")).first).to_be_visible()
        expect(main.get_by_text(re.compile("Clippeur|Le paiement est indisponible")).first).to_be_visible()


def test_old_billing_address_redirects_to_subscription():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1280, "height": 900})
        log_in(page, email, suite="/fr/app")
        page.goto("http://web:3000/fr/app/settings?onglet=billing")
        page.wait_for_url(re.compile(r"/fr/app/abonnement$"))


def test_subscription_in_english_on_mobile():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 360, "height": 800})
        log_in(page, email, suite="/en/app/subscription", locale="en")
        wait_hydrated(page, "#plans")
        main = page.get_by_role("main")
        expect(main.get_by_text("VOD hours")).to_be_visible()
        expect(main.get_by_text("No activity yet.")).to_be_visible()
        expect(main.get_by_text("Most popular")).to_have_count(2)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
