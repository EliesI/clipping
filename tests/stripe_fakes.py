"""Faux Stripe pour les tests (aucun réseau) : prix du compte de test, clients, sessions, abonnements, portail ;
événements signés comme le fait Stripe (en-tête Stripe-Signature, HMAC-SHA256)."""
import hashlib
import hmac
import json
import time
import uuid

import pytest

from clipfactory import billing
from clipfactory.settings import get_settings

WEBHOOK_SECRET = "whsec_test"


def _price(key: str, clips: int, minutes: int, cents: int, product: str) -> dict:
    meta = {"clips": str(clips), "minutes": str(minutes)}
    if key.startswith("plan_"):
        meta["plan"] = key[5:]
    return {"id": f"price_{key}", "object": "price", "lookup_key": key, "product": product, "unit_amount": cents,
            "metadata": meta, "recurring": {"interval": "month"} if key.startswith("plan_") else None}


# formules en heures de rediff et en clips (spec 2026-10-12) : quantités dans les métadonnées `clips` / `minutes`
PRICES = [_price("plan_decouverte", 30, 240, 1000, "prod_decouverte"),
          _price("plan_clippeur", 70, 600, 2900, "prod_clippeur"),
          _price("plan_pro", 145, 1200, 5900, "prod_pro"),
          _price("pack_clips_20", 20, 0, 999, "prod_packs"),
          _price("pack_hours_5", 0, 300, 599, "prod_packs")]
PRICE = {p["lookup_key"]: p for p in PRICES}


class FakeStripe:
    def __init__(self):
        self.prices = [dict(p) for p in PRICES]
        self.calls: list[tuple] = []
        self.subscriptions: dict[str, dict] = {}
        self.sessions: dict[str, dict] = {}
        self.configurations: list[dict] = []
        self.customers = 0
        self.fail_cancel = False
        # affiliation
        self.promotion_codes: dict[str, dict] = {}
        self.invoices: dict[str, dict] = {}
        self.payment_invoices: dict[str, str] = {}      # payment_intent → facture
        self.accounts: dict[str, dict] = {}
        self.transfers: list[dict] = []
        self.fail_transfer = False

    def list_prices(self, lookup_keys):
        self.calls.append(("list_prices",))
        return [p for p in self.prices if p["lookup_key"] in lookup_keys]

    def create_customer(self, email, user_id):
        self.customers += 1
        self.calls.append(("create_customer", email, user_id))
        return f"cus_{self.customers}"

    def create_checkout(self, params):
        sid = f"cs_{len(self.sessions) + 1}"
        self.sessions[sid] = {"id": sid, "invoice": None, **params}
        self.calls.append(("create_checkout", params))
        return {"id": sid, "url": f"https://checkout.stripe.test/{sid}"}

    def retrieve_checkout(self, session_id):
        return self.sessions.get(session_id)         # inconnue : None (resource_missing chez Stripe)

    def cancel_subscription(self, subscription_id):
        self.calls.append(("cancel_subscription", subscription_id))
        if self.fail_cancel:
            raise billing.BillingUnavailable("Stripe : panne simulée")

    def create_portal(self, customer, return_url, configuration):
        self.calls.append(("create_portal", customer, return_url, configuration))
        return f"https://billing.stripe.test/{customer}"

    def retrieve_subscription(self, subscription_id):
        return self.subscriptions[subscription_id]

    def portal_configurations(self):
        return self.configurations

    def create_portal_configuration(self, params):
        conf = {"id": f"bpc_{len(self.configurations) + 1}", **params}
        self.configurations.append(conf)
        self.calls.append(("create_portal_configuration", params))
        return conf

    def update_portal_configuration(self, configuration_id, params):
        conf = next(c for c in self.configurations if c["id"] == configuration_id)
        conf.update(params)
        self.calls.append(("update_portal_configuration", configuration_id, params))
        return conf


    # --- affiliation ---

    def create_promotion_code(self, code, percent, months, metadata):
        pid = f"promo_{code}"
        self.promotion_codes[pid] = {"id": pid, "code": code, "percent": percent, "months": months, "active": True,
                                     "metadata": metadata}
        self.calls.append(("create_promotion_code", code, percent, months))
        return f"coupon_{code}", pid

    def set_promotion_code_active(self, promotion_code_id, active):
        self.promotion_codes[promotion_code_id]["active"] = active

    def retrieve_invoice(self, invoice_id):
        return self.invoices[invoice_id]

    def invoice_of_payment_intent(self, payment_intent):
        return self.payment_invoices.get(payment_intent)

    def create_account(self, email, metadata):
        aid = f"acct_{len(self.accounts) + 1}"
        self.accounts[aid] = {"id": aid, "email": email, "capabilities": {"transfers": "inactive"},
                              "payouts_enabled": False}
        self.calls.append(("create_account", email))
        return aid

    def account_link(self, account, refresh_url, return_url):
        self.calls.append(("account_link", account, refresh_url, return_url))
        return f"https://connect.stripe.test/{account}"

    def login_link(self, account):
        return f"https://connect.stripe.test/express/{account}"

    def retrieve_account(self, account):
        return self.accounts[account]

    def activate(self, account):
        self.accounts[account].update(capabilities={"transfers": "active"}, payouts_enabled=True)

    def create_transfer(self, amount_cents, destination, key, metadata):
        if self.fail_transfer:
            raise billing.BillingUnavailable("Stripe : solde insuffisant (simulé)")
        tid = f"tr_{len(self.transfers) + 1}"
        self.transfers.append({"id": tid, "amount": amount_cents, "destination": destination, "key": key})
        return tid


