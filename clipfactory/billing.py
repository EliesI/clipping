"""Stripe : catalogue des prix (clés de recherche, métadonnée `credits`, cache 10 min), client et sessions
Checkout, portail client, webhooks (signature vérifiée, effet unique) et réglage du portail.

Tout appel à Stripe passe par `api` (StripeApi), que les tests remplacent par un faux : aucun réseau en test.
Les webhooks relisent l'abonnement chez Stripe : l'ordre d'arrivée des événements n'a pas d'importance.
"""
import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

import stripe
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory import credits, pilotage
from clipfactory.db.models import AppUser, CreditEntry, StripeEvent, Subscription
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)

PLANS = ("decouverte", "clippeur", "pro")
PACKS = ("clips_20", "hours_5")
LOOKUP_KEYS = tuple(f"plan_{p}" for p in PLANS) + tuple(f"pack_{p}" for p in PACKS)
CACHE_S = 600
FOOTER = "TVA non applicable, art. 293 B du CGI"

# Case obligatoire du Checkout (texte personnalisé de Stripe, lien Markdown vers les CGV) : exécution immédiate et
# renonciation au droit de rétractation (spec D4 §5 ; art. L221-25 et L221-28 du Code de la consommation)
CHECKOUT_TERMS = {
    "fr": "Je demande l'exécution immédiate du service et je renonce à mon droit de rétractation dès l'utilisation "
          "de mon forfait. J'accepte les [CGU/CGV]({terms}).",
    "en": "I request immediate performance of the service and waive my right of withdrawal as soon as I use my "
          "plan. I accept the [Terms of service]({terms}).",
}
PORTAL_TAG = {"app": "clipy"}
STATUS = {"active": "active", "trialing": "active", "past_due": "past_due", "unpaid": "past_due",
          "canceled": "canceled", "incomplete_expired": "canceled"}   # incomplete : statut inchangé
# Factures qui ouvrent une période (crédits du mois remis à zéro puis accordés). Provisoire : à confirmer à la
# tâche 15 avec une horloge de test Stripe (renouvellement, passage à une formule inférieure programmé) ; si la facture
# d'une transition d'échéancier porte une autre billing_reason, l'ajouter ici avec son test.
RENEWALS = ("subscription_create", "subscription_cycle")


class BillingUnavailable(Exception):
    """Stripe non configuré (clé absente de .env), injoignable ou en erreur."""


class BillingError(Exception):
    """Catalogue Stripe mal réglé : prix ou métadonnées `clips` / `minutes` absents."""


class AlreadySubscribed(Exception):
    pass


class SubscriptionRequired(Exception):
    pass


class NoCustomer(Exception):
    pass


@dataclass(frozen=True)
class Price:
    lookup_key: str
    id: str
    product: str
    clips: int
    minutes: int
    amount_cents: int

    @property
    def quota(self) -> credits.Quota:
        return credits.Quota(self.clips, self.minutes)

    @property
    def key(self) -> str:
        return self.lookup_key.split("_", 1)[1]


def _plain(obj):
    """Objet de la bibliothèque stripe → dict/list JSON simples, quelle que soit la version de la bibliothèque."""
    def conv(o):
        if isinstance(o, Decimal):      # `unit_amount_decimal` : décimal chez la bibliothèque, chaîne chez Stripe
            return str(o)
        to_dict = getattr(o, "to_dict", None)
        if to_dict is None:
            raise TypeError(f"objet non convertible : {type(o).__name__}")
        return to_dict()
    return json.loads(json.dumps(obj, default=conv))


