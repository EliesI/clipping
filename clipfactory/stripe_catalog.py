"""Catalogue Stripe des formules en heures de rediff et en clips (spec 2026-10-12) : `clip billing catalogue`.

Pour chaque clé de recherche : prix au bon montant gardé (métadonnées mises à jour), sinon nouveau prix sur le même
produit, la clé de recherche lui est transférée et l'ancien prix est désactivé (ses abonnés en cours le gardent :
sa métadonnée `plan` permet de retrouver leur formule). Les anciens packs sont désactivés. Idempotent.
"""
from dataclasses import dataclass
from typing import Any, Protocol

from clipfactory.landing import load_landing
from clipfactory.settings import get_settings

OLD_PACKS = ("pack_100", "pack_500", "pack_1500")


@dataclass(frozen=True)
class Target:
    lookup_key: str
    name: str
    description: str
    amount_cents: int
    clips: int
    minutes: int
    recurring: bool
    plan: str | None = None

    @property
    def metadata(self) -> dict[str, str]:
        meta = {"clips": str(self.clips), "minutes": str(self.minutes)}
        if self.plan:
            meta["plan"] = self.plan
        return meta


class Client(Protocol):
    def prices(self, lookup_keys: list[str]) -> list[dict]: ...
    def create_product(self, name: str, description: str) -> str: ...
    def update_product(self, product_id: str, description: str) -> None: ...
    def create_price(self, params: dict) -> dict: ...
    def update_price(self, price_id: str, params: dict) -> None: ...


def _hours(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h} h" if not m else f"{h} h {m:02d}"


def targets() -> list[Target]:
    cfg = load_landing(get_settings().config_dir)
    out = []
    for p in cfg.plans:
        minutes = round(p.hours * 60)
        out.append(Target(f"plan_{p.key}", f"Clipy {p.name}",
                          f"{_hours(minutes)} de rediff analysées et {p.clips} clips par mois",
                          round(p.price_eur * 100), p.clips, minutes, True, p.key))
    for k in cfg.packs:
        minutes = round(k.hours * 60)
        what = f"+{k.clips} clips" if k.clips else f"+{_hours(minutes)} de rediff"
        out.append(Target(f"pack_{k.key}", f"Pack {what}", f"{what}, jamais perdus", round(k.price_eur * 100),
                          k.clips, minutes, False))
    return out


def plan(client: Client) -> list[tuple[str, Target | str, Any]]:
    """Actions à mener : (action, cible ou clé, prix existant)."""
    keys = [t.lookup_key for t in targets()]
    current = {p["lookup_key"]: p for p in client.prices(keys + list(OLD_PACKS))}
    actions: list[tuple[str, Target | str, Any]] = []
    for t in targets():
        old = current.get(t.lookup_key)
        recurring_ok = old is not None and bool(old.get("recurring")) == t.recurring
        if old is not None and old.get("unit_amount") == t.amount_cents and recurring_ok:
            meta = old.get("metadata") or {}
            if any(meta.get(k) != v for k, v in t.metadata.items()):    # anciennes clés (credits) laissées
                actions.append(("metadata", t, old))
            actions.append(("description", t, old))
        else:
            actions.append(("create", t, old))
    for key in OLD_PACKS:
        if key in current:
            actions.append(("deactivate", key, current[key]))
    return actions


def apply(client: Client, actions: list[tuple[str, Target | str, Any]]) -> list[str]:
    done = []
    for action, t, old in actions:
        if action == "metadata":
            client.update_price(old["id"], {"metadata": t.metadata})
            done.append(f"{t.lookup_key} : métadonnées {t.metadata}")
        elif action == "description":
            client.update_product(_product(old), t.description)
        elif action == "create":
            product = _product(old) if old is not None else client.create_product(t.name, t.description)
            if old is not None:
                client.update_product(product, t.description)
            params = {"product": product, "currency": "eur", "unit_amount": t.amount_cents, "metadata": t.metadata,
                      "lookup_key": t.lookup_key, "transfer_lookup_key": True, "nickname": t.name}
            if t.recurring:
                params["recurring"] = {"interval": "month"}
            new = client.create_price(params)
            done.append(f"{t.lookup_key} : nouveau prix {new['id']} à {t.amount_cents / 100:.2f} €")
            if old is not None:
                # ancien prix : gardé par ses abonnés en cours, retrouvé par sa métadonnée `plan`, plus vendu
                client.update_price(old["id"], {"active": False, "metadata": {**(old.get("metadata") or {}),
                                                                              **t.metadata}})
                done.append(f"{t.lookup_key} : ancien prix {old['id']} désactivé")
        elif action == "deactivate":
            client.update_price(old["id"], {"active": False})
            done.append(f"{t} : ancien pack désactivé")
    return done


def _product(price: dict) -> str:
    p = price["product"]
    return p["id"] if isinstance(p, dict) else p


class StripeClient:
    """Client réel (clé CF_STRIPE_SECRET_KEY)."""

    def __init__(self) -> None:
        import stripe
        self.stripe = stripe
        self.key = get_settings().stripe_secret_key
        if not self.key:
            raise RuntimeError("CF_STRIPE_SECRET_KEY absent de .env")

    def prices(self, lookup_keys: list[str]) -> list[dict]:
        res = self.stripe.Price.list(lookup_keys=lookup_keys, active=True, limit=100, api_key=self.key)
        return [p.to_dict() for p in res["data"]]

    def create_product(self, name: str, description: str) -> str:
        return self.stripe.Product.create(name=name, description=description, api_key=self.key)["id"]

    def update_product(self, product_id: str, description: str) -> None:
        self.stripe.Product.modify(product_id, description=description, api_key=self.key)

    def create_price(self, params: dict) -> dict:
        return self.stripe.Price.create(**params, api_key=self.key).to_dict()

    def update_price(self, price_id: str, params: dict) -> None:
        self.stripe.Price.modify(price_id, **params, api_key=self.key)