@pytest.fixture
def fake_stripe(monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(billing, "api", fake)
    monkeypatch.setenv("CF_STRIPE_SECRET_KEY", "sk_test_faux")
    monkeypatch.setenv("CF_STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    get_settings.cache_clear()
    billing.clear_cache()
    yield fake
    get_settings.cache_clear()
    billing.clear_cache()


def subscription(sub_id="sub_1", customer="cus_1", plan="clippeur", status="active", period_end=1_790_000_000,
                 next_plan=None, cancel=False) -> dict:
    """Abonnement tel que renvoyé par Stripe (période portée par l'élément, comme dans les versions récentes)."""
    sub = {"id": sub_id, "object": "subscription", "customer": customer, "status": status,
           "cancel_at_period_end": cancel, "schedule": None,
           "items": {"data": [{"price": PRICE[f"plan_{plan}"], "current_period_start": period_end - 2_592_000,
                                "current_period_end": period_end}]}}
    if next_plan:   # formule inférieure programmée par le portail : phase suivante d'un échéancier
        sub["schedule"] = {"id": "sub_sched_1", "phases": [
            {"start_date": period_end - 2_592_000, "items": [{"price": PRICE[f"plan_{plan}"]["id"]}]},
            {"start_date": period_end, "items": [{"price": PRICE[f"plan_{next_plan}"]["id"]}]}]}
    return sub


def invoice(invoice_id, reason, sub_id="sub_1", customer="cus_1", amount_paid=0, paid_at=None) -> dict:
    inv = {"id": invoice_id, "object": "invoice", "customer": customer, "billing_reason": reason,
           "amount_paid": amount_paid, "status": "paid",
           "parent": {"type": "subscription_details", "subscription_details": {"subscription": sub_id}}}
    if paid_at is not None:
        inv["status_transitions"] = {"paid_at": paid_at}
    return inv


def checkout_session(session_id, user_id, lookup_key, mode="payment", paid=True, invoice_id=None) -> dict:
    return {"id": session_id, "object": "checkout.session", "mode": mode,
            "payment_status": "paid" if paid else "unpaid", "invoice": invoice_id,
            "metadata": {"user_id": str(user_id), "lookup_key": lookup_key}}


def event(type_, obj, event_id=None, created=None) -> dict:
    """Sans `created`, l'événement n'a pas de date (un passage à une formule supérieure accorde alors toute la
    différence)."""
    ev = {"id": event_id or f"evt_{uuid.uuid4().hex[:16]}", "object": "event", "type": type_,
          "data": {"object": obj}}
    if created is not None:
        ev["created"] = created
    return ev


def signed(payload: dict, secret=WEBHOOK_SECRET, timestamp=None) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    ts = int(time.time()) if timestamp is None else timestamp
    digest = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return body, f"t={ts},v1={digest}"
