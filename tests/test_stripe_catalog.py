"""Catalogue Stripe des formules en heures de rediff et en clips (`clip billing catalogue`) : faux client en mémoire,
aucun réseau ; formule d'un ancien prix retrouvée par sa métadonnée `plan`."""
from clipfactory import billing, credits, stripe_catalog
from clipfactory.credits import MINUTES, Quota
from clipfactory.db.models import AppUser, Subscription
from tests.stripe_fakes import event, fake_stripe, invoice, subscription  # noqa: F401  (fake_stripe : fixture)


def _old(key: str, cents: int, credits_: int, product: str) -> dict:
    return {"id": f"price_old_{key}", "lookup_key": key, "product": product, "unit_amount": cents, "active": True,
            "metadata": {"credits": str(credits_)},
            "recurring": {"interval": "month"} if key.startswith("plan_") else None}


# catalogue en crédits d'avant la spec 2026-10-12 (seul Clippeur garde son montant)
OLD = [_old("plan_decouverte", 900, 120, "prod_decouverte"), _old("plan_clippeur", 2900, 600, "prod_clippeur"),
       _old("plan_pro", 7900, 2000, "prod_pro"), _old("pack_100", 499, 100, "prod_packs"),
       _old("pack_500", 1899, 500, "prod_packs"), _old("pack_1500", 5499, 1500, "prod_packs")]


class FakeClient:
    """Comme Stripe : seuls les prix actifs sont listés, `transfer_lookup_key` retire la clé à l'ancien prix,
    les métadonnées sont fusionnées."""

    def __init__(self, prices):
        self.prices_ = [{**p, "metadata": dict(p["metadata"])} for p in prices]
        self.products: dict[str, str] = {}
        self.created: list[dict] = []

    def active(self):
        return {p["lookup_key"]: p for p in self.prices_ if p["active"]}

    def by_id(self, price_id):
        return next(p for p in self.prices_ if p["id"] == price_id)

    def prices(self, lookup_keys):
        return [dict(p) for p in self.prices_ if p["active"] and p["lookup_key"] in lookup_keys]

    def create_product(self, name, description):
        pid = f"prod_new_{len(self.products) + 1}"
        self.products[pid] = description
        return pid

    def update_product(self, product_id, description):
        self.products[product_id] = description

    def create_price(self, params):
        if params.get("transfer_lookup_key"):
            for p in self.prices_:
                if p["lookup_key"] == params["lookup_key"]:
                    p["lookup_key"] = None
        price = {"id": f"price_new_{len(self.created) + 1}", "active": True, "lookup_key": params["lookup_key"],
                 "product": params["product"], "unit_amount": params["unit_amount"],
                 "metadata": dict(params["metadata"]), "recurring": params.get("recurring")}
        self.prices_.append(price)
        self.created.append(params)
        return price

    def update_price(self, price_id, params):
        p = self.by_id(price_id)
        if "active" in params:
            p["active"] = params["active"]
        p["metadata"].update(params.get("metadata") or {})


def test_targets_follow_the_landing_config():
    t = {x.lookup_key: x for x in stripe_catalog.targets()}
    assert {k: (x.amount_cents, x.clips, x.minutes, x.recurring) for k, x in t.items()} == {
        "plan_decouverte": (1000, 30, 240, True), "plan_clippeur": (2900, 70, 600, True),
        "plan_pro": (5900, 145, 1200, True), "pack_clips_20": (999, 20, 0, False), "pack_hours_5": (599, 0, 300, False)}
    assert t["plan_pro"].metadata == {"clips": "145", "minutes": "1200", "plan": "pro"}
    assert t["pack_hours_5"].metadata == {"clips": "0", "minutes": "300"}


