"""Parcours Stripe Checkout jusqu'au webhook (mode test, carte 4242, service stripe-cli) : abonnement Clippeur →
page « Merci » confirmée → 600 crédits du mois ; puis pack de 100 crédits. Lancé seulement avec E2E_STRIPE=1
(clés de test dans .env, `docker compose --profile tools up -d stripe-cli`)."""
import os
import re

import pytest
from playwright.sync_api import expect, sync_playwright

from helpers import disposable_account, log_in, wait_hydrated

pytestmark = [pytest.mark.stripe,
              pytest.mark.skipif(os.environ.get("E2E_STRIPE") != "1", reason="E2E_STRIPE=1 requis (Stripe en mode test)")]


def _pay_with_test_card(page):
    page.wait_for_url(re.compile(r"checkout\.stripe\.com"), timeout=30000)
    page.locator("#cardNumber").fill("4242 4242 4242 4242")
    page.locator("#cardExpiry").fill("12 / 34")
    page.locator("#cardCvc").fill("123")
    page.locator("#billingName").fill("Test E2E")
    page.locator('[data-testid="hosted-payment-submit-button"]').click()
    page.wait_for_url(re.compile(r"/fr/app/billing/success\?session_id="), timeout=60000)
    expect(page.get_by_role("status")).to_contain_text("Paiement confirmé", timeout=60000)


def test_subscribe_then_buy_a_pack():
    with disposable_account() as (email, _), sync_playwright() as p:
        page = p.chromium.launch().new_page(viewport={"width": 1280, "height": 900})
        log_in(page, email, suite="/fr/app/settings?onglet=billing")
        wait_hydrated(page, "[role=tabpanel]")
        page.get_by_role("button", name="Choisir une formule").click()
        page.get_by_role("heading", name="Clippeur").locator("xpath=ancestor::li").get_by_role(
            "button", name="S'abonner").click()
        _pay_with_test_card(page)
        page.get_by_role("link", name="Voir ma facturation").click()
        panel = page.get_by_role("tabpanel")
        expect(panel.get_by_test_id("balance-monthly")).to_have_text("600")
        panel.get_by_role("button", name="Acheter des crédits").click()
        panel.get_by_text("100 crédits", exact=True).locator("xpath=ancestor::li").get_by_role("button", name="Acheter").click()
        _pay_with_test_card(page)
        page.get_by_role("link", name="Voir ma facturation").click()
        expect(page.get_by_role("tabpanel").get_by_test_id("balance-pack")).to_have_text("100")
