"""Affiliation : page de l'affilié connecté, inscription Stripe Connect, clics comptés par le site ; routes
d'administration de la ligne de commande (`clip affilie …`)."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from clipfactory import affiliates, billing, ratelimit
from clipfactory.accounts import normalize_email
from clipfactory.api.deps import SessionDep, current_user, require_admin
from clipfactory.db.models import Affiliate, AppUser, Commission, Payout, Referral
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/affiliate")
admin = APIRouter(prefix="/admin/affiliates", dependencies=[Depends(require_admin)])


def _site() -> str:
    return get_settings().site_url.rstrip("/")


def _page(user: AppUser) -> str:
    loc = user.locale if user.locale in ("fr", "en") else "fr"
    return f"{_site()}/{loc}/app/affiliation"


def _unavailable(e: Exception) -> HTTPException:
    log.warning("Stripe indisponible (affiliation) : %s", e)
    return HTTPException(503, {"code": "billing_unavailable"})


def _commission(c: Commission) -> dict:
    return {"id": c.id, "date": c.created_at.isoformat(), "kind": c.kind, "base_cents": c.base_cents,
            "amount_cents": c.amount_cents, "available_at": c.available_at.isoformat(),
            "paid": c.payout_id is not None}


def _payout(p: Payout) -> dict:
    return {"id": p.id, "date": p.created_at.isoformat(), "mode": p.mode, "amount_cents": p.amount_cents,
            "reference": p.reference}


# --- affilié connecté ------------------------------------------------------------------------------------------

def _mine(request: Request, s) -> Affiliate:
    aff = affiliates.of_user(s, current_user(request, s).id)
    if aff is None:
        raise HTTPException(404, {"code": "not_affiliate"})
    return aff


@router.get("")
def me(request: Request, s: SessionDep) -> dict:
    aff = _mine(request, s)
    try:
        connect = affiliates.connect_status(aff)
    except (billing.BillingUnavailable, billing.BillingError) as e:
        log.warning("statut Stripe Connect de %s indisponible : %s", aff.slug, e)
        connect = "unknown"
    return {"slug": aff.slug, "link": f"{_site()}/?ref={aff.slug}", "code": aff.code if aff.stripe_promotion_code_id
            else None, "rate": aff.rate, "months": aff.months, "discount_percent": aff.discount_percent,
            "discount_months": aff.discount_months, "status": aff.status, "payout_mode": aff.payout_mode,
            "connect": connect, "auto_min_cents": affiliates.AUTO_MIN_CENTS, "hold_days": affiliates.HOLD.days,
            "stats": affiliates.stats(s, aff),
            "commissions": [_commission(c) for c in affiliates.commissions(s, aff)],
            "payouts": [_payout(p) for p in affiliates.payouts(s, aff)]}


@router.post("/connect")
def connect(request: Request, s: SessionDep) -> dict:
    """Lien d'inscription (ou de reprise) du compte Stripe qui reçoit les virements."""
    aff = _mine(request, s)
    page = _page(aff.user)
    try:
        return {"url": affiliates.connect_link(s, aff, return_url=f"{page}?stripe=retour",
                                               refresh_url=f"{page}?stripe=relance")}
    except (billing.BillingUnavailable, billing.BillingError) as e:
        raise _unavailable(e)


@router.post("/dashboard")
def dashboard(request: Request, s: SessionDep) -> dict:
    """Lien vers l'espace Stripe de l'affilié (virements reçus, coordonnées bancaires)."""
    aff = _mine(request, s)
    try:
        return {"url": affiliates.dashboard_link(aff)}
    except affiliates.AffiliateError:
        raise HTTPException(409, {"code": "no_stripe_account"})
    except (billing.BillingUnavailable, billing.BillingError) as e:
        raise _unavailable(e)


class ClickIn(BaseModel):
    slug: str = Field(min_length=1, max_length=40)


@router.post("/click", status_code=204)
def click(body: ClickIn, request: Request, s: SessionDep) -> Response:
    """Clic sur un lien `?ref=` (appelé par le proxy du site) ; au-delà de 30 par heure et par adresse : ignoré."""
    ip = ratelimit.client_ip(request)
    if not ratelimit.over(s, "affiliate_click_ip", ip):
        ratelimit.record(s, "affiliate_click_ip", ip)
        affiliates.record_click(s, body.slug)
        s.commit()
    return Response(status_code=204)


# --- administration --------------------------------------------------------------------------------------------

def _user(s, email: str) -> AppUser:
    user = s.scalar(select(AppUser).where(AppUser.email == normalize_email(email)))
    if user is None:
        raise HTTPException(404, f"compte inconnu : {email}")
    return user


def _aff(s, slug: str) -> Affiliate:
    aff = affiliates.by_slug(s, slug)
    if aff is None:
        raise HTTPException(404, f"affilié inconnu : {slug}")
    return aff