class StripeApi:
    """Seul point de contact avec Stripe ; renvoie des dict simples."""

    def _key(self) -> str:
        key = get_settings().stripe_secret_key
        if not key:
            raise BillingUnavailable("CF_STRIPE_SECRET_KEY absent de .env")
        return key

    def _call(self, fn, *args, **params):
        try:
            return _plain(fn(*args, api_key=self._key(), **params))
        except stripe.StripeError as e:
            raise BillingUnavailable(f"Stripe : {e.user_message or e}") from e

    def list_prices(self, lookup_keys) -> list[dict]:
        return self._call(stripe.Price.list, lookup_keys=list(lookup_keys), active=True, limit=100)["data"]

    def create_customer(self, email: str, user_id: int) -> str:
        params = {"email": email, "metadata": {"user_id": str(user_id)}, "invoice_settings": {"footer": FOOTER}}
        # essais de renouvellement : client rattaché à une horloge de test (mode test seulement : en mode réel, le
        # paramètre ferait échouer toute création de client)
        if get_settings().stripe_test_clock and self._key().startswith("sk_test_"):
            params["test_clock"] = get_settings().stripe_test_clock
        return self._call(stripe.Customer.create, **params)["id"]

    def create_checkout(self, params: dict) -> dict:
        return self._call(stripe.checkout.Session.create, **params)

    def retrieve_checkout(self, session_id: str) -> dict | None:
        """Session Checkout, ou None si Stripe ne la connaît pas."""
        try:
            return self._call(stripe.checkout.Session.retrieve, session_id)
        except BillingUnavailable as e:
            cause = e.__cause__
            if isinstance(cause, stripe.InvalidRequestError) and getattr(cause, "code", None) == "resource_missing":
                return None
            raise

    def cancel_subscription(self, subscription_id: str) -> None:
        self._call(stripe.Subscription.cancel, subscription_id)

    def create_portal(self, customer: str, return_url: str, configuration: str | None) -> str:
        params = {"customer": customer, "return_url": return_url}
        if configuration:
            params["configuration"] = configuration
        return self._call(stripe.billing_portal.Session.create, **params)["url"]

    def retrieve_subscription(self, subscription_id: str) -> dict:
        return self._call(stripe.Subscription.retrieve, subscription_id, expand=["schedule"])

    def portal_configurations(self) -> list[dict]:
        return self._call(stripe.billing_portal.Configuration.list, active=True, limit=100)["data"]

    def create_portal_configuration(self, params: dict) -> dict:
        return self._call(stripe.billing_portal.Configuration.create, **params)

    def update_portal_configuration(self, configuration_id: str, params: dict) -> dict:
        return self._call(stripe.billing_portal.Configuration.modify, configuration_id, **params)

    # --- affiliation (clipfactory/affiliates.py) ---

    def create_promotion_code(self, code: str, percent: int, months: int, metadata: dict) -> tuple[str, str]:
        """Coupon de `percent` % pendant `months` mois et son code promo (premier achat seulement)."""
        duration = {"duration": "once"} if months <= 1 else {"duration": "repeating", "duration_in_months": months}
        coupon = self._call(stripe.Coupon.create, percent_off=percent, name=f"Affilié {code}", metadata=metadata,
                            **duration)
        promo = self._call(stripe.PromotionCode.create, code=code, metadata=metadata,
                           promotion={"type": "coupon", "coupon": coupon["id"]},
                           restrictions={"first_time_transaction": True})
        return coupon["id"], promo["id"]

    def set_promotion_code_active(self, promotion_code_id: str, active: bool) -> None:
        self._call(stripe.PromotionCode.modify, promotion_code_id, active=active)

    def retrieve_invoice(self, invoice_id: str) -> dict:
        return self._call(stripe.Invoice.retrieve, invoice_id)

    def invoice_of_payment_intent(self, payment_intent: str) -> str | None:
        found = self._call(stripe.InvoicePayment.list, limit=1,
                           payment={"type": "payment_intent", "payment_intent": payment_intent})["data"]
        return (found[0].get("invoice") or None) if found else None

    def create_account(self, email: str, metadata: dict) -> str:
        """Compte connecté Express qui reçoit seulement des virements (modèle « Marketplace » du compte Stripe)."""
        return self._call(stripe.Account.create, country="FR", email=email, metadata=metadata,
                          controller={"stripe_dashboard": {"type": "express"}, "losses": {"payments": "application"},
                                      "fees": {"payer": "application"}, "requirement_collection": "stripe"},
                          capabilities={"transfers": {"requested": True}})["id"]

    def login_link(self, account: str) -> str:
        """Lien vers le tableau de bord Express de l'affilié (virements reçus, IBAN)."""
        return self._call(stripe.Account.create_login_link, account)["url"]

    def account_link(self, account: str, refresh_url: str, return_url: str) -> str:
        return self._call(stripe.AccountLink.create, account=account, refresh_url=refresh_url,
                          return_url=return_url, type="account_onboarding")["url"]

    def retrieve_account(self, account: str) -> dict:
        return self._call(stripe.Account.retrieve, account)

    def create_transfer(self, amount_cents: int, destination: str, key: str, metadata: dict) -> str:
        return self._call(stripe.Transfer.create, amount=amount_cents, currency="eur", destination=destination,
                          metadata=metadata, idempotency_key=key)["id"]


