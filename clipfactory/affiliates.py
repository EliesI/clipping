"""Affiliation : affiliés créés par l'administrateur, clients rattachés (lien, code promo ou à la main),
commissions sur les factures payées, versements manuels ou automatiques (Stripe Connect).

Règles : docs/superpowers/specs/2026-10-11-affiliation-design.md. Les appels à Stripe passent par `billing.api`.
"""
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory import billing
from clipfactory.db.models import (
    Affiliate, AffiliateClick, AppUser, Commission, Payout, Referral, Subscription,
)

log = logging.getLogger(__name__)

COOKIE = "clipy_ref"
COOKIE_DAYS = 60
HOLD = timedelta(days=30)        # garantie : une commission devient payable 30 jours après le paiement
AUTO_MIN_CENTS = 5000            # versement automatique à partir de 50 €
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}[a-z0-9]$")
CODE_RE = re.compile(r"^[A-Z0-9]{3,40}$")


class AffiliateError(Exception):
    """Demande refusée (message pour l'administrateur ou l'affilié)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _cents(base: int, rate: int) -> int:
    return int((Decimal(base) * rate / 100).quantize(Decimal(1), ROUND_HALF_UP))


def normalize_slug(slug: str) -> str:
    return slug.strip().lower()


# --- affiliés --------------------------------------------------------------------------------------------------

def create(s: Session, user: AppUser, slug: str, *, code: str | None = None, rate: int = 25,
           months: int | None = 12, discount_percent: int = 20, discount_months: int = 1,
           payout_mode: str = "auto", note: str | None = None) -> Affiliate:
    slug = normalize_slug(slug)
    code = (code or slug.replace("-", "").replace("_", "")).upper()
    if not SLUG_RE.match(slug):
        raise AffiliateError("slug : 3 à 40 caractères, minuscules, chiffres, - ou _")
    if not CODE_RE.match(code):
        raise AffiliateError("code : 3 à 40 lettres majuscules ou chiffres")
    if not 0 < rate <= 100 or (months is not None and months < 1) or not 0 <= discount_percent <= 100 \
            or discount_months < 1 or payout_mode not in ("auto", "manual"):
        raise AffiliateError("taux, durée, réduction ou mode de versement invalide")
    if s.scalar(select(Affiliate.id).where(Affiliate.user_id == user.id)) is not None:
        raise AffiliateError(f"{user.email} est déjà affilié")
    if s.scalar(select(Affiliate.id).where((Affiliate.slug == slug) | (Affiliate.code == code))) is not None:
        raise AffiliateError(f"slug {slug} ou code {code} déjà pris")
    aff = Affiliate(user_id=user.id, slug=slug, code=code, rate=rate, months=months,
                    discount_percent=discount_percent, discount_months=discount_months, payout_mode=payout_mode,
                    status="active", note=note)
    if discount_percent:
        aff.stripe_coupon_id, aff.stripe_promotion_code_id = billing.api.create_promotion_code(
            code, discount_percent, discount_months, {"affiliate": slug})
    s.add(aff)
    s.flush()
    return aff


def by_slug(s: Session, slug: str) -> Affiliate | None:
    return s.scalar(select(Affiliate).where(Affiliate.slug == normalize_slug(slug)))


def of_user(s: Session, user_id: int) -> Affiliate | None:
    return s.scalar(select(Affiliate).where(Affiliate.user_id == user_id))


def set_status(s: Session, aff: Affiliate, status: str) -> None:
    """Pause : plus de commission ni de nouveau client, code promo désactivé chez Stripe."""
    if status not in ("active", "paused"):
        raise AffiliateError("statut : active ou paused")
    if aff.stripe_promotion_code_id and status != aff.status:
        billing.api.set_promotion_code_active(aff.stripe_promotion_code_id, status == "active")
    aff.status = status


def record_click(s: Session, slug: str, day: date | None = None) -> bool:
    aff = by_slug(s, slug)
    if aff is None or aff.status != "active":
        return False
    s.execute(insert(AffiliateClick).values(affiliate_id=aff.id, day=day or _now().date(), count=1)
              .on_conflict_do_update(index_elements=["affiliate_id", "day"],
                                     set_={"count": AffiliateClick.count + 1}))
    return True


# --- attribution -----------------------------------------------------------------------------------------------

def referral_of(s: Session, user_id: int) -> Referral | None:
    return s.scalar(select(Referral).where(Referral.user_id == user_id))


def attach(s: Session, user_id: int, aff: Affiliate, source: str) -> Referral | None:
    """Rattache le client à l'affilié. Lien ou code : seulement s'il n'est rattaché à personne et que l'affilié est
    actif. Manuel : écrase le rattachement existant. Jamais à lui-même (None)."""
    if aff.user_id == user_id:
        if source == "manual":
            raise AffiliateError("un affilié ne peut pas être rattaché à lui-même")
        return None
    ref = referral_of(s, user_id)
    if source != "manual":
        if ref is not None or aff.status != "active":
            return None
        ref = Referral(user_id=user_id, affiliate_id=aff.id, source=source)
        s.add(ref)
        s.flush()
        return ref
    if ref is None:
        ref = Referral(user_id=user_id, affiliate_id=aff.id, source="manual")
        s.add(ref)
    elif ref.affiliate_id != aff.id:
        ref.affiliate_id, ref.source, ref.first_paid_at = aff.id, "manual", None
    s.flush()
    return ref


def detach(s: Session, user_id: int) -> bool:
    ref = referral_of(s, user_id)
    if ref is None:
        return False
    s.delete(ref)
    s.flush()
    return True


def attach_from_cookie(s: Session, user: AppUser, value: str | None) -> Referral | None:
    """Inscription : le cookie `clipy_ref` posé par le lien rattache le nouveau compte."""
    if not value:
        return None
    aff = by_slug(s, value[:40])
    return attach(s, user.id, aff, "link") if aff is not None else None


def checkout_discount(s: Session, user_id: int) -> str | None:
    """Code promo appliqué d'office au premier abonnement d'un client venu par un lien (sinon None : le client peut
    saisir un code lui-même)."""
    ref = referral_of(s, user_id)
    if ref is None or ref.first_paid_at is not None:
        return None
    aff = s.get(Affiliate, ref.affiliate_id)
    if aff is None or aff.status != "active" or not aff.stripe_promotion_code_id:
        return None
    sub = s.scalar(select(Subscription).where(Subscription.user_id == user_id))
    if sub is not None and sub.stripe_subscription_id:
        return None   # déjà abonné une fois : le code ne vaut que pour un premier achat
    return aff.stripe_promotion_code_id


# --- commissions (webhooks Stripe) -----------------------------------------------------------------------------

def _paid_at(inv: dict) -> datetime:
    ts = (inv.get("status_transitions") or {}).get("paid_at")
    return datetime.fromtimestamp(ts, timezone.utc) if ts else _now()


def _customer_user(s: Session, customer: str | None) -> int | None:
    if not customer:
        return None
    return s.scalar(select(Subscription.user_id).where(Subscription.stripe_customer_id == customer))


def on_invoice_paid(s: Session, inv: dict) -> Commission | None:
    """Commission sur une facture payée d'un client rattaché (une seule par facture)."""
    amount = int(inv.get("amount_paid") or 0)
    user_id = _customer_user(s, inv.get("customer"))
    if amount <= 0 or user_id is None or not inv.get("id"):
        return None
    ref = referral_of(s, user_id)
    if ref is None:
        return None
    aff = s.get(Affiliate, ref.affiliate_id)
    if aff is None or aff.status != "active":
        return None
    if s.scalar(select(Commission.id).where(Commission.stripe_invoice_id == inv["id"],
                                            Commission.kind == "sale")) is not None:
        return None
    paid_at = _paid_at(inv)
    if ref.first_paid_at is None:
        ref.first_paid_at = paid_at
    elif aff.months is not None and paid_at > _add_months(ref.first_paid_at, aff.months):
        return None
    com = Commission(affiliate_id=aff.id, customer_id=user_id, stripe_invoice_id=inv["id"], kind="sale", seq=0,
                     base_cents=amount, amount_cents=_cents(amount, aff.rate), available_at=paid_at + HOLD)
    s.add(com)
    s.flush()
    return com


