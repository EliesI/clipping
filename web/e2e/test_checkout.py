"""Parcours Stripe Checkout jusqu'au webhook (mode test, carte 4242, service stripe-cli) : abonnement Clippeur →
page « Merci » confirmée → 70 clips et 10 h de rediff du mois ; puis pack de 20 clips. Lancé seulement avec E2E_STRIPE=1
(clés de test dans .env, `docker compose --profile tools up -d stripe-cli`)."""
import os
import re

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import BASE, disposable_account, log_in, wait_hydrated

pytestmark = [pytest.mark.stripe,
              pytest.mark.skipif(os.environ.get("E2E_STRIPE") != "1", reason="E2E_STRIPE=1 requis (Stripe en mode test)")]


def _pay_with_test_card(page):
    page.wait_for_url(re.compile(r"checkout\.stripe\.com"), timeout=30000)
    accordion = page.locator('[data-testid="card-accordion-item"]')   # plusieurs moyens de paiement : carte
    accordion.or_(page.locator("#cardNumber")).first.wait_for(timeout=30000)
    if accordion.count():
        accordion.click()
    page.locator("#cardNumber").fill("4242 4242 4242 4242")
    page.locator("#cardExpiry").fill("12 / 34")
    page.locator("#cardCvc").fill("123")
    page.locator("#billingName").fill("Test E2E")
    page.locator("#termsOfServiceConsentCheckbox").check()                     # case des CGV (exécution immédiate)
    # retour de Stripe vers l'adresse publique du site (CF_SITE_URL), injoignable d'ici : redirigé vers le site du conteneur
    page.route(re.compile(r"^https?://localhost(:\d+)?/"), lambda route: route.fulfill(
        status=302, headers={"location": re.sub(r"^https?://[^/]+", BASE, route.request.url)}))
    page.locator('[data-testid="hosted-payment-submit-button"]').click()
    page.wait_for_url(re.compile(r"/fr/app/billing/success\?session_id="), timeout=60000)
    expect(page.get_by_role("status")).to_contain_text("Paiement confirmé", timeout=60000)


def test_subscribe_then_buy_a_pack():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1280, "height": 900})
        log_in(page, email, suite="/fr/app/abonnement")
        wait_hydrated(page, "#plans")
        page.get_by_role("heading", name="Clippeur").locator("xpath=ancestor::li").get_by_role(
            "button", name="S'abonner").click()
        _pay_with_test_card(page)
        page.get_by_role("link", name="Voir mon abonnement").click()
        expect(page.get_by_test_id("balance-clips")).to_have_text("70")
        expect(page.get_by_test_id("balance-minutes")).to_have_text("10 h")
        expect(page.get_by_role("progressbar", name="Clips restants ce mois-ci")).to_have_attribute("aria-valuemax", "70")
        page.get_by_role("heading", name="+20 clips").locator("xpath=ancestor::li").get_by_role(
            "button", name="Acheter").click()
        _pay_with_test_card(page)
        page.get_by_role("link", name="Voir mon abonnement").click()
        expect(page.get_by_test_id("balance-clips")).to_have_text("90")