api = StripeApi()

_lock = threading.Lock()
_catalog: tuple[float, dict[str, Price]] | None = None
_portal: tuple[float, str | None] | None = None


def clear_cache() -> None:
    global _catalog, _portal
    with _lock:
        _catalog = _portal = None


def catalog(now: float | None = None) -> dict[str, Price]:
    """Prix par clé de recherche ; quantités lues dans les métadonnées `clips` et `minutes` (seule source de vérité,
    0 si absente, mais au moins une des deux)."""
    global _catalog
    now = time.monotonic() if now is None else now
    with _lock:
        if _catalog is not None and now - _catalog[0] < CACHE_S:
            return _catalog[1]
    prices: dict[str, Price] = {}
    for p in api.list_prices(LOOKUP_KEYS):
        key = p.get("lookup_key")
        if key not in LOOKUP_KEYS:
            continue
        meta = p.get("metadata") or {}
        try:
            clips, minutes = int(meta.get("clips") or 0), int(meta.get("minutes") or 0)
        except (TypeError, ValueError):
            raise BillingError(f"prix {key} : métadonnées « clips » / « minutes » invalides") from None
        if clips <= 0 and minutes <= 0:
            raise BillingError(f"prix {key} : métadonnées « clips » / « minutes » absentes")
        product = p["product"]["id"] if isinstance(p["product"], dict) else p["product"]
        prices[key] = Price(key, p["id"], product, clips, minutes, int(p.get("unit_amount") or 0))
    missing = [k for k in LOOKUP_KEYS if k not in prices]
    if missing:
        raise BillingError(f"prix absents dans Stripe : {', '.join(missing)}")
    with _lock:
        _catalog = (now, prices)
    return prices


def plan_quota(plan: str) -> credits.Quota:
    """Quota mensuel de la formule : celui de son prix actuel (un abonné à un ancien prix reçoit le quota actuel)."""
    return catalog()[f"plan_{plan}"].quota


def plan_of(price: dict | str | None) -> str | None:
    """Formule d'un prix (objet prix, ou identifiant de prix) : par sa clé de recherche, sinon par sa métadonnée
    `plan` (ancien prix d'un abonné en cours, dont la clé est passée au nouveau tarif)."""
    if isinstance(price, dict):
        lookup = price.get("lookup_key") or ""
        if lookup.startswith("plan_") and lookup[5:] in PLANS:
            return lookup[5:]
        if (price.get("metadata") or {}).get("plan") in PLANS:
            return price["metadata"]["plan"]
        price = price.get("id")
    if not price:
        return None
    return next((p.key for p in catalog().values() if p.id == price and p.lookup_key.startswith("plan_")), None)


# --- compte connecté : Checkout, portail -------------------------------------------------------------------

def subscription_of(s: Session, user_id: int) -> Subscription | None:
    return s.scalar(select(Subscription).where(Subscription.user_id == user_id))


def _locale(user: AppUser) -> str:
    return user.locale if user.locale in ("fr", "en") else "fr"


def _site() -> str:
    return get_settings().site_url.rstrip("/")


def checkout_terms(locale: str) -> str:
    loc = locale if locale in CHECKOUT_TERMS else "fr"
    return CHECKOUT_TERMS[loc].format(terms=f"{_site()}/{loc}/{'cgv' if loc == 'fr' else 'terms'}")


def billing_url(user: AppUser) -> str:
    loc = _locale(user)
    return f"{_site()}/{loc}/app/{'abonnement' if loc == 'fr' else 'subscription'}"