def _add_months(when: datetime, months: int) -> datetime:
    y, m = divmod(when.month - 1 + months, 12)
    year, month = when.year + y, m + 1
    for day in (when.day, 30, 29, 28):
        try:
            return when.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    raise AssertionError("inatteignable")


def on_checkout_completed(s: Session, cs: dict) -> None:
    """Attribution par code promo (client pas encore rattaché), puis commission de la facture de la session si
    `invoice.paid` est arrivé avant le rattachement."""
    user_id = _customer_user(s, cs.get("customer"))
    if user_id is None:
        meta_user = (cs.get("metadata") or {}).get("user_id")
        user_id = int(meta_user) if meta_user and str(meta_user).isdigit() else None
    if user_id is None:
        return
    if referral_of(s, user_id) is None:
        promos = [d.get("promotion_code") for d in cs.get("discounts") or [] if isinstance(d, dict)]
        promos = [p["id"] if isinstance(p, dict) else p for p in promos if p]
        aff = s.scalar(select(Affiliate).where(Affiliate.stripe_promotion_code_id.in_(promos))) if promos else None
        if aff is None or attach(s, user_id, aff, "code") is None:
            return
    if cs.get("invoice") and cs.get("payment_status") == "paid":
        inv_id = cs["invoice"]["id"] if isinstance(cs["invoice"], dict) else cs["invoice"]
        on_invoice_paid(s, billing.api.retrieve_invoice(inv_id))