def _view(s, aff: Affiliate, full: bool = False) -> dict:
    out = {"slug": aff.slug, "email": aff.user.email, "code": aff.code if aff.stripe_promotion_code_id else None,
           "rate": aff.rate, "months": aff.months, "discount_percent": aff.discount_percent,
           "discount_months": aff.discount_months, "payout_mode": aff.payout_mode, "status": aff.status,
           "stripe_account_id": aff.stripe_account_id, "note": aff.note, **affiliates.stats(s, aff)}
    if full:
        refs = s.execute(select(Referral, AppUser.email).join(AppUser, AppUser.id == Referral.user_id)
                         .where(Referral.affiliate_id == aff.id).order_by(Referral.id)).all()
        out["referrals"] = [{"email": email, "source": r.source, "date": r.created_at.isoformat(),
                             "first_paid_at": r.first_paid_at.isoformat() if r.first_paid_at else None}
                            for r, email in refs]
        out["commissions"] = [_commission(c) for c in affiliates.commissions(s, aff, limit=500)]
        out["payouts"] = [_payout(p) for p in affiliates.payouts(s, aff)]
    return out


class CreateIn(BaseModel):
    email: str
    slug: str
    code: str | None = None
    rate: int = 25
    months: int | None = 12
    discount_percent: int = 20
    discount_months: int = 1
    payout_mode: str = "auto"
    note: str | None = None


@admin.get("")
def list_affiliates(s: SessionDep) -> list[dict]:
    return [_view(s, a) for a in s.scalars(select(Affiliate).order_by(Affiliate.id))]


@admin.post("", status_code=201)
def create_affiliate(body: CreateIn, s: SessionDep) -> dict:
    user = _user(s, body.email)
    try:
        aff = affiliates.create(s, user, body.slug, code=body.code, rate=body.rate, months=body.months,
                                discount_percent=body.discount_percent, discount_months=body.discount_months,
                                payout_mode=body.payout_mode, note=body.note)
    except affiliates.AffiliateError as e:
        raise HTTPException(409, str(e))
    except (billing.BillingUnavailable, billing.BillingError) as e:
        s.rollback()
        raise HTTPException(503, f"Stripe : code promo non créé ({e})")
    s.commit()
    return _view(s, aff)


@admin.get("/{slug}")
def get_affiliate(slug: str, s: SessionDep) -> dict:
    return _view(s, _aff(s, slug), full=True)


class UpdateIn(BaseModel):
    rate: int | None = None
    months: int | None = None
    lifetime: bool = False          # months = None (à vie)
    payout_mode: str | None = None
    status: str | None = None
    note: str | None = None


@admin.patch("/{slug}")
def update_affiliate(slug: str, body: UpdateIn, s: SessionDep) -> dict:
    aff = _aff(s, slug)
    if body.rate is not None:
        if not 0 < body.rate <= 100:
            raise HTTPException(422, "taux entre 1 et 100")
        aff.rate = body.rate
    if body.lifetime:
        aff.months = None
    elif body.months is not None:
        if body.months < 1:
            raise HTTPException(422, "durée d'au moins 1 mois")
        aff.months = body.months
    if body.payout_mode is not None:
        if body.payout_mode not in ("auto", "manual"):
            raise HTTPException(422, "mode : auto ou manual")
        aff.payout_mode = body.payout_mode
    if body.note is not None:
        aff.note = body.note or None
    if body.status is not None:
        try:
            affiliates.set_status(s, aff, body.status)
        except affiliates.AffiliateError as e:
            raise HTTPException(422, str(e))
        except (billing.BillingUnavailable, billing.BillingError) as e:
            s.rollback()
            raise HTTPException(503, f"Stripe : code promo non modifié ({e})")
    s.commit()
    return _view(s, aff)


class AttachIn(BaseModel):
    email: str
    slug: str | None = None         # None : détacher


@admin.post("/attach")
def attach(body: AttachIn, s: SessionDep) -> dict:
    user = _user(s, body.email)
    if body.slug is None:
        detached = affiliates.detach(s, user.id)
        s.commit()
        return {"email": user.email, "detached": detached}
    aff = _aff(s, body.slug)
    try:
        affiliates.attach(s, user.id, aff, "manual")
    except affiliates.AffiliateError as e:
        raise HTTPException(409, str(e))
    s.commit()
    return {"email": user.email, "slug": aff.slug}


class PayIn(BaseModel):
    reference: str | None = Field(default=None, max_length=200)


@admin.post("/{slug}/pay")
def pay(slug: str, body: PayIn, s: SessionDep) -> dict:
    """Versement manuel : l'administrateur a viré le dû ; tout ce qui est payable est marqué versé."""
    aff = _aff(s, slug)
    payout = affiliates.pay_manual(s, aff, body.reference)
    s.commit()
    return {"payout": _payout(payout) if payout else None, **affiliates.stats(s, aff)}


@admin.post("/payouts/auto")
def pay_auto(s: SessionDep) -> dict:
    """Lance tout de suite les versements automatiques (sinon : chaque nuit, service backup)."""
    done, errors = affiliates.run_auto_payouts(sessionmaker(s.get_bind(), expire_on_commit=False))
    return {"payouts": [_payout(p) for p in done], "errors": errors}