def ensure_customer(s: Session, user: AppUser) -> Subscription:
    credits.lock_balance(s, user.id)   # verrou par compte : deux clics simultanés ne créent qu'un client
    row = subscription_of(s, user.id)
    if row is None:
        row = Subscription(user_id=user.id, stripe_customer_id=api.create_customer(user.email, user.id))
        s.add(row)
        s.commit()   # le client existe chez Stripe : on le garde même si la création de la session échoue
        row = subscription_of(s, user.id)
    return row


def checkout_url(s: Session, user: AppUser, *, plan: str | None = None, pack: str | None = None) -> str:
    row = subscription_of(s, user.id)
    if plan is not None and row is not None and row.status in ("active", "past_due"):
        raise AlreadySubscribed()
    if pack is not None and (row is None or row.status != "active"):
        raise SubscriptionRequired()
    price = catalog()[f"plan_{plan}" if plan is not None else f"pack_{pack}"]
    row = ensure_customer(s, user)
    loc = _locale(user)
    params = {
        "mode": "subscription" if plan is not None else "payment",
        "customer": row.stripe_customer_id,
        "line_items": [{"price": price.id, "quantity": 1}],
        "client_reference_id": str(user.id),
        "locale": loc,
        "success_url": f"{_site()}/{loc}/app/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": billing_url(user),
        "metadata": {"user_id": str(user.id), "lookup_key": price.lookup_key},
        "consent_collection": {"terms_of_service": "required"},
        "custom_text": {"terms_of_service_acceptance": {"message": checkout_terms(loc)}},
    }
    from clipfactory import affiliates
    promo = affiliates.checkout_discount(s, user.id) if plan is not None else None
    if promo:   # client venu par le lien d'un affilié : sa réduction d'office (Stripe interdit alors la saisie)
        params["discounts"] = [{"promotion_code": promo}]
    else:
        params["allow_promotion_codes"] = True
    if plan is not None:
        params["subscription_data"] = {"metadata": {"user_id": str(user.id)}}
    else:
        params["invoice_creation"] = {"enabled": True, "invoice_data": {"footer": FOOTER}}
    return api.create_checkout(params)["url"]


def _find_portal_config() -> str | None:
    return next((c["id"] for c in api.portal_configurations()
                 if (c.get("metadata") or {}).get("app") == PORTAL_TAG["app"]), None)


def portal_configuration_id() -> str | None:
    """Réglage du portail créé par `clip billing portal-setup` (None : réglage par défaut du compte Stripe)."""
    global _portal
    now = time.monotonic()
    with _lock:
        if _portal is not None and now - _portal[0] < CACHE_S:
            return _portal[1]
    found = _find_portal_config()
    with _lock:
        _portal = (now, found)
    return found


def portal_url(s: Session, user: AppUser) -> str:
    row = subscription_of(s, user.id)
    if row is None:
        raise NoCustomer()
    return api.create_portal(row.stripe_customer_id, billing_url(user), portal_configuration_id())


def cancel_for_deletion(s: Session, user_id: int) -> None:
    """Suppression d'un compte : son abonnement en cours est résilié tout de suite chez Stripe (sinon le client
    continuerait d'être prélevé). Lève BillingUnavailable si Stripe ne répond pas : la suppression est refusée."""
    row = subscription_of(s, user_id)
    if row is not None and row.stripe_subscription_id and row.status in ("active", "past_due"):
        api.cancel_subscription(row.stripe_subscription_id)


def checkout_done(s: Session, user: AppUser, session_id: str) -> bool | None:
    """Le webhook de cette session Checkout a-t-il crédité le compte ? None : session d'un autre compte."""
    cs = api.retrieve_checkout(session_id)
    if cs is None or (cs.get("metadata") or {}).get("user_id") != str(user.id):
        return None
    ref = cs.get("id") if cs.get("mode") == "payment" else cs.get("invoice")
    return bool(ref) and s.scalar(select(CreditEntry.id).where(CreditEntry.stripe_ref.in_(credits.refs(ref)))
                                  .limit(1)) is not None


# --- webhooks -------------------------------------------------------------------------------------------------

def construct(payload: bytes, signature: str) -> dict:
    """Vérifie la signature (secret CF_STRIPE_WEBHOOK_SECRET, tolérance de 5 min) et renvoie l'événement en dict."""
    secret = get_settings().stripe_webhook_secret
    if not secret:
        raise BillingUnavailable("CF_STRIPE_WEBHOOK_SECRET absent de .env")
    stripe.Webhook.construct_event(payload, signature, secret)
    return json.loads(payload)