def on_charge_refunded(s: Session, charge: dict) -> Commission | None:
    """Remboursement : la commission de la facture est ramenée au montant non remboursé (ligne négative de la
    différence, déduite du prochain versement si la commission était déjà versée)."""
    pi = charge.get("payment_intent")
    pi = pi["id"] if isinstance(pi, dict) else pi
    if not pi:
        return None
    inv_id = billing.api.invoice_of_payment_intent(pi)
    sale = s.scalar(select(Commission).where(Commission.stripe_invoice_id == inv_id, Commission.kind == "sale")) \
        if inv_id else None
    if sale is None:
        return None
    kept = max(0, int(charge.get("amount") or 0) - int(charge.get("amount_refunded") or 0))
    target = int((Decimal(sale.amount_cents) * min(kept, sale.base_cents) / sale.base_cents)
                 .quantize(Decimal(1), ROUND_HALF_UP))
    lines = s.scalars(select(Commission).where(Commission.stripe_invoice_id == inv_id)).all()
    delta = target - sum(c.amount_cents for c in lines)
    if delta >= 0:
        return None
    adj = Commission(affiliate_id=sale.affiliate_id, customer_id=sale.customer_id, stripe_invoice_id=inv_id,
                     kind="refund", seq=max(c.seq for c in lines) + 1,
                     base_cents=kept - sum(c.base_cents for c in lines),
                     amount_cents=delta, available_at=sale.available_at if sale.payout_id is None else _now())
    s.add(adj)
    s.flush()
    return adj


# --- soldes et versements --------------------------------------------------------------------------------------

@dataclass
class Balance:
    pending_cents: int     # en garantie (pas encore payable)
    due_cents: int         # payable, pas encore versé
    paid_cents: int        # déjà versé


def balance(s: Session, aff: Affiliate, now: datetime | None = None) -> Balance:
    now = now or _now()
    rows = s.execute(select(Commission.amount_cents, Commission.available_at, Commission.payout_id)
                     .where(Commission.affiliate_id == aff.id)).all()
    pending = sum(a for a, at, p in rows if p is None and at > now)
    due = sum(a for a, at, p in rows if p is None and at <= now)
    paid = sum(a for a, _at, p in rows if p is not None)
    return Balance(pending, due, paid)


def _due_lines(s: Session, aff: Affiliate, now: datetime) -> list[Commission]:
    return list(s.scalars(select(Commission).where(Commission.affiliate_id == aff.id, Commission.payout_id.is_(None),
                                                   Commission.available_at <= now).with_for_update()))


def pay_manual(s: Session, aff: Affiliate, reference: str | None, now: datetime | None = None) -> Payout | None:
    """L'administrateur a viré le dû lui-même : versement enregistré (None s'il n'y a rien à verser)."""
    lines = _due_lines(s, aff, now or _now())
    total = sum(c.amount_cents for c in lines)
    if total <= 0:
        return None
    payout = Payout(affiliate_id=aff.id, mode="manual", amount_cents=total, reference=reference)
    s.add(payout)
    s.flush()
    for c in lines:
        c.payout_id = payout.id
    return payout


def connect_ready(aff: Affiliate) -> bool:
    """Le compte Stripe de l'affilié accepte-t-il les virements ?"""
    if not aff.stripe_account_id:
        return False
    acct = billing.api.retrieve_account(aff.stripe_account_id)
    return (acct.get("capabilities") or {}).get("transfers") == "active" and bool(acct.get("payouts_enabled"))


def connect_status(aff: Affiliate) -> str:
    """none (pas de compte Stripe) | pending (inscription à finir) | active (virements possibles)."""
    if not aff.stripe_account_id:
        return "none"
    return "active" if connect_ready(aff) else "pending"