def test_plan_and_apply_migrate_the_catalog_idempotently():
    client = FakeClient(OLD)
    actions = stripe_catalog.plan(client)
    assert sorted((a, t if isinstance(t, str) else t.lookup_key) for a, t, _ in actions) == sorted([
        ("create", "plan_decouverte"), ("metadata", "plan_clippeur"), ("description", "plan_clippeur"),
        ("create", "plan_pro"), ("create", "pack_clips_20"), ("create", "pack_hours_5"),
        ("deactivate", "pack_100"), ("deactivate", "pack_500"), ("deactivate", "pack_1500")])
    stripe_catalog.apply(client, actions)

    # nouveaux prix : nouveaux montants (10 € et 59 €) et packs, clé de recherche transférée
    assert sorted((p["lookup_key"], p["unit_amount"]) for p in client.created) == [
        ("pack_clips_20", 999), ("pack_hours_5", 599), ("plan_decouverte", 1000), ("plan_pro", 5900)]
    assert all(p["transfer_lookup_key"] for p in client.created)
    pro = next(p for p in client.created if p["lookup_key"] == "plan_pro")
    assert pro["product"] == "prod_pro" and pro["recurring"] == {"interval": "month"}       # même produit
    assert pro["metadata"] == {"clips": "145", "minutes": "1200", "plan": "pro"}
    assert "recurring" not in next(p for p in client.created if p["lookup_key"] == "pack_hours_5")
    now = client.active()
    assert sorted(now) == ["pack_clips_20", "pack_hours_5", "plan_clippeur", "plan_decouverte", "plan_pro"]
    assert now["plan_pro"]["unit_amount"] == 5900 and now["plan_decouverte"]["unit_amount"] == 1000

    # ancien prix d'une formule : désactivé, sans clé de recherche, formule retrouvable par `plan`
    old_pro = client.by_id("price_old_plan_pro")
    assert old_pro["active"] is False and old_pro["lookup_key"] is None
    assert old_pro["metadata"]["plan"] == "pro" and old_pro["metadata"]["credits"] == "2000"
    assert client.by_id("price_old_plan_decouverte")["metadata"]["plan"] == "decouverte"

    # prix au bon montant : gardé, métadonnées mises à jour (l'ancienne clé `credits` reste, Stripe fusionne)
    clippeur = client.by_id("price_old_plan_clippeur")
    assert clippeur["active"] is True and clippeur["lookup_key"] == "plan_clippeur"
    assert clippeur["metadata"] == {"credits": "600", "clips": "70", "minutes": "600", "plan": "clippeur"}
    assert client.products["prod_clippeur"] == "10 h de rediff analysées et 70 clips par mois"

    # anciens packs désactivés
    assert all(client.by_id(f"price_old_{k}")["active"] is False for k in stripe_catalog.OLD_PACKS)

    # 2e passage : rien à créer ni à désactiver, aucune métadonnée à reprendre
    again = stripe_catalog.plan(client)
    assert {a for a, _, _ in again} == {"description"}
    stripe_catalog.apply(client, again)
    assert len(client.created) == 4


def test_plan_of_finds_an_old_price_by_its_plan_metadata(fake_stripe):
    old = {"id": "price_old_plan_pro", "lookup_key": None, "metadata": {"credits": "2000", "plan": "pro"}}
    assert billing.plan_of(old) == "pro"
    assert billing.plan_of({"id": "price_plan_clippeur", "lookup_key": "plan_clippeur"}) == "clippeur"
    assert billing.plan_of("price_plan_decouverte") == "decouverte"              # identifiant du catalogue
    assert billing.plan_of({"id": "price_x", "lookup_key": None, "metadata": {"plan": "inconnue"}}) is None
    assert billing.plan_of(None) is None


def test_subscriber_on_an_old_price_gets_the_current_quota_at_renewal(session, fake_stripe):
    u = AppUser(email="ancien@ex.fr", password_hash="x", username="ancien")
    session.add(u)
    session.flush()
    row = Subscription(user_id=u.id, stripe_customer_id="cus_ancien")
    session.add(row)
    session.flush()
    sub = subscription("sub_1", "cus_ancien", "pro")
    sub["items"]["data"][0]["price"] = {"id": "price_old_plan_pro", "object": "price", "lookup_key": None,
                                        "unit_amount": 7900, "metadata": {"credits": "2000", "plan": "pro"}}
    fake_stripe.subscriptions["sub_1"] = sub
    billing.handle_event(session, event("invoice.paid", invoice("in_1", "subscription_create", "sub_1", "cus_ancien")))
    assert row.plan == "pro"
    credits.adjust(session, u.id, -45, "monthly", "consommé")
    billing.handle_event(session, event("invoice.paid", invoice("in_2", "subscription_cycle", "sub_1", "cus_ancien")))
    assert billing.plan_quota("pro") == Quota(145, 1200)
    assert credits.balance(session, u.id) == (145, 0) and credits.balance(session, u.id, MINUTES) == (1200, 0)