@dataclass
class SubInfo:
    id: str
    plan: str | None
    status: str | None
    period_end: datetime | None
    pending_plan: str | None
    cancel_at_period_end: bool
    period_start_ts: int | None = None
    period_end_ts: int | None = None


def _ts(value) -> datetime | None:
    return datetime.fromtimestamp(value, timezone.utc) if value else None


def sub_info(sub: dict) -> SubInfo:
    item = ((sub.get("items") or {}).get("data") or [{}])[0]
    plan = plan_of(item.get("price"))
    end = item.get("current_period_end") or sub.get("current_period_end")
    start = item.get("current_period_start") or sub.get("current_period_start")
    pending = None
    schedule = sub.get("schedule")
    if isinstance(schedule, dict) and end:
        for phase in schedule.get("phases") or []:
            if (phase.get("start_date") or 0) >= end and phase.get("items"):
                nxt = plan_of(phase["items"][0].get("price"))
                pending = nxt if nxt != plan else None
                break
    return SubInfo(id=sub["id"], plan=plan, status=STATUS.get(sub.get("status")), period_end=_ts(end),
                   pending_plan=pending, cancel_at_period_end=bool(sub.get("cancel_at_period_end") or sub.get("cancel_at")),
                   period_start_ts=start or None, period_end_ts=end or None)


def _row_for(s: Session, customer_id: str | None) -> Subscription | None:
    if not customer_id:
        return None
    row = s.scalar(select(Subscription).where(Subscription.stripe_customer_id == customer_id).with_for_update())
    if row is None:
        log.warning("événement Stripe pour un client inconnu : %s", customer_id)
    return row


def _invoice_subscription(inv: dict) -> str | None:
    details = (inv.get("parent") or {}).get("subscription_details") or {}
    return details.get("subscription") or inv.get("subscription")


def _apply(s: Session, row: Subscription, info: SubInfo, *, upgrade_ref: str | None, at: int | None = None) -> None:
    """Met la ligne à jour ; un passage à une formule supérieure du même abonnement actif accorde la différence au
    prorata du temps restant à la date `at` de l'événement (le premier événement qui voit le changement l'accorde,
    les suivants ne voient plus de changement)."""
    old_plan, was_active = row.plan, row.status == "active"
    old_pending, old_cancel = row.pending_plan, row.cancel_at_period_end
    same = row.stripe_subscription_id == info.id
    row.stripe_subscription_id = info.id
    row.plan = info.plan or row.plan
    if info.status:
        row.status = info.status
    row.current_period_end = info.period_end
    row.pending_plan = info.pending_plan
    row.cancel_at_period_end = info.cancel_at_period_end
    if upgrade_ref and same and was_active and old_plan and info.plan and info.plan != old_plan:
        remaining = period = None
        if at and info.period_start_ts and info.period_end_ts:
            remaining, period = info.period_end_ts - at, info.period_end_ts - info.period_start_ts
        credits.upgrade(s, row.user_id, plan_quota(old_plan), plan_quota(info.plan), upgrade_ref,
                        remaining_s=remaining, period_s=period)
    _notify_changes(s, row, same and was_active, old_plan, old_pending, old_cancel)


def _rank(plan: str | None) -> int:
    return PLANS.index(plan) if plan in PLANS else -1


def _notify_changes(s: Session, row: Subscription, active: bool, old_plan: str | None, old_pending: str | None,
                    old_cancel: bool) -> None:
    """Pilotage : chaque changement n'est vu qu'une fois (la ligne porte déjà le nouvel état au second événement)."""
    if active and old_plan and row.plan != old_plan:
        arrow = "⬆️ Formule supérieure" if _rank(row.plan) > _rank(old_plan) else "⬇️ Formule inférieure"
        pilotage.subscription(s, row.user_id, arrow, f"{pilotage._plan(old_plan)} → {pilotage._plan(row.plan)}")
    if row.pending_plan and row.pending_plan != old_pending:
        pilotage.subscription(s, row.user_id, "⏳ Changement de formule prévu",
                              f"{pilotage._plan(row.plan)} → {pilotage._plan(row.pending_plan)} en fin de période")
    end = row.current_period_end.strftime("%d/%m/%Y") if row.current_period_end else "?"
    if row.cancel_at_period_end and not old_cancel:
        pilotage.subscription(s, row.user_id, "⚠️ Résiliation demandée",
                              f"formule {pilotage._plan(row.plan)}, s'arrête le {end}")
    elif old_cancel and not row.cancel_at_period_end and row.status == "active":
        pilotage.subscription(s, row.user_id, "↩️ Résiliation annulée", f"formule {pilotage._plan(row.plan)}")