def pay_auto(s: Session, aff: Affiliate, now: datetime | None = None) -> Payout | None:
    """Virement Stripe Connect du dû (mode auto, compte prêt, au moins 50 €). Échec Stripe : rien n'est versé,
    BillingUnavailable remonte."""
    if aff.payout_mode != "auto" or aff.status != "active" or not aff.stripe_account_id:
        return None
    lines = _due_lines(s, aff, now or _now())
    total = sum(c.amount_cents for c in lines)
    if total < AUTO_MIN_CENTS or not connect_ready(aff):
        return None
    payout = Payout(affiliate_id=aff.id, mode="auto", amount_cents=total)
    s.add(payout)
    s.flush()
    # clé tirée des commissions versées : si la réponse de Stripe se perd, le passage suivant retrouve le même virement
    # au lieu d'en créer un second (Stripe garde les clés 24 h)
    ids = sorted(c.id for c in lines)
    key = f"clipy-payout-{aff.id}-{ids[0]}-{ids[-1]}-{len(ids)}-{total}"
    payout.stripe_transfer_id = billing.api.create_transfer(
        total, aff.stripe_account_id, key, {"affiliate": aff.slug, "payout": str(payout.id)})
    for c in lines:
        c.payout_id = payout.id
    return payout


def run_auto_payouts(sf, now: datetime | None = None) -> tuple[list[Payout], list[str]]:
    """Versements automatiques de tous les affiliés, chacun dans sa transaction ; renvoie (versés, erreurs)."""
    done, errors = [], []
    with sf() as s:
        ids = s.scalars(select(Affiliate.id).where(Affiliate.payout_mode == "auto", Affiliate.status == "active",
                                                   Affiliate.stripe_account_id.is_not(None))).all()
    for aff_id in ids:
        with sf() as s:
            aff = s.get(Affiliate, aff_id)
            try:
                payout = pay_auto(s, aff, now)
                s.commit()
                if payout is not None:
                    done.append(payout)
            except (billing.BillingUnavailable, billing.BillingError) as e:
                s.rollback()
                log.error("versement automatique de %s échoué : %s", aff.slug, e)
                errors.append(f"{aff.slug} : {e}")
    return done, errors


def nightly_payouts() -> None:
    """Tâche quotidienne (service backup) : versements automatiques, alerte à l'administrateur en cas d'échec."""
    from clipfactory import alerts
    from clipfactory.db.session import session_factory
    sf = session_factory()
    try:
        done, errors = run_auto_payouts(sf)
    except Exception as e:
        log.exception("versements automatiques")
        done, errors = [], [str(e)]
    if done:
        log.info("versements automatiques : %d", len(done))
    if errors:
        with sf() as s:
            alerts.admin_alert(s, "affiliation", "Versements automatiques échoués :\n" + "\n".join(errors))
            s.commit()


# --- Stripe Connect --------------------------------------------------------------------------------------------

def connect_link(s: Session, aff: Affiliate, return_url: str, refresh_url: str) -> str:
    """Lien d'inscription Stripe de l'affilié (compte connecté créé au premier appel)."""
    if not aff.stripe_account_id:
        aff.stripe_account_id = billing.api.create_account(aff.user.email, {"affiliate": aff.slug,
                                                                            "user_id": str(aff.user_id)})
        s.commit()   # le compte existe chez Stripe : on le garde même si la création du lien échoue
    return billing.api.account_link(aff.stripe_account_id, refresh_url, return_url)


def dashboard_link(aff: Affiliate) -> str:
    if not aff.stripe_account_id:
        raise AffiliateError("pas de compte Stripe")
    return billing.api.login_link(aff.stripe_account_id)


# --- vues --------------------------------------------------------------------------------------------------------

def stats(s: Session, aff: Affiliate, now: datetime | None = None) -> dict:
    now = now or _now()
    clicks = s.scalar(select(func.coalesce(func.sum(AffiliateClick.count), 0))
                      .where(AffiliateClick.affiliate_id == aff.id))
    clicks_30 = s.scalar(select(func.coalesce(func.sum(AffiliateClick.count), 0))
                         .where(AffiliateClick.affiliate_id == aff.id,
                                AffiliateClick.day > (now - timedelta(days=30)).date()))
    signups = s.scalar(select(func.count()).select_from(Referral).where(Referral.affiliate_id == aff.id))
    paying = s.scalar(select(func.count(func.distinct(Commission.customer_id)))
                      .where(Commission.affiliate_id == aff.id, Commission.kind == "sale"))
    b = balance(s, aff, now)
    return {"clicks": int(clicks), "clicks_30d": int(clicks_30), "signups": int(signups), "paying": int(paying),
            "pending_cents": b.pending_cents, "due_cents": b.due_cents, "paid_cents": b.paid_cents}


def commissions(s: Session, aff: Affiliate, limit: int = 100) -> list[Commission]:
    return list(s.scalars(select(Commission).where(Commission.affiliate_id == aff.id)
                          .order_by(Commission.created_at.desc(), Commission.id.desc()).limit(limit)))


def payouts(s: Session, aff: Affiliate) -> list[Payout]:
    return list(s.scalars(select(Payout).where(Payout.affiliate_id == aff.id).order_by(Payout.id.desc())))