def _on_checkout_completed(s: Session, event: dict) -> None:
    cs = event["data"]["object"]
    meta = cs.get("metadata") or {}
    if cs.get("mode") != "payment" or cs.get("payment_status") != "paid" \
            or not str(meta.get("lookup_key", "")).startswith("pack_"):
        return
    if meta["lookup_key"] not in catalog():       # ancien pack (avant les formules en clips) : réglé à la main
        log.error("session %s : pack inconnu %s", cs["id"], meta["lookup_key"])
        return
    price = catalog()[meta["lookup_key"]]
    if credits.grant_pack(s, int(meta["user_id"]), price.quota, cs["id"]):
        pilotage.subscription(s, int(meta["user_id"]), f"📦 Pack {price.key.replace('_', ' ')} acheté",
                              pilotage._euros(cs.get("amount_total", price.amount_cents)))


def _on_invoice_paid(s: Session, event: dict) -> None:
    inv = event["data"]["object"]
    sub_id = _invoice_subscription(inv)
    row = _row_for(s, inv.get("customer")) if sub_id else None
    if row is None:
        return
    info = sub_info(api.retrieve_subscription(sub_id))
    if row.stripe_subscription_id not in (None, info.id) and row.status == "active":
        # deux Checkout d'abonnement ouverts avant le premier webhook : rare, à régler à la main (portail Stripe)
        log.warning("client %s : deuxième abonnement actif %s (déjà %s)", row.stripe_customer_id, info.id,
                    row.stripe_subscription_id)
    renewal = inv.get("billing_reason") in RENEWALS
    if renewal and info.plan is None:
        # prix sans clé de recherche connue (tarif changé ?) : 500, Stripe renverra l'événement une fois réglé
        log.error("facture %s payée : formule introuvable pour l'abonnement %s", inv.get("id"), info.id)
        raise BillingError(f"facture {inv.get('id')} : formule introuvable pour l'abonnement {info.id}")
    _apply(s, row, info, upgrade_ref=None if renewal else f"upgrade:{event['id']}", at=event.get("created"))
    if row.status != "canceled":   # facture payée : actif, sauf abonnement déjà terminé chez Stripe
        row.status = "active"
    if renewal and credits.renew(s, row.user_id, plan_quota(info.plan), inv["id"]):
        first = inv.get("billing_reason") == "subscription_create"
        pilotage.subscription(s, row.user_id, "💳 Nouvel abonnement" if first else "🔁 Abonnement renouvelé",
                              f"formule {pilotage._plan(info.plan)}, {pilotage._euros(inv.get('amount_paid'))} payés")


def _on_subscription_updated(s: Session, event: dict) -> None:
    sub = event["data"]["object"]
    row = _row_for(s, sub.get("customer"))
    if row is None or (row.stripe_subscription_id not in (None, sub["id"]) and row.status == "active"):
        return   # événement d'un ancien abonnement
    _apply(s, row, sub_info(api.retrieve_subscription(sub["id"])), upgrade_ref=f"upgrade:{event['id']}",
           at=event.get("created"))


def _on_subscription_deleted(s: Session, event: dict) -> None:
    sub = event["data"]["object"]
    row = _row_for(s, sub.get("customer"))
    if row is None or row.stripe_subscription_id not in (None, sub["id"]):
        return
    ended = row.status != "canceled"
    row.status, row.pending_plan, row.cancel_at_period_end = "canceled", None, False
    if ended:
        pilotage.subscription(s, row.user_id, "❌ Abonnement terminé", f"formule {pilotage._plan(row.plan)}")
    credits.expire(s, row.user_id, f"deleted:{sub['id']}")   # plus de renouvellement : le reliquat du mois expire


def _on_payment_failed(s: Session, event: dict) -> None:
    inv = event["data"]["object"]
    sub_id = _invoice_subscription(inv)
    row = _row_for(s, inv.get("customer")) if sub_id else None
    if row is None or row.stripe_subscription_id not in (None, sub_id):
        return
    refused = row.status != "past_due"
    row.stripe_subscription_id, row.status = sub_id, "past_due"
    if refused:
        pilotage.subscription(s, row.user_id, "🚫 Paiement refusé",
                              f"formule {pilotage._plan(row.plan)}, {pilotage._euros(inv.get('amount_due'))} dus")


def _on_refund(s: Session, event: dict) -> None:
    charge = event["data"]["object"]
    row = _row_for(s, charge.get("customer"))
    if row is not None:
        pilotage.subscription(s, row.user_id, "💸 Remboursement", f"{pilotage._euros(charge.get('amount_refunded'))}")


def _affiliation(fn):
    """Le même événement nourrit aussi l'affiliation (attribution par code, commissions, remboursements)."""
    def both(s: Session, event: dict) -> None:
        from clipfactory import affiliates
        if fn is not None:
            fn(s, event)
        getattr(affiliates, AFFILIATION[event["type"]])(s, event["data"]["object"])
    return both


AFFILIATION = {"checkout.session.completed": "on_checkout_completed",
               "checkout.session.async_payment_succeeded": "on_checkout_completed",
               "invoice.paid": "on_invoice_paid", "charge.refunded": "on_charge_refunded"}

HANDLERS = {
    "checkout.session.completed": _affiliation(_on_checkout_completed),
    # moyen de paiement différé (prélèvement SEPA…) : la session finit « unpaid », le pack est crédité à l'encaissement
    "checkout.session.async_payment_succeeded": _affiliation(_on_checkout_completed),
    "invoice.paid": _affiliation(_on_invoice_paid),
    "charge.refunded": _affiliation(_on_refund),
    "customer.subscription.updated": _on_subscription_updated,
    "customer.subscription.deleted": _on_subscription_deleted,
    "invoice.payment_failed": _on_payment_failed,
}


def handle_event(s: Session, event: dict) -> bool:
    """Traite l'événement une seule fois (False s'il l'était déjà), dans la transaction de l'appelant."""
    new = s.execute(insert(StripeEvent).values(id=event["id"], type=event["type"])
                    .on_conflict_do_nothing(index_elements=["id"]).returning(StripeEvent.id)).scalar_one_or_none()
    if new is None:
        return False
    handler = HANDLERS.get(event["type"])
    if handler is not None:
        handler(s, event)
    return True


# --- réglage du portail client (clip billing portal-setup) ---------------------------------------------------

def portal_params() -> dict:
    cat = catalog()
    products: dict[str, list[str]] = {}
    for plan in PLANS:
        p = cat[f"plan_{plan}"]
        products.setdefault(p.product, []).append(p.id)
    return {
        "business_profile": {"headline": "Clipy : ton abonnement"},
        "default_return_url": f"{_site()}/fr/app/abonnement",
        "metadata": PORTAL_TAG,
        "features": {
            "customer_update": {"enabled": False},
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            # résiliation à la fin de la période payée
            "subscription_cancel": {"enabled": True, "mode": "at_period_end", "proration_behavior": "none"},
            "subscription_update": {
                "enabled": True,
                "default_allowed_updates": ["price"],
                # formule supérieure : immédiate, différence facturée au prorata tout de suite
                "proration_behavior": "always_invoice",
                "products": [{"product": k, "prices": v} for k, v in products.items()],
                # formule inférieure : appliquée à la fin de la période
                "schedule_at_period_end": {"conditions": [{"type": "decreasing_item_amount"}]},
            },
        },
    }


def setup_portal() -> str:
    """Crée ou met à jour le réglage du portail client de Clipy ; renvoie son identifiant."""
    global _portal
    params = portal_params()
    existing = _find_portal_config()
    conf = api.update_portal_configuration(existing, params) if existing else api.create_portal_configuration(params)
    with _lock:
        _portal = None
    return conf["id"]
